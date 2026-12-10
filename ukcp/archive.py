"""Raw archive: every page fetched, as received, gzipped JSON."""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from .fetch import Page


def stamp(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def write_snapshot(
    root: Path, operator_id: str, endpoint: str, started: datetime, pages: Iterable[Page]
) -> Path:
    """Write one module of one operator as a single file, and return its path.

    Layout: <root>/raw/<operator>/<endpoint>/<started>.json.gz holding
    {"operator", "endpoint", "started_at", "pages": [{"url", "fetched_at", "total"}],
    "items": [...]}.
    """
    items: list = []
    meta: list = []
    for page in pages:
        items.extend(page.items)
        meta.append({"url": page.url, "fetched_at": page.fetched_at.isoformat(), "total": page.total})
    path = root / "raw" / operator_id / endpoint / f"{stamp(started)}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(
            {
                "operator": operator_id,
                "endpoint": endpoint,
                "started_at": started.isoformat(),
                "pages": meta,
                "items": items,
            },
            fh,
            separators=(",", ":"),
        )
    tmp.replace(path)
    return path


def latest(root: Path, operator_id: str, endpoint: str) -> Path | None:
    files = sorted((root / "raw" / operator_id / endpoint).glob("*.json.gz"))
    return files[-1] if files else None


def read_snapshot(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)
