#!/usr/bin/env python3
"""A stub scorer: writes a marker and optionally mutates the workspace."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--marker", required=True)
    parser.add_argument("--mutate", action="store_true")
    args = parser.parse_args()

    Path(args.marker).write_text("scorer ran\n", encoding="utf-8")
    if args.mutate:
        target = Path.cwd() / "impl.py"
        with target.open("a", encoding="utf-8") as handle:
            handle.write("\n# scorer mutation\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
