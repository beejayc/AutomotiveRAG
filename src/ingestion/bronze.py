"""Section 3.1: Bronze Layer (Raw Immutable Snapshots & Manifest Verification).

Snapshots already-downloaded raw datasets (e.g., from ``dataset/rawdata``) into
``data/bronze/<snapshot_date>/`` and generates a unified, verifiable
``manifest.json`` recording ``source_url``, ``downloaded_at``, ``sha256``,
``byte_size``, and ``raw_line_count`` for every artifact.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

CopyMode = Literal["copy", "hardlink", "symlink"]

_HASH_CHUNK_BYTES = 1024 * 1024  # 1 MiB
_LINE_COUNT_EXTENSIONS = frozenset({".txt", ".tsv", ".csv", ".json", ".jsonl"})


@dataclass(frozen=True)
class BronzeFileEntry:
    """Metadata recorded for a single immutable file in a Bronze snapshot."""

    dataset: str
    filename: str
    relative_path: str
    source_url: str | None
    downloaded_at: str
    sha256: str
    byte_size: int
    raw_line_count: int | None
    inner_files: list[dict[str, Any]] = field(default_factory=list)
    verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "dataset": self.dataset,
            "filename": self.filename,
            "relative_path": self.relative_path,
            "source_url": self.source_url,
            "downloaded_at": self.downloaded_at,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "raw_line_count": self.raw_line_count,
            "verified": self.verified,
        }
        if self.inner_files:
            payload["inner_files"] = self.inner_files
        return payload


@dataclass(frozen=True)
class BronzeVerificationResult:
    """Result of verifying a Bronze snapshot directory against its manifest.json."""

    snapshot_dir: Path
    passed: bool
    files_checked: int
    missing_files: list[str]
    size_mismatches: list[dict[str, Any]]
    hash_mismatches: list[dict[str, Any]]


def compute_sha256(path: Path) -> str:
    """Stream-compute the lowercase hex SHA-256 digest of a file."""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_HASH_CHUNK_BYTES):
            hasher.update(chunk)
    return hasher.hexdigest()


def _count_stream_lines(stream: Any) -> int:
    """Count newline-delimited lines in a binary stream (handles missing trailing LF)."""
    line_count = 0
    last_byte = b""
    while chunk := stream.read(_HASH_CHUNK_BYTES):
        line_count += chunk.count(b"\n")
        last_byte = chunk[-1:]
    if last_byte and last_byte != b"\n":
        line_count += 1
    return line_count


def count_raw_lines(path: Path) -> tuple[int | None, list[dict[str, Any]]]:
    """Return ``(raw_line_count, inner_files)`` for a text file or ``.zip`` archive.

    For ``.zip`` archives, counts lines inside every inner text/CSV/TSV/JSON
    member and sums them as ``raw_line_count``, while also returning per-member
    counts in ``inner_files``.
    """
    suffix = path.suffix.lower()
    if suffix == ".zip":
        inner_files: list[dict[str, Any]] = []
        total_lines = 0
        has_counted_member = False
        with zipfile.ZipFile(path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                member_suffix = Path(info.filename).suffix.lower()
                member_lines: int | None = None
                if member_suffix in _LINE_COUNT_EXTENSIONS:
                    with zf.open(info, "r") as member_stream:
                        member_lines = _count_stream_lines(member_stream)
                    total_lines += member_lines
                    has_counted_member = True
                inner_files.append(
                    {
                        "filename": info.filename,
                        "uncompressed_bytes": info.file_size,
                        "raw_line_count": member_lines,
                    }
                )
        return (total_lines if has_counted_member else None), inner_files

    if suffix in _LINE_COUNT_EXTENSIONS:
        with path.open("rb") as fh:
            return _count_stream_lines(fh), []

    return None, []


def _index_existing_manifest(manifest_path: Path) -> dict[str, dict[str, Any]]:
    """Load an existing ``dataset/rawdata/manifest.json`` keyed by ``dataset/filename``."""
    if not manifest_path.is_file():
        return {}
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources = raw.get("sources", {})
    indexed: dict[str, dict[str, Any]] = {}

    def _register(dataset: str, entry: dict[str, Any]) -> None:
        fname = entry.get("filename")
        if fname:
            indexed[f"{dataset}/{fname}"] = entry

    if isinstance(sources, dict):
        for dataset, value in sources.items():
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        _register(dataset, item)
            elif isinstance(value, dict):
                if "files" in value and isinstance(value["files"], list):
                    for item in value["files"]:
                        if isinstance(item, dict):
                            _register(dataset, item)
                else:
                    _register(dataset, value)
    elif isinstance(raw.get("files"), list):
        for item in raw["files"]:
            if isinstance(item, dict) and item.get("relative_path"):
                indexed[item["relative_path"]] = item

    return indexed


def _discover_data_files(source_dir: Path) -> list[tuple[str, Path]]:
    """Discover raw dataset files under ``source_dir``, skipping manifest.json files."""
    discovered: list[tuple[str, Path]] = []
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.name == "manifest.json":
            continue
        rel = path.relative_to(source_dir)
        dataset = rel.parts[0] if len(rel.parts) > 1 else "root"
        discovered.append((dataset, path))
    return discovered


def _iso_mtime(path: Path) -> str:
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    return mtime.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_manifest_for_directory(
    directory: Path,
    *,
    existing_manifest_path: Path | None = None,
    snapshot_date: str | None = None,
    count_lines: bool = True,
) -> dict[str, Any]:
    """Build a Section 3.1 manifest dict for all raw dataset files in ``directory``.

    If ``existing_manifest_path`` is provided (or ``directory / 'manifest.json'``
    exists), ``source_url`` and ``downloaded_at`` metadata are preserved and
    existing SHA-256 digests are cross-checked.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise FileNotFoundError(f"Source directory does not exist: {directory}")

    ref_manifest = existing_manifest_path or (directory / "manifest.json")
    prior_index = _index_existing_manifest(ref_manifest)

    entries: list[BronzeFileEntry] = []
    total_bytes = 0
    datasets_seen: set[str] = set()

    for dataset, file_path in _discover_data_files(directory):
        rel_str = file_path.relative_to(directory).as_posix()
        prior = prior_index.get(rel_str, {})

        byte_size = file_path.stat().st_size
        sha256 = compute_sha256(file_path)
        prior_sha = prior.get("sha256")
        verified = (prior_sha is None) or (prior_sha == sha256)

        raw_line_count: int | None = None
        inner_files: list[dict[str, Any]] = []
        if count_lines:
            raw_line_count, inner_files = count_raw_lines(file_path)

        entry = BronzeFileEntry(
            dataset=dataset,
            filename=file_path.name,
            relative_path=rel_str,
            source_url=prior.get("source_url"),
            downloaded_at=prior.get("downloaded_at") or _iso_mtime(file_path),
            sha256=sha256,
            byte_size=byte_size,
            raw_line_count=raw_line_count,
            inner_files=inner_files,
            verified=verified,
        )
        entries.append(entry)
        total_bytes += byte_size
        datasets_seen.add(dataset)

    snap_date = snapshot_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return {
        "schema_version": "3.1",
        "snapshot_date": snap_date,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_datasets": len(datasets_seen),
        "total_files": len(entries),
        "total_bytes": total_bytes,
        "files": [e.to_dict() for e in entries],
    }


