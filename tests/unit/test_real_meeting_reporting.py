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
                "real-meeting-slices-v1", "__overall__", "__all__", 3, 1_800_000, False, summary
            ),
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
    assert set(private_payload) == {
        "schema_version",
        "run",
        "accuracy",
        "slices",
        "performance",
        "resource",
        "private_meeting_material",
    }
    assert private_payload["private_meeting_material"]["transcript"] == CANARIES[0]
    assert private_payload["private_meeting_material"]["raw_error"]["nested"] == list(CANARIES)
    assert private_payload["accuracy"]["normalized_words"]["hits"] == 9
    assert private_payload["slices"][0]["category"] == "__overall__"
    assert private_payload["performance"]["excluded_meeting_ids"] == [CANARIES[3]]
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


def test_result_rejects_incoherent_frozen_failure_status_and_headlines() -> None:
    """Break caught: failed frozen data is published as a completed headline result."""
    result = _result(frozen_failures=1)
    mismatched_run = result.run_record.model_copy(update={"status": RunState.COMPLETED.value})

    with pytest.raises(ValueError, match="frozen failures"):
        BenchmarkResult(
            run_record=mismatched_run,
            accuracy_summary=result.accuracy_summary,
            slice_reports=result.slice_reports,
            performance_summary=result.performance_summary,
            resource_summary=result.resource_summary,
            private_meeting_material=result.private_meeting_material,
        )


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


def test_public_validator_rejects_duplicate_json_keys_before_private_value_is_hidden(
    tmp_path: Path,
) -> None:
    """Break caught: a later duplicate key hides an early private value from json.loads."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    (root / "summary.json").write_text(
        '{"accuracy":{"raw_error":"TRANSCRIPT_CANARY: chim én đọc bí mật","raw_error":"redacted"}}',
        encoding="utf-8",
    )

    issues = validate_public_artifacts(root)

    assert [issue.code for issue in issues] == ["invalid_json"]
    assert all(CANARIES[0] not in repr(issue) for issue in issues)


@pytest.mark.parametrize(
    "header",
    [
        "category,category,label,meeting_count,duration_ms,preliminary,normalized_wer,normalized_cer,semantic_normalized_wer,semantic_normalized_cer",
        "label,category,meeting_count,duration_ms,preliminary,normalized_wer,normalized_cer,semantic_normalized_wer,semantic_normalized_cer",
    ],
)
def test_public_validator_rejects_duplicate_or_reordered_csv_headers_and_formulas(
    tmp_path: Path, header: str
) -> None:
    """Break caught: CSV parser accepts a duplicate header or spreadsheet formula cell."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    (root / "slices.csv").write_text(
        header + "\n=PRIVATE_FORMULA,all,3,1800000,false,0.1,0.1,0.1,0.1\n"
    )

    issues = validate_public_artifacts(root)

    assert [issue.code for issue in issues] == ["invalid_csv"]


def test_public_validator_rejects_formula_cells_with_an_exact_header(tmp_path: Path) -> None:
    """Break caught: formula injection survives once the CSV header itself is valid."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    (root / "slices.csv").write_text(
        ",".join(
            (
                "category",
                "label",
                "meeting_count",
                "duration_ms",
                "preliminary",
                "normalized_wer",
                "normalized_cer",
                "semantic_normalized_wer",
                "semantic_normalized_cer",
            )
        )
        + "\n__overall__,__all__,3,1800000,false,=1,0.1,0.1,0.1\n",
        encoding="utf-8",
    )

    assert [issue.code for issue in validate_public_artifacts(root)] == ["invalid_csv"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.update({"accuracy": {}}),
        lambda payload: payload["resource"].update(
            {"vram": {"status": "not_available", "reason": "invented_reason"}}
        ),
    ],
)
def test_public_summary_validator_requires_complete_cross_field_safe_schema(
    tmp_path: Path, mutate
) -> None:
    """Break caught: partial data or unbounded unavailable codes pass the public schema."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    path = root / "summary.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    mutate(payload)
    path.write_text(json.dumps(payload), encoding="utf-8")

    assert [issue.code for issue in validate_public_artifacts(root)] == ["invalid_public_schema"]


def test_public_writer_omits_specific_slices_but_keeps_private_benchmark_valid(
    tmp_path: Path,
) -> None:
    """Break caught: taxonomy limits incorrectly reject private benchmark slice reports."""
    result = _result()
    result = BenchmarkResult(
        run_record=result.run_record,
        accuracy_summary=result.accuracy_summary,
        slice_reports=(
            SliceReport(
                "real-meeting-slices-v1",
                "domain",
                "private-domain",
                3,
                1_800_000,
                False,
                _summary(),
            ),
        ),
        performance_summary=result.performance_summary,
        resource_summary=result.resource_summary,
        private_meeting_material=result.private_meeting_material,
    )
    root = tmp_path / "public"

    write_public_report(result, root)

    public_bytes = b"".join(path.read_bytes() for path in root.iterdir())
    summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    assert b"private-domain" not in public_bytes
    assert (root / "slices.csv").read_text(encoding="utf-8").splitlines() == [
        "category,label,meeting_count,duration_ms,preliminary,normalized_wer,normalized_cer,semantic_normalized_wer,semantic_normalized_cer"
    ]
    assert summary["slice_publication"] == {
        "status": "not_available",
        "reason": "public_slice_taxonomy_not_versioned",
    }


