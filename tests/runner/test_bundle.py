"""Bundle preparation: the digest oracle, the manifest, and refusals."""

from __future__ import annotations

import json
import sys

import pytest

from conftest import BUNDLE, RECORDED, ROOT

sys.path.insert(0, str(ROOT / "tests" / "bundle"))
import bundle_support  # noqa: E402

from runner import bundle  # noqa: E402


def test_digest_matches_the_bundle_support_oracle():
    expected = bundle_support.bundle_hash()
    assert bundle.bundle_digest(BUNDLE) == expected
    assert bundle.recorded_digest(RECORDED) == expected
    assert bundle_support.recorded_hash() == expected


def test_source_files_excludes_generated_state():
    files = bundle.source_files(BUNDLE)
    relatives = [bundle.relative(BUNDLE, path) for path in files]
    assert relatives == sorted(relatives)
    assert all("__pycache__" not in path.split("/") for path in relatives)
    assert all(not path.endswith(".pyc") for path in relatives)
    assert all(BUNDLE.joinpath(path).is_file() for path in relatives)


def test_prepare_hashes_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    manifest = tmp_path / "bundle.manifest.jsonl"
    stamp = bundle.prepare(BUNDLE, workspace, RECORDED, manifest_path=manifest)

    recorded = bundle.recorded_digest(RECORDED)
    assert stamp.recorded == recorded
    assert stamp.source_digest == recorded
    assert stamp.workspace_digest == recorded
    assert stamp.file_count == len(bundle.source_files(BUNDLE))
    assert bundle.bundle_digest(workspace) == recorded

    rows = [json.loads(line) for line in manifest.read_text().splitlines()]
    assert len(rows) == stamp.file_count
    expected = bundle.file_entries(workspace)
    assert rows == expected
    for row in rows:
        path = workspace / row["path"]
        assert path.is_file()
        assert bundle.sha256_file(path) == row["sha256"]
        assert path.stat().st_size == row["size"]

    copied = {
        path.relative_to(workspace).as_posix()
        for path in workspace.rglob("*")
        if path.is_file()
    }
    assert copied == {row["path"] for row in rows}


def test_prepare_refuses_a_mismatched_recorded_digest(tmp_path):
    workspace = tmp_path / "workspace"
    with pytest.raises(bundle.BundleError):
        bundle.prepare(BUNDLE, workspace, "0" * 64)
    assert not workspace.exists()


def test_prepare_refuses_a_non_empty_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "stale.txt").write_text("stale\n")
    with pytest.raises(bundle.BundleError):
        bundle.prepare(BUNDLE, workspace, RECORDED)
    assert (workspace / "stale.txt").read_text() == "stale\n"


def test_prepare_refuses_an_invalid_recorded_file(tmp_path):
    recorded = tmp_path / "bundle.sha256"
    recorded.write_text("not-a-digest\n")
    with pytest.raises(bundle.BundleError):
        bundle.recorded_digest(recorded)
