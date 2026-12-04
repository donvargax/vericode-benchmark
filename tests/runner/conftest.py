"""Shared fixtures for the runner tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
STUB_ARM = Path(__file__).resolve().parent / "stub_arm.py"
STUB_SCORER = Path(__file__).resolve().parent / "stub_scorer.py"
BUNDLE = ROOT / "bundle"
RECORDED = ROOT / "tests" / "bundle" / "bundle.sha256"
CI_SCRIPT = ROOT / "scripts" / "ci.sh"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def bundle_dir() -> Path:
    return BUNDLE


@pytest.fixture(scope="session")
def recorded_digest_path() -> Path:
    return RECORDED


@pytest.fixture(scope="session")
def ci_script() -> Path:
    return CI_SCRIPT


@pytest.fixture(scope="session")
def stub_arm() -> Path:
    return STUB_ARM


@pytest.fixture(scope="session")
def stub_scorer() -> Path:
    return STUB_SCORER


@pytest.fixture(scope="session")
def docker_ready():
    from runner import isolation

    if not isolation.docker_available():
        pytest.skip(
            "docker daemon or python:3.12-slim image is unavailable; "
            "sandbox tests are skipped"
        )
    return True