def test_public_validator_rejects_regular_to_symlink_swap_without_reading_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: validation reads outside after a regular file becomes a symlink."""
    import evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    write_public_report(_result(), root)
    summary = root / "summary.json"
    outside = tmp_path / "outside.json"
    outside.write_text('{"private":"TRANSCRIPT_CANARY: chim én đọc bí mật"}', encoding="utf-8")
    original_is_link = reporting_module._is_link_or_reparse
    calls = 0

    def swap_after_check(path: Path) -> bool:
        nonlocal calls
        if path == summary:
            calls += 1
            result = original_is_link(path)
            if calls == 2:
                summary.unlink()
                summary.symlink_to(outside)
            return result
        return original_is_link(path)

    monkeypatch.setattr(reporting_module, "_is_link_or_reparse", swap_after_check)

    issues = validate_public_artifacts(root)

    assert "artifact_unreadable" in {issue.code for issue in issues}
    assert all(CANARIES[0] not in repr(issue) for issue in issues)


def test_public_validator_contains_directory_scan_races(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: a deletion or permission error in iterdir escapes with host details."""
    import evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    write_public_report(_result(), root)
    canary = "PRIVATE_ITERDIR_CANARY"

    def fail_walk(_root: Path):
        raise OSError(canary)

    monkeypatch.setattr(reporting_module, "_walk_public_files", fail_walk)

    issues = validate_public_artifacts(root)

    assert [issue.code for issue in issues] == ["artifact_scan_failed"]
    assert canary not in repr(issues)


def test_public_validator_rejects_root_symlink_swap_after_initial_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: validator follows an outside tree after its root is swapped."""
    import evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    outside = tmp_path / "outside"
    outside.mkdir()
    write_public_report(_result(), root)
    (outside / "summary.json").write_text(
        '{"private":"TRANSCRIPT_CANARY: chim én đọc bí mật"}', encoding="utf-8"
    )
    original_walk = reporting_module._walk_public_files

    def swap_then_walk(path: Path):
        root.rename(tmp_path / "public_old")
        root.symlink_to(outside, target_is_directory=True)
        return original_walk(path)

    monkeypatch.setattr(reporting_module, "_walk_public_files", swap_then_walk)

    issues = validate_public_artifacts(root)

    assert [issue.code for issue in issues] == ["unsafe_public_root"]
    assert all(CANARIES[0] not in repr(issue) for issue in issues)


def test_public_validator_rejects_ancestor_symlink_swap_after_initial_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: validator follows an outside tree when an owned ancestor is swapped."""
    import evaluation.real_meeting.reporting as reporting_module

    parent = tmp_path / "anchor-parent"
    parent.mkdir()
    root = parent / "public"
    outside = tmp_path / "outside"
    outside.mkdir()
    write_public_report(_result(), root)
    (outside / "public").mkdir()
    (outside / "public" / "summary.json").write_text(
        '{"private":"TRANSCRIPT_CANARY: chim én đọc bí mật"}', encoding="utf-8"
    )
    original_walk = reporting_module._walk_public_files

    def swap_then_walk(path: Path):
        parent.rename(tmp_path / "anchor-parent-old")
        parent.symlink_to(outside, target_is_directory=True)
        return original_walk(path)

    monkeypatch.setattr(reporting_module, "_walk_public_files", swap_then_walk)

    try:
        issues = validate_public_artifacts(root)
    except OSError as error:
        pytest.skip(f"host cannot create an ancestor directory link: {error}")

    assert [issue.code for issue in issues] == ["unsafe_public_root"]
    assert all(CANARIES[0] not in repr(issue) for issue in issues)


