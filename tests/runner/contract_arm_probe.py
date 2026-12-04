#!/usr/bin/env python3
"""The arm probe for the launch-isolation contract scenario.

It runs as the arm inside the sandbox and records the working directory, the
selected environment keys, whether the host checkout path handed to it exists
inside the container, and whether each writable mount accepts a write.  The
observation is written to ``$TESSERA_SESSION_DIR/observation.json`` so the host
side can read it after the launch.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

SELECTED_KEYS = (
    "HOME",
    "TESSERA_HOST_ONLY_SENTINEL",
    "TESSERA_WORKER",
    "OMP_SESSION_ID",
)
WRITABLE_DIRS = (
    ("work", "/work"),
    ("sessions", "/sessions"),
    ("home", "/home/arm"),
)


def _write_probe(directory: str) -> bool:
    marker = Path(directory) / ".contract-write-probe"
    try:
        marker.write_text("written\n", encoding="utf-8")
        marker.unlink()
        return True
    except OSError:
        return False


def main(argv: list[str]) -> int:
    host_root = argv[1] if len(argv) > 1 else ""
    sessions = Path(os.environ.get("TESSERA_SESSION_DIR", "/sessions"))
    observation = {
        "argv": list(argv),
        "cwd": os.getcwd(),
        "env": {key: os.environ[key] for key in SELECTED_KEYS if key in os.environ},
        "host_root": host_root,
        "host_root_exists": os.path.lexists(host_root) if host_root else False,
        "writes": {name: _write_probe(path) for name, path in WRITABLE_DIRS},
    }
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / "observation.json").write_text(
        json.dumps(observation, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
