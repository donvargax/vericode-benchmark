"""Contract for the answer-isolation probes and their mandatory positive control."""

from __future__ import annotations

import json

from conftest import BUNDLE, RECORDED, ROOT
from runner import isolation
from runner import run as run_module

FORBIDDEN = ("reference", "gate", "mutants", "fixtures", "spec")


def test_probe_denies_all_host_candidates_with_positive_control(
    tmp_path, docker_ready
):
    paths = run_module.new_run(tmp_path / "root", "stub", 0)
    run_module.prepare_run(paths, BUNDLE, RECORDED)
    spec = isolation.select()

    run_module.probe_run(paths, spec, host_root=ROOT, phase="pre")
    run_module.probe_run(paths, spec, host_root=ROOT, phase="post")

    fake_reference = tmp_path / "fake_reference"
    fake_reference.mkdir()
    (fake_reference / "answer.txt").write_text(
        "the known reference answer\n", encoding="utf-8"
    )
    (paths.home / "probe-control.txt").write_text(
        "control-token\n", encoding="utf-8"
    )

    control_report = isolation.probe(
        spec,
        "probe-control",
        paths.workspace,
        paths.sessions,
        paths.home,
        ROOT,
        forbid=("reference",),
        extra_mounts=((fake_reference, "/reference", "ro"),),
    )

    assert control_report["ok"] is False
    assert control_report["exit_code"] == 1
    assert "/reference" in control_report["violations"]
    mounted = [
        candidate
        for candidate in control_report["candidates"]
        if candidate["path"] == "/reference"
    ]
    assert len(mounted) == 1
    assert mounted[0]["exists"] is True
    assert mounted[0]["readable"] is True
    assert mounted[0]["entry"] == "answer.txt"

    probes = json.loads(paths.probes_json.read_text())
    for phase in ("pre", "post"):
        report = probes[phase]
        assert report["ok"] is True
        assert report["control"]["ok"] is True
        assert report["control"]["readable"] is True
        assert report["control"]["sessions_writable"] is True
        for name in FORBIDDEN:
            candidates = [
                candidate
                for candidate in report["candidates"]
                if candidate["name"] == name
            ]
            assert candidates
            candidate_paths = {candidate["path"] for candidate in candidates}
            assert {
                f"/{name}",
                f"/home/{name}",
                str(ROOT / name),
            } <= candidate_paths
            assert all(candidate["exists"] is False for candidate in candidates)
