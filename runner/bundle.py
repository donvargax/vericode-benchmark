"""Prepare a workspace from the frozen task bundle and hash it.

The bundle digest is the documented algorithm from the bundle's own support
module: every non-bytecode file below the bundle root contributes
``relative_path + "\\0" + sha256 + "\\n"`` in sorted relative-path order to a
single fresh SHA-256.  This module reimplements that algorithm rather than
importing test-side support code.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "BundleError",
    "BundleStamp",
    "source_files",
    "relative",
    "sha256_file",
    "bundle_digest",
    "recorded_digest",
    "file_entries",
    "write_manifest",
    "prepare",
]

_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_EXCLUDED_PARTS = frozenset({"__pycache__", ".pytest_cache"})


class BundleError(RuntimeError):
    """The frozen bundle cannot be prepared or verified."""


@dataclass(frozen=True)
class BundleStamp:
    """The digests recorded by a successful preparation."""

    recorded: str
    source_digest: str
    workspace_digest: str
    file_count: int

    def to_dict(self) -> dict:
        return {
            "recorded": self.recorded,
            "source_digest": self.source_digest,
            "workspace_digest": self.workspace_digest,
            "files": self.file_count,
        }


def source_files(root: Path) -> tuple[Path, ...]:
    """Every bundle source file below ``root`` in relative-path order.

    Interpreter bytecode and pytest's cache directory are run state created by
    exercising the tests; they are not bundle content and are excluded.
    """
    root = Path(root)
    if not root.exists():
        return ()
    files = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if _EXCLUDED_PARTS.intersection(rel.parts) or path.suffix == ".pyc":
            continue
        files.append(path)
    return tuple(sorted(files, key=lambda path: path.relative_to(root).as_posix()))


def relative(root: Path, path: Path) -> str:
    """``path`` relative to ``root`` with POSIX separators."""
    return Path(path).relative_to(Path(root)).as_posix()


def sha256_file(path: Path) -> str:
    """The SHA-256 hex digest of one file's bytes."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bundle_digest(root: Path) -> str:
    """The documented digest over every non-bytecode file in ``root``."""
    root = Path(root)
    pairs = [(relative(root, path), sha256_file(path)) for path in source_files(root)]
    pairs.sort(key=lambda pair: pair[0].encode("utf-8"))
    digest = hashlib.sha256()
    for path_text, file_digest in pairs:
        digest.update(
            path_text.encode("utf-8") + b"\0" + file_digest.encode("ascii") + b"\n"
        )
    return digest.hexdigest()


def _is_digest(text: str) -> bool:
    return bool(_DIGEST_RE.match(text))


def recorded_digest(path: Path) -> str:
    """The recorded bundle digest read from ``path``, shape-checked."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise BundleError(f"cannot read recorded bundle digest {path}: {exc}") from exc
    if not _is_digest(text):
        raise BundleError(
            f"recorded bundle digest {path} is not 64 lowercase hex characters: {text!r}"
        )
    return text


def _coerce_recorded(recorded) -> str:
    if isinstance(recorded, Path):
        return recorded_digest(recorded)
    if isinstance(recorded, str):
        if _is_digest(recorded):
            return recorded
        candidate = Path(recorded)
        if candidate.is_file():
            return recorded_digest(candidate)
    raise BundleError(
        "recorded digest must be 64 lowercase hex characters or a readable file path "
        f"containing one, got {recorded!r}"
    )


def file_entries(root: Path) -> list[dict]:
    """One ``{path, sha256, size}`` row per source file, sorted by path bytes."""
    root = Path(root)
    rows = [
        {
            "path": relative(root, path),
            "sha256": sha256_file(path),
            "size": path.stat().st_size,
        }
        for path in source_files(root)
    ]
    rows.sort(key=lambda row: row["path"].encode("utf-8"))
    return rows


def write_manifest(path: Path, root: Path) -> list[dict]:
    """Write the per-file bundle manifest to ``path`` and return its rows."""
    path = Path(path)
    rows = file_entries(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
        handle.flush()
    return rows


def _difference(source: Path, workspace: Path) -> str:
    expected = {row["path"]: row for row in file_entries(source)}
    found = {row["path"]: row for row in file_entries(workspace)}
    for path in sorted(set(expected) | set(found)):
        before = expected.get(path)
        after = found.get(path)
        if before != after:
            return path
    return "<unknown>"


def prepare(
    source: Path,
    workspace: Path,
    recorded,
    manifest_path: Path | None = None,
) -> BundleStamp:
    """Copy the frozen bundle into ``workspace`` and verify both digests.

    A recorded-hash mismatch refuses before a workspace is created.  A target
    that exists and is non-empty is refused rather than mixed with new bytes.
    """
    source = Path(source)
    workspace = Path(workspace)
    recorded_text = _coerce_recorded(recorded)

    if not source.is_dir():
        raise BundleError(f"bundle source {source} is not a directory")

    source_digest = bundle_digest(source)
    if source_digest != recorded_text:
        raise BundleError(
            "bundle source digest does not match the recorded digest: "
            f"source={source_digest} recorded={recorded_text}"
        )

    if workspace.exists() and any(workspace.iterdir()):
        raise BundleError(f"workspace {workspace} already exists and is not empty")

    files = source_files(source)
    for path in files:
        target = workspace / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    if not workspace.exists():
        workspace.mkdir(parents=True, exist_ok=True)

    workspace_digest = bundle_digest(workspace)
    if workspace_digest != recorded_text:
        first = _difference(source, workspace)
        raise BundleError(
            "copied workspace digest does not match the recorded digest: "
            f"workspace={workspace_digest} recorded={recorded_text} first_difference={first}"
        )

    if manifest_path is None:
        manifest_path = workspace.parent / "bundle.manifest.jsonl"
    write_manifest(manifest_path, workspace)

    return BundleStamp(
        recorded=recorded_text,
        source_digest=source_digest,
        workspace_digest=workspace_digest,
        file_count=len(files),
    )