def _place_file(src: Path, dst: Path, mode: CopyMode) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        raise FileExistsError(f"Refusing to overwrite immutable Bronze file: {dst}")
    if mode == "copy":
        shutil.copy2(src, dst)
    elif mode == "hardlink":
        os.link(src, dst)
    elif mode == "symlink":
        os.symlink(src.resolve(), dst)
    else:
        raise ValueError(f"Unsupported copy_mode: {mode!r}")


def create_bronze_snapshot(
    source_dir: Path,
    bronze_root: Path,
    *,
    snapshot_date: str | None = None,
    copy_mode: CopyMode = "copy",
    count_lines: bool = True,
    overwrite_snapshot: bool = False,
) -> Path:
    """Create an immutable Bronze snapshot at ``bronze_root/<snapshot_date>/``.

    Copies (or hardlinks/symlinks) all raw dataset files from ``source_dir``
    (e.g. ``dataset/rawdata``) and writes an enriched ``manifest.json`` with
    SHA-256 digests, byte sizes, source URLs, timestamps, and raw line counts.
    """
    source_dir = Path(source_dir)
    bronze_root = Path(bronze_root)
    if not source_dir.is_dir():
        raise FileNotFoundError(f"Raw data directory not found: {source_dir}")

    snap_date = snapshot_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    snapshot_dir = bronze_root / snap_date

    if snapshot_dir.exists():
        if not overwrite_snapshot:
            raise FileExistsError(
                f"Bronze snapshot already exists (immutable): {snapshot_dir}"
            )
        shutil.rmtree(snapshot_dir)

    snapshot_dir.mkdir(parents=True, exist_ok=True)

    for _dataset, src_file in _discover_data_files(source_dir):
        rel = src_file.relative_to(source_dir)
        _place_file(src_file, snapshot_dir / rel, mode=copy_mode)

    manifest = build_manifest_for_directory(
        snapshot_dir,
        existing_manifest_path=source_dir / "manifest.json",
        snapshot_date=snap_date,
        count_lines=count_lines,
    )
    manifest_path = snapshot_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return snapshot_dir


def verify_bronze_snapshot(snapshot_dir: Path) -> BronzeVerificationResult:
    """Verify every file recorded in ``snapshot_dir/manifest.json`` on disk."""
    snapshot_dir = Path(snapshot_dir)
    manifest_path = snapshot_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Bronze manifest.json not found in {snapshot_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files")
    if not isinstance(files, list):
        raise ValueError(
            f"Expected 'files' list in Bronze manifest {manifest_path}"
        )

    missing_files: list[str] = []
    size_mismatches: list[dict[str, Any]] = []
    hash_mismatches: list[dict[str, Any]] = []

    for entry in files:
        rel_path = entry["relative_path"]
        file_path = snapshot_dir / rel_path
        if not file_path.is_file():
            missing_files.append(rel_path)
            continue

        actual_size = file_path.stat().st_size
        expected_size = entry["byte_size"]
        if actual_size != expected_size:
            size_mismatches.append(
                {
                    "relative_path": rel_path,
                    "expected_bytes": expected_size,
                    "actual_bytes": actual_size,
                }
            )

        actual_sha = compute_sha256(file_path)
        expected_sha = entry["sha256"]
        if actual_sha != expected_sha:
            hash_mismatches.append(
                {
                    "relative_path": rel_path,
                    "expected_sha256": expected_sha,
                    "actual_sha256": actual_sha,
                }
            )

    passed = not (missing_files or size_mismatches or hash_mismatches)
    return BronzeVerificationResult(
        snapshot_dir=snapshot_dir,
        passed=passed,
        files_checked=len(files),
        missing_files=missing_files,
        size_mismatches=size_mismatches,
        hash_mismatches=hash_mismatches,
    )
