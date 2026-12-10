"""Command line entry point: `ukcp <command>`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import inventory, registry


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ukcp", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    inv = sub.add_parser("inventory", help="write docs/INVENTORY.md from the registry")
    inv.add_argument("--out", type=Path, default=registry.ROOT / "docs" / "INVENTORY.md")
    inv.add_argument("--check", action="store_true", help="fail if the file is out of date")
    inv.set_defaults(func=cmd_inventory)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
