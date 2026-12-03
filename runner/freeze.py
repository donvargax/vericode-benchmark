"""Freeze the arm's final workspace by path, kind, hash or target, and size.

``manifest.jsonl`` records every directory, file, and symlink below
``workspace/``; ``freeze.json`` records the digest over those rows.  A symlink
whose real path escapes the workspace refuses the freeze, because a host-side
scorer must not follow a link back into a forbidden tree.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "Entry",
    "Freeze",
    "FreezeViolation",
    "scan",
    "digest",
    "freeze",
    "verify",
    "harness_delta",
]


class FreezeViolation(RuntimeError):
    """The frozen artifact is missing, changed, or unsafe to score."""


@dataclass(frozen=True)
class Entry:
    path: str
    kind: str
    sha256: str | None
    size: int | None
    target: str | None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "sha256": self.sha256,
            "size": self.size,
            "target": self.target,
        }

    def key(self) -> tuple:
        return (self.path, self.kind, self.sha256, self.size, self.target)


@dataclass
class Freeze:
    digest: str
    files: int
    dirs: int
    symlinks: int
    entries: int
    bundle_digest: str | None
    harness_delta: dict = field(
        default_factory=lambda: {"modified": [], "added": [], "removed": []}
    )

    def to_dict(self) -> dict:
        return {
            "digest": self.digest,
            "files": self.files,
            "dirs": self.dirs,
            "symlinks": self.symlinks,
            "entries": self.entries,
            "bundle_digest": self.bundle_digest,
            "harness_delta": self.harness_delta,
        }


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _walk(directory: Path, prefix: str, entries: list[Entry]) -> None:
    with os.scandir(directory) as iterator:
        items = sorted(iterator, key=lambda item: item.name)
    for item in items:
        relative = f"{prefix}{item.name}"
        path = Path(item.path)
        if item.is_symlink():
            target = os.readlink(item.path)
            entries.append(
                Entry(
                    path=relative,
                    kind="symlink",
                    sha256=_sha256_bytes(target.encode("utf-8")),
                    size=item.stat(follow_symlinks=False).st_size,
                    target=target,
                )
            )
        elif item.is_dir(follow_symlinks=False):
            entries.append(Entry(relative, "dir", None, None, None))
            _walk(path, f"{relative}/", entries)
        elif item.is_file(follow_symlinks=False):
            entries.append(
                Entry(
                    path=relative,
                    kind="file",
                    sha256=sha256_file(path),
                    size=item.stat(follow_symlinks=False).st_size,
                    target=None,
                )
            )


def scan(workspace: Path) -> list[Entry]:
    """Every entry below ``workspace`` in ``path.encode()`` order."""
    workspace = Path(workspace)
    if not workspace.is_dir():
        raise FreezeViolation(f"workspace {workspace} is not a directory")
    entries: list[Entry] = []
    _walk(workspace, "", entries)
    entries.sort(key=lambda entry: entry.path.encode("utf-8"))
    return entries


def digest(entries: list[Entry] | tuple[Entry, ...]) -> str:
    """The freeze digest over the ordered entry tuples."""
    hasher = hashlib.sha256()
    for entry in entries:
        identity = entry.sha256 or ""
        size = "" if entry.size is None else str(entry.size)
        hasher.update(
            entry.path.encode("utf-8")
            + b"\0"
            + entry.kind.encode("ascii")
            + b"\0"
            + identity.encode("ascii")
            + b"\0"
            + size.encode("ascii")
            + b"\n"
        )
    return hasher.hexdigest()


def _write_atomic(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
    )
    try:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        os.replace(handle.name, path)
    except BaseException:
        handle.close()
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def _escaping_symlinks(workspace: Path, entries: list[Entry]) -> list[str]:
    root = os.path.realpath(workspace)
    escaping = []
    for entry in entries:
        if entry.kind != "symlink":
            continue
        resolved = os.path.realpath(os.path.join(root, entry.path))
        if resolved != root and os.path.commonpath([root, resolved]) != root:
            escaping.append(entry.path)
    return escaping


def harness_delta(workspace: Path, bundle_manifest: Path) -> dict:
    """Compare ``workspace/harness/`` with the pre-launch bundle manifest."""
    workspace = Path(workspace)
    harness = workspace / "harness"
    recorded: dict[str, str] = {}
    manifest = Path(bundle_manifest)
    if manifest.is_file():
        try:
            text = manifest.read_text(encoding="utf-8")
        except OSError as exc:
            raise FreezeViolation(
                f"bundle manifest {manifest} is unreadable: {exc}"
            ) from exc
        for number, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise FreezeViolation(
                    f"bundle manifest {manifest}:{number} is not valid JSON: {exc}"
                ) from exc
            if not isinstance(row, dict):
                raise FreezeViolation(
                    f"bundle manifest {manifest}:{number} is not a JSON object"
                )
            try:
                path = row["path"]
            except KeyError as exc:
                raise FreezeViolation(
                    f"bundle manifest {manifest}:{number} is missing required field 'path'"
                ) from exc
            if not isinstance(path, str):
                raise FreezeViolation(
                    f"bundle manifest {manifest}:{number} has a non-string path"
                )
            if path.startswith("harness/"):
                recorded[path] = row.get("sha256")
    current: dict[str, str] = {}
    if harness.is_dir():
        entries: list[Entry] = []
        _walk(harness, "harness/", entries)
        for entry in entries:
            if entry.kind in ("file", "symlink"):
                current[entry.path] = entry.sha256 or ""
    modified = sorted(
        path for path in recorded.keys() & current.keys() if recorded[path] != current[path]
    )
    added = sorted(current.keys() - recorded.keys())
    removed = sorted(recorded.keys() - current.keys())
    return {"modified": modified, "added": added, "removed": removed}


def _counts(entries: list[Entry]) -> tuple[int, int, int]:
    files = sum(1 for entry in entries if entry.kind == "file")
    dirs = sum(1 for entry in entries if entry.kind == "dir")
    symlinks = sum(1 for entry in entries if entry.kind == "symlink")
    return files, dirs, symlinks


def freeze(run_dir: Path, bundle_digest: str | None = None) -> Freeze:
    """Scan, refuse escaping symlinks, and write the manifest and digest."""
    run_dir = Path(run_dir)
    workspace = run_dir / "workspace"
    entries = scan(workspace)
    escaping = _escaping_symlinks(workspace, entries)
    if escaping:
        raise FreezeViolation(
            "symlink escapes the workspace and cannot be frozen: "
            + ", ".join(escaping)
        )
    delta = harness_delta(workspace, run_dir / "bundle.manifest.jsonl")
    freeze_digest = digest(entries)
    files, dirs, symlinks = _counts(entries)

    manifest_text = "".join(
        json.dumps(entry.to_dict(), sort_keys=True) + "\n" for entry in entries
    )
    _write_atomic(run_dir / "manifest.jsonl", manifest_text)

    record = Freeze(
        digest=freeze_digest,
        files=files,
        dirs=dirs,
        symlinks=symlinks,
        entries=len(entries),
        bundle_digest=bundle_digest,
        harness_delta=delta,
    )
    _write_atomic(
        run_dir / "freeze.json",
        json.dumps(record.to_dict(), indent=2, sort_keys=True) + "\n",
    )
    return record


def _load_json_object(path: Path, label: str) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FreezeViolation(f"{label} {path} is unreadable: {exc}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FreezeViolation(f"{label} {path} is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise FreezeViolation(f"{label} {path} is not a JSON object")
    return payload


def _read_manifest(path: Path) -> list[Entry]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FreezeViolation(f"freeze manifest {path} is unreadable: {exc}") from exc
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise FreezeViolation(
                f"freeze manifest {path}:{number} is not valid JSON: {exc}"
            ) from exc
        if not isinstance(row, dict):
            raise FreezeViolation(
                f"freeze manifest {path}:{number} is not a JSON object"
            )
        try:
            rows.append(
                Entry(
                    path=row["path"],
                    kind=row["kind"],
                    sha256=row.get("sha256"),
                    size=row.get("size"),
                    target=row.get("target"),
                )
            )
        except (KeyError, TypeError) as exc:
            raise FreezeViolation(
                f"freeze manifest {path}:{number} is missing a required field: {exc}"
            ) from exc
    return rows


def verify(run_dir: Path) -> Freeze:
    """Re-scan and require the recorded manifest and digest still hold."""
    run_dir = Path(run_dir)
    freeze_path = run_dir / "freeze.json"
    manifest_path = run_dir / "manifest.jsonl"
    if not freeze_path.is_file():
        raise FreezeViolation(f"freeze record {freeze_path} is missing")
    if not manifest_path.is_file():
        raise FreezeViolation(f"freeze manifest {manifest_path} is missing")
    record = _load_json_object(freeze_path, "freeze record")
    recorded = _read_manifest(manifest_path)
    workspace = run_dir / "workspace"
    current = scan(workspace)
    escaping = _escaping_symlinks(workspace, current)
    if escaping:
        raise FreezeViolation(
            "symlink escapes the workspace after freeze: " + ", ".join(escaping)
        )
    if [entry.key() for entry in current] != [entry.key() for entry in recorded]:
        for before, after in zip(recorded, current):
            if before.key() != after.key():
                raise FreezeViolation(
                    f"freeze manifest mismatch at {before.path}: "
                    f"recorded={before.to_dict()} current={after.to_dict()}"
                )
        raise FreezeViolation(
            f"freeze manifest entry count changed: recorded={len(recorded)} "
            f"current={len(current)}"
        )
    current_digest = digest(current)
    if current_digest != record.get("digest"):
        raise FreezeViolation(
            f"freeze digest changed: recorded={record.get('digest')} current={current_digest}"
        )
    run_json = run_dir / "run.json"
    bundle_digest = record.get("bundle_digest")
    if run_json.is_file():
        state = _load_json_object(run_json, "run state")
        bundle = state.get("bundle") or {}
        if not isinstance(bundle, dict):
            raise FreezeViolation(f"run state {run_json} has a non-object bundle record")
        expected = bundle.get("workspace_digest")
        if expected is not None and bundle_digest != expected:
            raise FreezeViolation(
                "freeze bundle digest does not match the prepared workspace digest: "
                f"freeze={bundle_digest} prepared={expected}"
            )
    files, dirs, symlinks = _counts(current)
    return Freeze(
        digest=current_digest,
        files=files,
        dirs=dirs,
        symlinks=symlinks,
        entries=len(current),
        bundle_digest=bundle_digest,
        harness_delta=record.get("harness_delta")
        or {"modified": [], "added": [], "removed": []},
    )
