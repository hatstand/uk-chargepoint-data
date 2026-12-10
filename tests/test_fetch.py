import json

import httpx
import pytest

from ukcp import archive, collect
from ukcp.fetch import FeedError, Fetcher, MissingKey, Pacer, credentials
from ukcp.registry import parse_operator


def op(**over):
    data = {
        "id": "acme",
        "display_name": "Acme",
        "adapter": "ocpi_221",
        "auth": {"method": "none"},
        "endpoints": {"locations": {"url": "https://feed.test/ocpi/locations"}},
        "engagement": {"status": "open_anonymous"},
        "rate_limit": {"min_seconds_between_requests": 2},
    }
    data.update(over)
    return parse_operator(data)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(round(s, 3))
        self.now += s


def make_fetcher(handler, env=None):
    clock = FakeClock()
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Fetcher(client=client, pacer=Pacer(clock=clock.clock, sleep=clock.sleep), env=env or {}), clock


def ocpi(items, **headers):
    return httpx.Response(200, json={"data": items, "status_code": 1000}, headers=headers)


def test_follows_link_header_and_waits_between_pages():
    calls = []

    def handler(req):
        calls.append(str(req.url))
        if "offset" not in req.url.params:
            assert req.url.params["limit"] == "1000"
            return ocpi(
                [{"id": "1"}, {"id": "2"}],
                link='<https://feed.test/ocpi/locations?offset=2&limit=2>; rel="next"',
                **{"X-Total-Count": "3"},
            )
        return ocpi([{"id": "3"}], **{"X-Total-Count": "3"})

    fetcher, clock = make_fetcher(handler)
    pages = list(fetcher.pages(op(), "locations"))
    assert [i["id"] for p in pages for i in p.items] == ["1", "2", "3"]
    assert len(calls) == 2
    assert clock.sleeps == [2.0]  # the operator's gap, which covers the 1s host gap


def test_offset_paging_without_link_and_stop_at_total():
    def handler(req):
        offset = int(req.url.params.get("offset", 0))
        data = [{"id": str(i)} for i in range(offset, min(offset + 2, 5))]
        return ocpi(data, **{"X-Total-Count": "5"})

    fetcher, _ = make_fetcher(handler)
    items = [i for p in fetcher.pages(op(), "locations") for i in p.items]
    assert len(items) == 5


def test_bare_list_and_data_list_envelopes():
    fetcher, _ = make_fetcher(lambda req: httpx.Response(200, json=[{"id": "a"}]))
    assert next(fetcher.pages(op(), "locations")).items == [{"id": "a"}]

    fetcher, _ = make_fetcher(lambda req: httpx.Response(200, json={"data": [{"id": "b"}]}))
    assert next(fetcher.pages(op(response_envelope="data_list"), "locations")).items == [{"id": "b"}]


def test_ocpi_error_status_raises():
    fetcher, _ = make_fetcher(lambda req: httpx.Response(200, json={"status_code": 2001, "data": None}))
    with pytest.raises(FeedError, match="2001"):
        list(fetcher.pages(op(), "locations"))


def test_token_header_and_missing_key():
    eco = op(
        auth={"method": "header", "name": "Authorization", "scheme": "Token", "secret_name": "ACME_TOKEN"}
    )
    with pytest.raises(MissingKey, match="ACME_TOKEN"):
        credentials(eco, {})
    assert credentials(eco, {"ACME_TOKEN": "k"}) == {"headers": {"Authorization": "Token k"}}
    qp = op(auth={"method": "query_param", "name": "apiKey", "secret_name": "K"})
    assert credentials(qp, {"K": "x"}) == {"params": {"apiKey": "x"}}


def test_endpoint_specific_limit():
    o = op(
        rate_limit={
            "min_seconds_between_requests": 125,
            "limits": [
                {"requests": 30, "per_seconds": 3600, "endpoint": "locations"},
                {"requests": 1, "per_seconds": 30, "endpoint": "statuses"},
            ],
        }
    )
    assert o.gap_for("statuses") == 30
    assert o.gap_for("locations") == 120
    assert o.gap_for("tariffs") == 125


def test_collect_run_writes_archive_and_summary(tmp_path):
    ops = {
        "acme": op(
            endpoints={"locations": {"url": "https://feed.test/l"}, "tariffs": {"url": "https://feed.test/t"}}
        ),
        "keyed": op(
            id="keyed",
            auth={
                "method": "header",
                "name": "Authorization",
                "scheme": "Token",
                "secret_name": "KEYED_TOKEN",
            },
        ),
        "broken": op(id="broken", endpoints={"locations": {"url": "https://broken.test/l"}}),
        "nofeed": op(id="nofeed", endpoints={}),
    }

    def handler(req):
        if req.url.host == "broken.test":
            return httpx.Response(503)
        return ocpi([{"id": req.url.path}])

    fetcher, _ = make_fetcher(handler)
    outcomes = collect.run(ops, tmp_path, fetcher=fetcher, workers=2)
    by = {(o.operator, o.endpoint): o for o in outcomes}
    assert by[("acme", "locations")].result == "ok"
    assert by[("acme", "tariffs")].items == 1
    assert by[("keyed", "locations")].missing_key == "KEYED_TOKEN"
    assert by[("broken", "locations")].result == "error"
    assert by[("nofeed", "*")].result == "skipped"

    snap = archive.read_snapshot(archive.latest(tmp_path, "acme", "locations"))
    assert snap["items"] == [{"id": "/l"}]
    summaries = list((tmp_path / "runs").glob("*.json"))
    assert len(json.loads(summaries[0].read_text())) == len(outcomes)
