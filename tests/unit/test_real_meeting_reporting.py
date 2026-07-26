from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from evaluation.metrics import EditStatistics
from evaluation.real_meeting.performance_metrics import (
    MetricUnavailable,
    PercentileSummary,
    PerformanceSummary,
    ResourceSamplingSummary,
)
from evaluation.real_meeting.privacy import validate_private_root
from evaluation.real_meeting.reporting import (
    BenchmarkResult,
    validate_public_artifacts,
    write_private_report,
    write_public_report,
)
from evaluation.real_meeting.run_state import RunState
from evaluation.real_meeting.schema import RunRecord
from evaluation.real_meeting.scoring import MeetingScore, aggregate_scores
from evaluation.real_meeting.slices import SliceReport

CANARIES = (
    "TRANSCRIPT_CANARY: chim én đọc bí mật",
    "SUBJECT_KEY_CANARY",
    r"C:\\private\\recordings\\meeting.wav",
    "meeting-private-001",
    "private-meeting.wav",
    "sha256:" + "a" * 64,
)


def _summary(*, frozen_failures: int = 0):
    score = MeetingScore(
        meeting_id="meeting-private-001",
        normalized_words=EditStatistics(9, 1, 0, 0),
        normalized_characters=EditStatistics(19, 1, 0, 0),
        semantic_normalized_words=EditStatistics(9, 1, 0, 0),
        semantic_normalized_characters=EditStatistics(19, 1, 0, 0),
        substitution_events=(("synthetic", "alternate"),),
    )
    return aggregate_scores((score,), frozen_failures=frozen_failures)


def _result(*, frozen_failures: int = 0) -> BenchmarkResult:
    summary = _summary(frozen_failures=frozen_failures)
    run = RunRecord(
        run_id="private-run-001",
        experiment_id="private-experiment-001",
        dataset_hash="sha256:" + "b" * 64,
        test_hash="sha256:" + "c" * 64,
        config_hash="sha256:" + "d" * 64,
        model_hash="sha256:" + "e" * 64,
        status=(RunState.COMPLETED_WITH_FAILURES if frozen_failures else RunState.COMPLETED).value,
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        completed_at=datetime(2026, 1, 1, 0, 1, tzinfo=UTC),
    )
    performance = PerformanceSummary(
        meeting_count=1,
        included_meeting_count=0,
        excluded_meeting_count=1,
        excluded_meeting_ids=(CANARIES[3],),
        corpus_rtf=None,
        per_meeting_rtf=PercentileSummary(None, None, None),
        model_call_seconds=PercentileSummary(None, None, None),
        stt_wall_seconds=PercentileSummary(None, None, None),
        job_e2e_seconds=PercentileSummary(None, None, None),
    )
    resource = ResourceSamplingSummary(
        sample_count=1,
        peak_rss_bytes=123,
        peak_vram_bytes=None,
        vram_unavailable=MetricUnavailable("optional_dependency_unavailable", "benchmark-gpu"),
    )
    return BenchmarkResult(
        run_record=run,
        accuracy_summary=summary,
        slice_reports=(
            SliceReport(
                "real-meeting-slices-v1", "domain", "synthetic", 3, 1_800_000, False, summary
            ),
            SliceReport("real-meeting-slices-v1", "accent", "suppressed", 1, 1, True, None),
        ),
        performance_summary=performance,
        resource_summary=resource,
        private_meeting_material={
            "meeting_id": CANARIES[3],
            "subject_key": CANARIES[1],
            "transcript": CANARIES[0],
            "audio_path": CANARIES[2],
            "filename": CANARIES[4],
            "audio_sha256": CANARIES[5],
            "raw_error": {"nested": list(CANARIES)},
        },
    )


def _location(tmp_path: Path):
    repository = tmp_path / "repository"
    private = tmp_path / "private"
    repository.mkdir()
    private.mkdir()
    return validate_private_root(private, repository)


def test_reports_project_aggregate_public_data_and_retain_private_material(tmp_path: Path) -> None:
    """Break caught: serializing private result material into the public projection."""
    result = _result()
    location = _location(tmp_path)

    private_records = write_private_report(result, location, PurePosixPath("reports/private.json"))
    public_root = tmp_path / "public"
    public_records = write_public_report(result, public_root)

    private_bytes = (location.root / "reports/private.json").read_bytes()
    public_bytes = b"".join(path.read_bytes() for path in public_root.iterdir())
    assert len(private_records) == 1
    assert {record.scope for record in public_records} == {"public"}
    private_payload = json.loads(private_bytes)
    assert private_payload["private_meeting_material"]["transcript"] == CANARIES[0]
    assert private_payload["private_meeting_material"]["raw_error"]["nested"] == list(CANARIES)
    assert all(canary.encode() not in public_bytes for canary in CANARIES)
    assert b"suppressed" not in public_bytes
    assert validate_public_artifacts(public_root) == ()


def test_frozen_failures_null_headlines_and_keep_unavailable_reasons(tmp_path: Path) -> None:
    """Break caught: a frozen failure exposes a fabricated or zero metric."""
    write_public_report(_result(frozen_failures=1), tmp_path / "public")

    payload = json.loads((tmp_path / "public" / "summary.json").read_text(encoding="utf-8"))

    assert payload["headline_metrics"] is None
    assert payload["resource"]["peak_vram_bytes"] is None
    assert payload["resource"]["vram"] == {
        "status": "not_available",
        "reason": "optional_dependency_unavailable",
    }


