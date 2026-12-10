from pathlib import Path

import yaml

from ukcp import inventory
from ukcp.registry import Access, load_registry


def test_vendored_registry_loads():
    ops = load_registry()
    assert len(ops) > 100
    bp = ops["bp_pulse"]
    assert bp.adapter == "eco_movement_pcpr"
    assert bp.auth.name == "Authorization" and bp.auth.scheme == "Token"
    assert bp.access is Access.KEY
    assert bp.collectable
    assert ops["chargy"].access is Access.OPEN


def test_local_override_merges(tmp_path: Path):
    base, local = tmp_path / "base", tmp_path / "local"
    base.mkdir()
    local.mkdir()
    (base / "x.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "x",
                "display_name": "X",
                "adapter": "ocpi_221",
                "auth": {"method": "none"},
                "endpoints": {"locations": {"url": "https://a/locations"}},
                "engagement": {"status": "open_anonymous"},
            }
        )
    )
    (local / "x.yaml").write_text(
        yaml.safe_dump({"id": "x", "endpoints": {"statuses": {"url": "https://a/s"}}})
    )
    (local / "_ignored.yaml").write_text("id: nope\n")
    ops = load_registry([base, local])
    assert set(ops) == {"x"}
    assert set(ops["x"].endpoints) == {"locations", "statuses"}
    assert ops["x"].collectable


def test_unsupported_reason():
    ops = load_registry()
    assert ops["tesla"].unsupported_reason == "no locations URL known"
    assert "adapter" in (ops["monta"].unsupported_reason or "")


def test_inventory_is_up_to_date():
    from ukcp.cli import _source_commit

    path = Path(__file__).resolve().parent.parent / "docs" / "INVENTORY.md"
    assert path.read_text() == inventory.render(load_registry(), _source_commit())
