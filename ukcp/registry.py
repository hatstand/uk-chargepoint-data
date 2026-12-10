"""Load the operator registry.

The registry is OEVM's operators/*.yaml, copied into registry/oevm/ by
scripts/sync_registry.py. Local overrides in registry/local/*.yaml are merged on top,
key by key, so we can fix or add an operator without waiting for OEVM.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
REGISTRY_DIRS = (ROOT / "registry" / "oevm", ROOT / "registry" / "local")

# Adapters this collector can fetch. Others are listed in the inventory but skipped.
SUPPORTED_ADAPTERS = {"ocpi_221", "eco_movement_pcpr"}
SUPPORTED_AUTH = {"none", "header", "query_param", "basic"}
SUPPORTED_ENVELOPES = {"ocpi", "data_list"}


class Access(StrEnum):
    """How we can get an operator's data, in the order we'd like it."""

    OPEN = "open"  # no key needed
    KEY = "key"  # free key on request
    AGREEMENT = "agreement"  # signed agreement or similar
    REQUESTED = "requested"  # asked, no answer yet
    NONE = "none"  # no public feed found
    UNKNOWN = "unknown"


_ENGAGEMENT_TO_ACCESS = {
    "open_anonymous": Access.OPEN,
    "open_shared_key": Access.OPEN,
    "key_on_request": Access.KEY,
    "signed_agreement_required": Access.AGREEMENT,
    "requested_no_reply": Access.REQUESTED,
    "requested_awaiting_decision": Access.REQUESTED,
    "no_public_feed_found": Access.NONE,
    "possibly_out_of_scope": Access.NONE,
}


@dataclass(frozen=True)
class Endpoint:
    url: str
    status: str = "unknown"
    note: str | None = None


@dataclass(frozen=True)
class Auth:
    method: str = "unknown"
    name: str | None = None
    scheme: str | None = None
    secret_name: str | None = None

    @property
    def needs_secret(self) -> bool:
        return self.method not in ("none", "unknown")


@dataclass(frozen=True)
class Limit:
    requests: int
    per_seconds: float
    endpoint: str | None = None

    @property
    def gap(self) -> float:
        return self.per_seconds / max(self.requests, 1)


@dataclass(frozen=True)
class Operator:
    id: str
    display_name: str
    adapter: str
    country_code: str | None
    party_id: str | None
    endpoints: dict[str, Endpoint]
    auth: Auth
    min_seconds_between_requests: float
    limits: tuple[Limit, ...]
    response_envelope: str
    engagement: str
    attribution: str | None
    licence: str | None
    oevm_enabled: bool
    sources: tuple[str, ...] = field(default=())
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def gap_for(self, endpoint: str) -> float:
        """Seconds to wait between two requests to one endpoint of this operator."""
        specific = [lim.gap for lim in self.limits if lim.endpoint == endpoint]
        if specific:
            return max(specific)
        general = [lim.gap for lim in self.limits if lim.endpoint is None]
        return max([self.min_seconds_between_requests, *general])

    @property
    def access(self) -> Access:
        return _ENGAGEMENT_TO_ACCESS.get(self.engagement, Access.UNKNOWN)

    @property
    def collectable(self) -> bool:
        """True when this collector knows how to read the feed (a key may still be needed)."""
        return (
            self.adapter in SUPPORTED_ADAPTERS
            and self.auth.method in SUPPORTED_AUTH
            and "locations" in self.endpoints
            and self.response_envelope in SUPPORTED_ENVELOPES
        )

    @property
    def unsupported_reason(self) -> str | None:
        if "locations" not in self.endpoints:
            return "no locations URL known"
        if self.adapter not in SUPPORTED_ADAPTERS:
            return f"adapter {self.adapter} not supported yet"
        if self.auth.method not in SUPPORTED_AUTH:
            return f"auth {self.auth.method} not supported yet"
        if self.response_envelope not in SUPPORTED_ENVELOPES:
            return f"response envelope {self.response_envelope} not supported yet"
        return None


def _known(value: Any) -> Any:
    return None if value in (None, "unknown", "needs_testing") else value


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def parse_operator(data: dict[str, Any]) -> Operator:
    endpoints = {}
    for name, ep in (data.get("endpoints") or {}).items():
        if isinstance(ep, dict) and ep.get("url"):
            endpoints[name] = Endpoint(url=ep["url"], status=ep.get("status", "unknown"), note=ep.get("note"))
    auth = data.get("auth") or {}
    rate = data.get("rate_limit") or {}
    licence = data.get("licence") or {}
    engagement = data.get("engagement") or {}
    return Operator(
        id=data["id"],
        display_name=data.get("display_name") or data["id"],
        adapter=data.get("adapter") or "unknown",
        country_code=_known(data.get("ocpi_country_code")),
        party_id=_known(data.get("ocpi_party_id")),
        endpoints=endpoints,
        auth=Auth(
            method=auth.get("method") or "unknown",
            name=auth.get("name"),
            scheme=auth.get("scheme"),
            secret_name=auth.get("secret_name"),
        ),
        min_seconds_between_requests=float(rate.get("min_seconds_between_requests") or 2),
        limits=tuple(
            Limit(int(lim["requests"]), float(lim["per_seconds"]), lim.get("endpoint"))
            for lim in rate.get("limits") or []
            if isinstance(lim, dict) and lim.get("requests") and lim.get("per_seconds")
        ),
        response_envelope=data.get("response_envelope") or "ocpi",
        engagement=engagement.get("status") or "unknown",
        attribution=data.get("attribution"),
        licence=licence.get("name") if isinstance(licence, dict) else None,
        oevm_enabled=bool(data.get("enabled")),
        sources=tuple(s["url"] for s in data.get("sources") or [] if isinstance(s, dict) and s.get("url")),
        raw=data,
    )


def load_registry(dirs: Iterable[Path] = REGISTRY_DIRS) -> dict[str, Operator]:
    merged: dict[str, dict[str, Any]] = {}
    for directory in dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.yaml")):
            if path.name.startswith("_"):
                continue
            data = yaml.safe_load(path.read_text()) or {}
            data.setdefault("id", path.stem)
            merged[data["id"]] = _merge(merged.get(data["id"], {}), data)
    return {op_id: parse_operator(data) for op_id, data in sorted(merged.items())}