def test_public_validator_rechecks_root_anchor_before_reading_opened_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: an ancestor swap lets a verified outside handle be read."""
    import builtins
    import os

    import evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    outside = tmp_path / "outside"
    outside.mkdir()
    write_public_report(_result(), root)
    summary = root / "summary.json"
    outside_summary = outside / "summary.json"
    outside_summary.write_text(CANARIES[0], encoding="utf-8")
    outside_identity = reporting_module._public_path_identity(outside_summary)
    original_is_link = reporting_module._is_link_or_reparse
    original_open = builtins.open
    outside_read_calls: list[bool] = []
    summary_checks = 0

    class OutsideReadSpy:
        def __init__(self, handle) -> None:
            self._handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *_exc_info) -> None:
            self._handle.close()

        def fileno(self) -> int:
            return self._handle.fileno()

        def read(self) -> bytes:
            outside_read_calls.append(True)
            return self._handle.read()

    def swap_after_loop_anchor_check(path: Path) -> bool:
        nonlocal summary_checks
        if path == summary:
            summary_checks += 1
            if summary_checks == 2:
                root.rename(tmp_path / "public-old")
                root.symlink_to(outside, target_is_directory=True)
        return original_is_link(path)

    def track_outside_open(file, mode="r", *args, **kwargs):
        handle = original_open(file, mode, *args, **kwargs)
        identity = reporting_module._public_file_identity(os.fstat(handle.fileno()))
        if identity == outside_identity:
            return OutsideReadSpy(handle)
        return handle

    monkeypatch.setattr(reporting_module, "_is_link_or_reparse", swap_after_loop_anchor_check)
    monkeypatch.setattr(builtins, "open", track_outside_open)

    issues = validate_public_artifacts(root)

    assert [issue.code for issue in issues] == ["unsafe_public_root"]
    assert outside_read_calls == []
    assert CANARIES[0] not in repr(issues)
    assert str(outside) not in repr(issues)


def test_public_validator_rejects_restored_root_before_reading_outside_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: a restored root hides an already-open outside artifact handle."""
    import builtins
    import os

    import evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    displaced_root = tmp_path / "public-old"
    outside = tmp_path / "outside"
    outside.mkdir()
    write_public_report(_result(), root)
    summary = root / "summary.json"
    outside_summary = outside / "summary.json"
    outside_summary.write_text(CANARIES[0], encoding="utf-8")
    outside_identity = reporting_module._public_path_identity(outside_summary)
    original_is_link = reporting_module._is_link_or_reparse
    original_open = builtins.open
    outside_read_calls: list[bool] = []
    summary_checks = 0

    class OutsideReadSpy:
        def __init__(self, handle) -> None:
            self._handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *_exc_info) -> None:
            self._handle.close()

        def fileno(self) -> int:
            return self._handle.fileno()

        def read(self) -> bytes:
            outside_read_calls.append(True)
            return self._handle.read()

    def swap_capture_then_restore(path: Path) -> bool:
        nonlocal summary_checks
        result = original_is_link(path)
        if path == summary:
            summary_checks += 1
            if summary_checks == 2:
                root.rename(displaced_root)
                root.symlink_to(outside, target_is_directory=True)
            elif summary_checks == 3:
                root.unlink()
                displaced_root.rename(root)
        return result

    def track_outside_open(file, mode="r", *args, **kwargs):
        handle = original_open(file, mode, *args, **kwargs)
        identity = reporting_module._public_file_identity(os.fstat(handle.fileno()))
        if identity == outside_identity:
            return OutsideReadSpy(handle)
        return handle

    monkeypatch.setattr(reporting_module, "_is_link_or_reparse", swap_capture_then_restore)
    monkeypatch.setattr(builtins, "open", track_outside_open)

    issues = validate_public_artifacts(root)

    assert outside_read_calls == []
    assert issues
    assert {issue.code for issue in issues} <= {"unsafe_public_root", "artifact_unreadable"}
    assert CANARIES[0] not in repr(issues)
    assert str(outside) not in repr(issues)


def test_public_summary_handles_huge_json_integer_as_schema_error(tmp_path: Path) -> None:
    """Break caught: a 4000-digit JSON integer overflows float conversion in validation."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    (root / "summary.json").write_text(
        '{"schema_version":"real-meeting-public-report-v1","run":{"status":"completed"},'
        '"headline_metrics":{"normalized_wer":' + "9" * 4000 + "}}",
        encoding="utf-8",
    )

    assert [issue.code for issue in validate_public_artifacts(root)] == ["invalid_public_schema"]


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


def test_public_writer_fails_closed_when_root_swaps_during_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: a root swap between the last check and replace yields mixed generations."""
    import evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    original_replace = reporting_module.os.replace
    swapped = False

    def swap_root(source, target):
        nonlocal swapped
        if not swapped:
            swapped = True
            root.rename(tmp_path / "public_old")
            root.mkdir()
        return original_replace(source, target)

    monkeypatch.setattr(reporting_module.os, "replace", swap_root)

    with pytest.raises(ValueError, match="public output root changed"):
        write_public_report(_result(), root)

    assert not list(root.iterdir())


def test_public_validator_recurses_into_nested_directories_and_rejects_links(
    tmp_path: Path,
) -> None:
    """Break caught: a nested link is skipped because the validator only lists one level."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    nested = root / "nested"
    nested.mkdir()
    (nested / "unknown.bin").write_bytes(b"x")
    target = tmp_path / "outside.bin"
    target.write_bytes(b"x")
    try:
        (nested / "link.bin").symlink_to(target)
    except OSError as error:
        pytest.skip(f"host cannot create a symlink: {error}")

    issues = validate_public_artifacts(root)

    assert {"unknown_artifact", "unsafe_artifact"}.issubset({issue.code for issue in issues})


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


def test_cli_parse_errors_do_not_echo_private_argument_values() -> None:
    """Break caught: argparse help echoes an unknown argument carrying private data."""
    completed = subprocess.run(
        [
            sys.executable,
            "scripts/generate_real_meeting_report.py",
            "--unknown",
            CANARIES[0],
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert completed.stdout == ""
    assert completed.stderr == "report_generation_failed\n"
    assert CANARIES[0] not in completed.stderr
