"""Tests for Section 3.1: Bronze Layer (Raw Immutable Snapshots & Manifest)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from ingestion.bronze import (
    build_manifest_for_directory,
    compute_sha256,
    count_raw_lines,
    create_bronze_snapshot,
    verify_bronze_snapshot,
)
from ingestion.config import DEFAULT_RAWDATA_DIR


def _make_sample_rawdata(tmp_path: Path) -> Path:
    """Create a mini rawdata directory with plain + zipped files and a prior manifest."""
    raw = tmp_path / "rawdata"
    (raw / "recalls").mkdir(parents=True)
    (raw / "dtc").mkdir(parents=True)

    # Plain spec file (3 lines, no trailing newline on last line)
    spec_file = raw / "recalls" / "RCL.txt"
    spec_file.write_text("line1\nline2\nline3", encoding="utf-8")

    # Zipped TSV file (2 lines inside)
    zip_path = raw / "recalls" / "SAMPLE_RCL.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("SAMPLE_RCL.txt", "row1\tval1\nrow2\tval2\n")

    # JSON file (1 line)
    json_path = raw / "dtc" / "sample.json"
    json_path.write_text('[{"code":"P0301"}]\n', encoding="utf-8")

    prior_manifest = {
        "snapshot_date": "2026-12-04T21:07:58Z",
        "sources": {
            "recalls": [
                {
                    "source_url": "https://static.nhtsa.gov/odi/ffdd/rcl/RCL.txt",
                    "filename": "RCL.txt",
                    "downloaded_at": "2026-12-04T21:06:44Z",
                    "sha256": compute_sha256(spec_file),
                    "byte_size": spec_file.stat().st_size,
                },
                {
                    "source_url": "https://static.nhtsa.gov/odi/ffdd/rcl/SAMPLE_RCL.zip",
                    "filename": "SAMPLE_RCL.zip",
                    "downloaded_at": "2026-12-04T21:06:45Z",
                    "sha256": compute_sha256(zip_path),
                    "byte_size": zip_path.stat().st_size,
                },
            ],
            "dtc": {
                "dataset": "dtc",
                "files": [
                    {
                        "source_url": "https://example.org/sample.json",
                        "filename": "sample.json",
                        "downloaded_at": "2026-12-04T21:06:52Z",
                        "sha256": compute_sha256(json_path),
                        "byte_size": json_path.stat().st_size,
                    }
                ],
            },
        },
    }
    (raw / "manifest.json").write_text(json.dumps(prior_manifest), encoding="utf-8")
    return raw


def test_create_and_verify_bronze_snapshot(tmp_path: Path) -> None:
    raw_dir = _make_sample_rawdata(tmp_path)
    bronze_root = tmp_path / "bronze"

    snapshot_dir = create_bronze_snapshot(
        raw_dir,
        bronze_root,
        snapshot_date="2026-12-04",
        copy_mode="copy",
    )
    assert snapshot_dir == bronze_root / "2026-12-04"
    manifest_path = snapshot_dir / "manifest.json"
    assert manifest_path.is_file()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "3.1"
    assert manifest["snapshot_date"] == "2026-12-04"
    assert manifest["total_files"] == 3
    assert manifest["total_datasets"] == 2

    by_rel = {f["relative_path"]: f for f in manifest["files"]}
    assert by_rel["recalls/RCL.txt"]["raw_line_count"] == 3
    assert by_rel["recalls/RCL.txt"]["source_url"] == "https://static.nhtsa.gov/odi/ffdd/rcl/RCL.txt"
    assert by_rel["recalls/RCL.txt"]["downloaded_at"] == "2026-12-04T21:06:44Z"
    assert by_rel["recalls/RCL.txt"]["verified"] is True

    zip_entry = by_rel["recalls/SAMPLE_RCL.zip"]
    assert zip_entry["raw_line_count"] == 2
    assert zip_entry["inner_files"][0]["filename"] == "SAMPLE_RCL.txt"
    assert zip_entry["inner_files"][0]["raw_line_count"] == 2

    assert by_rel["dtc/sample.json"]["raw_line_count"] == 1
    assert by_rel["dtc/sample.json"]["source_url"] == "https://example.org/sample.json"

    verification = verify_bronze_snapshot(snapshot_dir)
    assert verification.passed is True
    assert verification.files_checked == 3
    assert verification.missing_files == []
    assert verification.size_mismatches == []
    assert verification.hash_mismatches == []


def test_bronze_snapshot_is_immutable_by_default(tmp_path: Path) -> None:
    raw_dir = _make_sample_rawdata(tmp_path)
    bronze_root = tmp_path / "bronze"

    create_bronze_snapshot(raw_dir, bronze_root, snapshot_date="2026-12-04")
    with pytest.raises(FileExistsError):
        create_bronze_snapshot(raw_dir, bronze_root, snapshot_date="2026-12-04")


def test_verify_bronze_snapshot_detects_tampering_and_missing(tmp_path: Path) -> None:
    raw_dir = _make_sample_rawdata(tmp_path)
    bronze_root = tmp_path / "bronze"
    snapshot_dir = create_bronze_snapshot(raw_dir, bronze_root, snapshot_date="2026-12-04")

    # Tamper with RCL.txt (different content & size)
    (snapshot_dir / "recalls" / "RCL.txt").write_text(
        "tampered content with different byte length!", encoding="utf-8"
    )
    # Delete sample.json
    (snapshot_dir / "dtc" / "sample.json").unlink()

    result = verify_bronze_snapshot(snapshot_dir)
    assert result.passed is False
    assert result.missing_files == ["dtc/sample.json"]
    assert len(result.size_mismatches) == 1
    assert result.size_mismatches[0]["relative_path"] == "recalls/RCL.txt"
    assert len(result.hash_mismatches) == 1
    assert result.hash_mismatches[0]["relative_path"] == "recalls/RCL.txt"


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "manifest.json").is_file(),
    reason="Local dataset/rawdata not present",
)
def test_real_rawdata_subset_manifest_and_line_counts(tmp_path: Path) -> None:
    """Sample integration test verifying real downloaded investigations & EPA files."""
    subset = tmp_path / "raw_subset"
    (subset / "investigations").mkdir(parents=True)
    (subset / "epa").mkdir(parents=True)

    # Hardlink/symlink small real archives into a temp source to test snapshot speed
    for rel in [
        "investigations/FLAT_INV.zip",
        "investigations/INV.txt",
        "epa/vehicles.csv.zip",
    ]:
        src = DEFAULT_RAWDATA_DIR / rel
        dst = subset / rel
        dst.symlink_to(src.resolve())

    manifest = build_manifest_for_directory(
        subset,
        existing_manifest_path=DEFAULT_RAWDATA_DIR / "manifest.json",
        snapshot_date="2026-12-04",
        count_lines=True,
    )
    by_rel = {f["relative_path"]: f for f in manifest["files"]}

    # Verify SHA-256 matches the existing dataset/rawdata/manifest.json
    assert by_rel["investigations/FLAT_INV.zip"]["verified"] is True
    assert by_rel["investigations/FLAT_INV.zip"]["raw_line_count"] > 10_000
    assert by_rel["investigations/FLAT_INV.zip"]["source_url"] == (
        "https://static.nhtsa.gov/odi/ffdd/inv/FLAT_INV.zip"
    )

    assert by_rel["epa/vehicles.csv.zip"]["verified"] is True
    # 1 header + 50,744 data rows = 50,745 lines
    assert by_rel["epa/vehicles.csv.zip"]["raw_line_count"] == 50_745
