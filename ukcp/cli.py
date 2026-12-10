"""Command line entry point: `ukcp <command>`."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import collect, inventory, registry


def _source_commit() -> str | None:
    pin = registry.ROOT / "registry" / "oevm" / "SOURCE"
    if pin.exists():
        for line in pin.read_text().splitlines():
            if line.startswith("commit:"):
                return line.split(":", 1)[1].strip()
    return None


def cmd_inventory(args: argparse.Namespace) -> int:
    text = inventory.render(registry.load_registry(), _source_commit())
    if args.check:
        current = args.out.read_text() if args.out.exists() else ""
        if current != text:
            print(f"{args.out} is out of date; run `uv run ukcp inventory`", file=sys.stderr)
            return 1
        return 0
    args.out.write_text(text)
    print(f"Wrote {args.out}")
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ops = registry.load_registry()
    unknown = set(args.only or []) - set(ops)
    if unknown:
        print(f"Unknown operators: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    outcomes = collect.run(ops, args.out, only=args.only, modules=args.modules, max_pages=args.max_pages)
    ok = [o for o in outcomes if o.result == "ok"]
    errors = [o for o in outcomes if o.result == "error"]
    keys = sorted({o.missing_key for o in outcomes if o.missing_key})
    print(f"{len(ok)} modules fetched, {sum(o.items for o in ok)} records, {len(errors)} errors.")
    for o in errors:
        print(f"  error {o.operator} {o.endpoint}: {o.detail}")
    if keys:
        print(f"  no key set for: {', '.join(keys)}")
    return 1 if errors and not ok else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ukcp", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    inv = sub.add_parser("inventory", help="write docs/INVENTORY.md from the registry")
    inv.add_argument("--out", type=Path, default=registry.ROOT / "docs" / "INVENTORY.md")
    inv.add_argument("--check", action="store_true", help="fail if the file is out of date")
    inv.set_defaults(func=cmd_inventory)

    col = sub.add_parser("collect", help="fetch every readable feed into the raw archive")
    col.add_argument("--out", type=Path, default=registry.ROOT / "data")
    col.add_argument("--only", nargs="+", metavar="ID", help="operator ids (default: all readable)")
    col.add_argument("--modules", nargs="+", choices=collect.MODULES, default=list(collect.MODULES))
    col.add_argument("--max-pages", type=int, help="stop each module after this many pages")
    col.set_defaults(func=cmd_collect)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
