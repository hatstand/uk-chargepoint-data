"""Run a collection: fetch the chosen modules of every readable operator into the archive."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import archive
from .fetch import FeedError, Fetcher, MissingKey
from .registry import Operator

log = logging.getLogger(__name__)

MODULES = ("locations", "tariffs", "statuses")


@dataclass
class Outcome:
    operator: str
    endpoint: str
    result: str  # ok, skipped, error
    detail: str = ""
    items: int = 0
    path: str | None = None
    missing_key: str | None = None


def _collect_one(fetcher: Fetcher, op: Operator, endpoint: str, root: Path, max_pages: int | None) -> Outcome:
    started = datetime.now(UTC)
    try:
        pages = list(fetcher.pages(op, endpoint, max_pages=max_pages))
    except MissingKey as e:
        return Outcome(op.id, endpoint, "skipped", str(e), missing_key=op.auth.secret_name)
    except (FeedError, ValueError, OSError) as e:  # httpx errors are OSError subclasses or wrapped
        return Outcome(op.id, endpoint, "error", str(e))
    except Exception as e:  # noqa: BLE001 - one bad feed must not stop the run
        return Outcome(op.id, endpoint, "error", f"{type(e).__name__}: {e}")
    path = archive.write_snapshot(root, op.id, endpoint, started, pages)
    return Outcome(op.id, endpoint, "ok", items=sum(len(p.items) for p in pages), path=str(path))


def _collect_operator(
    fetcher: Fetcher, op: Operator, modules: Iterable[str], root: Path, max_pages: int | None
) -> list[Outcome]:
    out = []
    for endpoint in modules:
        if endpoint not in op.endpoints:
            continue
        result = _collect_one(fetcher, op, endpoint, root, max_pages)
        log.info("%s %s: %s %s", op.id, endpoint, result.result, result.detail or result.items)
        out.append(result)
        if result.result == "skipped":  # no key: other modules need it too
            break
    return out


def run(
    operators: dict[str, Operator],
    root: Path,
    *,
    only: Iterable[str] | None = None,
    modules: Iterable[str] = MODULES,
    max_pages: int | None = None,
    fetcher: Fetcher | None = None,
    workers: int = 8,
) -> list[Outcome]:
    fetcher = fetcher or Fetcher()
    chosen = [operators[i] for i in only] if only else list(operators.values())
    outcomes: list[Outcome] = []
    readable = []
    for op in chosen:
        if op.collectable:
            readable.append(op)
        else:
            outcomes.append(Outcome(op.id, "*", "skipped", op.unsupported_reason or "not collectable"))
    modules = tuple(modules)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for result in pool.map(lambda op: _collect_operator(fetcher, op, modules, root, max_pages), readable):
            outcomes.extend(result)

    started = datetime.now(UTC)
    summary = root / "runs" / f"{archive.stamp(started)}.json"
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text(json.dumps([asdict(o) for o in outcomes], indent=1))
    return outcomes
