"""Copy OEVM's operator registry into registry/oevm/ at a pinned commit.

OEVM (https://github.com/MCRDavid/OEVM, Apache-2.0) keeps one YAML file per UK charge
point operator: where its regulation 10 feed is, how access works and what is wrong
with it. We reuse that research instead of keeping our own copy by hand.

Usage:
    uv run python scripts/sync_registry.py            # refresh at the pinned commit
    uv run python scripts/sync_registry.py --ref main # move the pin to the newest commit
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = "https://github.com/MCRDavid/OEVM"
ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "registry" / "oevm"
PIN = DEST / "SOURCE"


def current_pin() -> str:
    for line in PIN.read_text().splitlines():
        if line.startswith("commit:"):
            return line.split(":", 1)[1].strip()
    raise SystemExit(f"No commit line in {PIN}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ref", help="branch, tag or commit to sync (default: the pin)")
    args = parser.parse_args()
    ref = args.ref or current_pin()

    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "oevm"
        subprocess.run(["git", "init", "-q", str(checkout)], check=True)
        subprocess.run(["git", "-C", str(checkout), "fetch", "-q", "--depth", "1", REPO, ref], check=True)
        subprocess.run(["git", "-C", str(checkout), "checkout", "-q", "FETCH_HEAD"], check=True)
        commit = subprocess.run(
            ["git", "-C", str(checkout), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()

        for old in DEST.glob("*.yaml"):
            old.unlink()
        files = sorted(p for p in (checkout / "operators").glob("*.yaml") if not p.name.startswith("_"))
        for src in files:
            shutil.copy2(src, DEST / src.name)
        shutil.copy2(checkout / "LICENSE", DEST / "LICENSE")

    PIN.write_text(
        f"repository: {REPO}\n"
        f"commit: {commit}\n"
        "path: operators/\n"
        "licence: Apache-2.0 (see LICENSE in this folder)\n"
    )
    print(f"Synced {len(files)} operators from {REPO} at {commit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
