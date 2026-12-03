#!/usr/bin/env python3
"""A stub arm: writes a transcript, an environment snapshot, and a workspace file.

Invoked inside the sandbox as ``python3 /home/arm/stub_arm.py``.  Timestamps
are real, so the runner's transcript/wall-clock cross-check is exercised.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sleep", type=float, default=0.0)
    parser.add_argument("--exit", type=int, default=0)
    args = parser.parse_args()

    sessions = Path(os.environ.get("TESSERA_SESSION_DIR", "/sessions"))
    workspace = Path(os.environ.get("TESSERA_WORKSPACE", "/work"))
    sessions.mkdir(parents=True, exist_ok=True)
    workspace.mkdir(parents=True, exist_ok=True)

    (sessions / "env.json").write_text(
        json.dumps(
            {"env": dict(os.environ), "cwd": os.getcwd(), "argv": list(sys.argv)},
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    (workspace / "arm_added.txt").write_text("arm artifact\n", encoding="utf-8")

    usage = {
        "input": 100,
        "output": 50,
        "cacheRead": 25,
        "cacheWrite": 0,
        "totalTokens": 175,
        "reasoningTokens": 5,
        "cost": {
            "input": 0.001,
            "output": 0.002,
            "cacheRead": 0.003,
            "cacheWrite": 0,
            "total": 0.006,
        },
    }
    auxiliary_usage = {
        "input": 10,
        "output": 5,
        "cacheRead": 0,
        "cacheWrite": 0,
        "totalTokens": 15,
        "cost": {
            "input": 0.0001,
            "output": 0.0002,
            "cacheRead": 0,
            "cacheWrite": 0,
            "total": 0.0003,
        },
    }
    records = [
        {
            "type": "session",
            "version": 3,
            "id": "stub-session",
            "timestamp": now(),
            "cwd": str(workspace),
        },
        {
            "type": "message",
            "id": "stub-user",
            "timestamp": now(),
            "message": {"role": "user", "content": [{"type": "text", "text": "run"}]},
        },
        {
            "type": "message",
            "id": "stub-assistant",
            "timestamp": now(),
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "done"}],
                "usage": usage,
                "contextSnapshot": {"promptTokens": 125},
            },
        },
        {
            "type": "model_usage",
            "id": "stub-auxiliary",
            "timestamp": now(),
            "purpose": "auto-thinking",
            "role": "judge",
            "usage": auxiliary_usage,
        },
        {
            "type": "custom",
            "customType": "tool_execution_start",
            "id": "stub-tool",
            "timestamp": now(),
            "data": {"toolName": "read"},
        },
    ]
    with (sessions / "session.jsonl").open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")

    if args.sleep:
        time.sleep(args.sleep)
    return args.exit


if __name__ == "__main__":
    raise SystemExit(main())
