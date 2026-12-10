# uk-chargepoint-data

Collects UK public charge point open data, en masse, from every operator that publishes it.

Under regulation 10 of the Public Charge Point Regulations 2023, operators must publish
location, price and live availability data for free, as OCPI 2.2.1. There is no central
hub since the National Chargepoint Registry closed in November 2024, so this tool keeps
a list of every operator's feed and pulls them all into one normalised dataset.

## Inventory

[docs/INVENTORY.md](docs/INVENTORY.md) lists every known operator: whether its feed is
open, needs a free key, or is missing, where the feed lives, and whether this collector
can read it yet.

The list comes from [OEVM](https://github.com/MCRDavid/OEVM)'s operator registry
(Apache-2.0), which records the evidence behind each entry. It is copied into
`registry/oevm/` at a pinned commit. Put local fixes or additions in
`registry/local/<id>.yaml`; they are merged on top, key by key.

## Commands

| Task | Command |
|---|---|
| Install | `uv sync` |
| Tests and lint | `uv run pytest -q && uv run ruff check . && uv run ruff format --check .` |
| Regenerate the inventory | `uv run ukcp inventory` |
| Refresh the registry at the pinned commit | `uv run python scripts/sync_registry.py` |
| Move the pin to OEVM's newest commit | `uv run python scripts/sync_registry.py --ref main` |

## Keys

Many operators hand out a free key on request (bp pulse, Shell Recharge, ubitricity,
Ionity, Pod Point and others through Eco-Movement; Fastned through its own form). Each
registry entry names the environment variable that holds its key in `auth.secret_name`.
Keys are never committed.

## Licence

Code: Apache-2.0. Data: belongs to each operator, see [NOTICE](NOTICE).