@pytest.mark.parametrize(
    ("filename", "content", "code"),
    [
        ("unknown.bin", b"x", "unknown_artifact"),
        ("summary.json", b"{not json", "invalid_json"),
        ("slices.csv", b"category,label\nprivate,meeting-private-001\n", "invalid_csv"),
        ("report.md", b"PRIVATE_MARKDOWN_CANARY", "invalid_markdown"),
    ],
)
def test_public_validator_rejects_unknown_or_malformed_artifacts_without_echoing_values(
    tmp_path: Path, filename: str, content: bytes, code: str
) -> None:
    """Break caught: a malformed public artifact leaks its raw private payload in diagnostics."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    (root / filename).write_bytes(content)

    issues = validate_public_artifacts(root)

    assert any(issue.code == code for issue in issues)
    assert all("meeting-private-001" not in repr(issue) for issue in issues)
    assert all("PRIVATE_MARKDOWN_CANARY" not in repr(issue) for issue in issues)


def test_public_validator_rejects_nested_private_fields_and_symlinks(tmp_path: Path) -> None:
    """Break caught: alternate/nested encodings bypass public allowlist validation."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    payload = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    payload["accuracy"]["raw_error"] = {"meeting_id": "meeting-private-001"}
    (root / "summary.json").write_text(json.dumps(payload), encoding="utf-8")
    target = tmp_path / "outside.json"
    target.write_text("{}", encoding="utf-8")
    try:
        (root / "linked.json").symlink_to(target)
    except OSError as error:
        pytest.skip(f"host cannot create a symlink: {error}")

    issues = validate_public_artifacts(root)

    assert {"forbidden_private_field", "unsafe_artifact"}.issubset({issue.code for issue in issues})
    assert all("meeting-private-001" not in repr(issue) for issue in issues)


def test_private_writer_revalidates_location_immediately_before_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: a root swap between temporary write and replace receives private data."""
    location = _location(tmp_path)
    relative = PurePosixPath("reports/private.json")
    original = type(location).resolve_output
    calls = 0

    def swap_root(capability, path: PurePosixPath):
        nonlocal calls
        if path == relative:
            calls += 1
            if calls == 1:
                capability.root.rename(tmp_path / "private_old")
                capability.root.mkdir()
        return original(capability, path)

    monkeypatch.setattr(type(location), "resolve_output", swap_root)

    with pytest.raises(ValueError, match="root changed"):
        write_private_report(_result(), location, relative)

    assert not (tmp_path / "private_old" / relative).exists()


def test_public_writer_rejects_symlink_output_root(tmp_path: Path) -> None:
    """Break caught: public output escapes its explicitly selected root through a link."""
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "public-link"
    try:
        root.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"host cannot create a symlink: {error}")

    with pytest.raises(ValueError, match="public output root"):
        write_public_report(_result(), root)
    assert not list(outside.iterdir())


def test_public_writer_rejects_symlink_ancestor_of_output_root(tmp_path: Path) -> None:
    """Break caught: output escapes its selected root through a linked parent."""
    outside = tmp_path / "outside"
    outside.mkdir()
    linked_parent = tmp_path / "linked-parent"
    try:
        linked_parent.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"host cannot create a symlink: {error}")

    with pytest.raises(ValueError, match="public output root"):
        write_public_report(_result(), linked_parent / "report")
    assert not (outside / "report").exists()


def test_validator_is_safe_for_missing_root(tmp_path: Path) -> None:
    """Break caught: a missing root surfaces a host-specific filesystem path."""
    issues = validate_public_artifacts(tmp_path / "missing")
    assert [issue.code for issue in issues] == ["public_root_unavailable"]
    assert all(str(tmp_path) not in repr(issue) for issue in issues)


def test_cli_writes_only_safe_public_artifact_metadata(tmp_path: Path) -> None:
    """Break caught: CLI echoing serialized private data or its source path."""
    result = _result()
    serialized = {
        "run": result.run_record.model_dump(mode="json"),
        "accuracy": {
            "meeting_count": result.accuracy_summary.meeting_count,
            "frozen_failures": result.accuracy_summary.frozen_failures,
            "headline_metrics": result.accuracy_summary.headline_metrics.as_dict(),
        },
        "private_meeting_material": {"transcript": CANARIES[0]},
    }
    input_path = tmp_path / "private-input.json"
    input_path.write_text(json.dumps(serialized), encoding="utf-8")
    public_root = tmp_path / "public"

    completed = subprocess.run(
        [
            sys.executable,
            "scripts/generate_real_meeting_report.py",
            "--input",
            str(input_path),
            "--public-output",
            str(public_root),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0
    expected_metadata = "public_artifacts=summary.json,slices.csv,report.md validation_issues=0"
    assert expected_metadata in completed.stdout
    assert CANARIES[0] not in completed.stdout + completed.stderr
    assert str(input_path) not in completed.stdout + completed.stderr
