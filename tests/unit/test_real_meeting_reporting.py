from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from vietmeet.evaluation.metrics import EditStatistics
from vietmeet.evaluation.real_meeting.performance_metrics import (
    MetricUnavailable,
    PercentileSummary,
    PerformanceSummary,
    ResourceSamplingSummary,
)
from vietmeet.evaluation.real_meeting.privacy import validate_private_root
from vietmeet.evaluation.real_meeting.reporting import (
    BenchmarkResult,
    validate_public_artifacts,
    write_private_report,
    write_public_report,
)
from vietmeet.evaluation.real_meeting.run_state import RunState
from vietmeet.evaluation.real_meeting.schema import RunRecord
from vietmeet.evaluation.real_meeting.scoring import MeetingScore, aggregate_scores
from vietmeet.evaluation.real_meeting.slices import SliceReport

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
                "real-meeting-slices-v1", "__overall__", "__all__", 1, 1_800_000, False, summary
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


def _with_slices(result: BenchmarkResult, *reports: SliceReport) -> BenchmarkResult:
    return BenchmarkResult(
        run_record=result.run_record,
        accuracy_summary=result.accuracy_summary,
        slice_reports=tuple(reports),
        performance_summary=result.performance_summary,
        resource_summary=result.resource_summary,
        private_meeting_material=result.private_meeting_material,
    )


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
    report = (tmp_path / "public" / "report.md").read_text(encoding="utf-8")
    assert "status: completed_with_failures" in report
    assert "frozen_failures: 1" in report
    assert "headline_metrics: not_available" in report
    assert "normalized_wer: not_available" in report
    assert "normalized_cer: not_available" in report
    assert "semantic_normalized_wer: not_available" in report
    assert "semantic_normalized_cer: not_available" in report


def test_public_summary_and_markdown_publish_authoritative_aggregate_identity(
    tmp_path: Path,
) -> None:
    """Break caught: public Markdown omits identity, counts, or exact headline values."""
    root = tmp_path / "public"

    write_public_report(_result(), root)

    payload = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    assert payload["run"] == {
        "status": "completed",
        "dataset_hash": "sha256:" + "b" * 64,
        "config_hash": "sha256:" + "d" * 64,
    }
    assert (root / "report.md").read_text(encoding="utf-8") == (
        "# VietMeet benchmark report\n"
        "schema_version: real-meeting-public-report-v1\n"
        f"dataset_hash: {'sha256:' + 'b' * 64}\n"
        f"config_hash: {'sha256:' + 'd' * 64}\n"
        "status: completed\n"
        "meeting_count: 1\n"
        "frozen_failures: 0\n"
        "headline_metrics: available\n"
        "normalized_wer: 0.1\n"
        "normalized_cer: 0.05\n"
        "semantic_normalized_wer: 0.1\n"
        "semantic_normalized_cer: 0.05\n"
        "slice_publication: not_available/public_slice_taxonomy_not_versioned\n"
    )
    assert validate_public_artifacts(root) == ()


@pytest.mark.parametrize(
    ("line_prefix", "replacement"),
    [
        ("schema_version:", "schema_version: wrong-schema"),
        ("dataset_hash:", "dataset_hash: sha256:" + "9" * 64),
        ("config_hash:", "config_hash: sha256:" + "8" * 64),
        ("status:", "status: completed_with_failures"),
        ("meeting_count:", "meeting_count: 99"),
        ("frozen_failures:", "frozen_failures: 1"),
        ("headline_metrics:", "headline_metrics: not_available"),
        ("normalized_wer:", "normalized_wer: 0.99"),
        ("normalized_cer:", "normalized_cer: 0.99"),
        ("semantic_normalized_wer:", "semantic_normalized_wer: 0.99"),
        ("semantic_normalized_cer:", "semantic_normalized_cer: 0.99"),
        ("slice_publication:", "slice_publication: available"),
    ],
)
def test_public_validator_rejects_markdown_that_disagrees_with_summary(
    tmp_path: Path, line_prefix: str, replacement: str
) -> None:
    """Break caught: independently plausible Markdown can disagree with summary.json."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    report_path = root / "report.md"
    lines = report_path.read_text(encoding="utf-8").splitlines()
    lines = [replacement if line.startswith(line_prefix) else line for line in lines]
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert [issue.code for issue in validate_public_artifacts(root)] == ["invalid_markdown"]


def test_public_validator_rejects_stale_markdown_after_valid_summary_changes(
    tmp_path: Path,
) -> None:
    """Break caught: a report from an older valid bundle is accepted with a new summary."""
    root = tmp_path / "public"
    replacement_root = tmp_path / "replacement"
    write_public_report(_result(), root)
    write_public_report(_result(frozen_failures=1), replacement_root)
    (root / "summary.json").write_bytes((replacement_root / "summary.json").read_bytes())

    assert [issue.code for issue in validate_public_artifacts(root)] == [
        "invalid_csv",
        "invalid_markdown",
    ]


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
            result.slice_reports[0],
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
        "category,label,meeting_count,duration_ms,preliminary,normalized_wer,normalized_cer,semantic_normalized_wer,semantic_normalized_cer",
        "__overall__,__all__,1,1800000,false,0.1,0.05,0.1,0.05",
    ]
    assert summary["slice_publication"] == {
        "status": "not_available",
        "reason": "public_slice_taxonomy_not_versioned",
    }


def test_public_writer_replaces_stale_tree_with_exact_allowlist_without_touching_siblings(
    tmp_path: Path,
) -> None:
    """Break caught: stale regular or nested files survive a successful publication."""
    root = tmp_path / "public"
    root.mkdir()
    (root / "stale.txt").write_text("stale", encoding="utf-8")
    (root / "nested").mkdir()
    (root / "nested" / "unknown.bin").write_bytes(b"stale")
    outside = tmp_path / "outside.sentinel"
    outside.write_text("unchanged", encoding="utf-8")

    write_public_report(_result(), root)

    assert {path.relative_to(root).as_posix() for path in root.rglob("*")} == {
        "report.md",
        "slices.csv",
        "summary.json",
    }
    assert outside.read_text(encoding="utf-8") == "unchanged"
    assert validate_public_artifacts(root) == ()
    assert not list(tmp_path.glob(".public.*"))


def test_public_writer_rejects_link_in_existing_tree_without_touching_outside(
    tmp_path: Path,
) -> None:
    """Break caught: publication traverses or removes a nested link in the old bundle."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    nested = root / "nested"
    nested.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("unchanged", encoding="utf-8")
    try:
        (nested / "linked").symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"host cannot create a symlink: {error}")

    with pytest.raises(ValueError, match="public output root"):
        write_public_report(_result(frozen_failures=1), root)

    assert sentinel.read_text(encoding="utf-8") == "unchanged"


def test_public_writer_rolls_back_valid_bundle_when_directory_publication_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: a failed staged-directory swap leaves a partially updated bundle."""
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    write_public_report(_result(), root)
    before = {path.name: path.read_bytes() for path in root.iterdir()}
    original_replace = reporting_module.os.replace
    injected = False

    def fail_staging_publication(source, target):
        nonlocal injected
        source_path = Path(source)
        target_path = Path(target)
        if target_path == root and ".staging-" in source_path.name and not injected:
            injected = True
            raise OSError("injected publication failure")
        return original_replace(source, target)

    monkeypatch.setattr(reporting_module.os, "replace", fail_staging_publication)

    with pytest.raises(ValueError, match="public bundle publication failed"):
        write_public_report(_result(frozen_failures=1), root)

    assert injected
    assert {path.name: path.read_bytes() for path in root.iterdir()} == before
    assert validate_public_artifacts(root) == ()


def test_public_writer_preserves_backup_when_post_publish_rollback_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: rollback failure triggers finally cleanup of the only valid backup."""
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    write_public_report(_result(), root)
    before = {path.name: path.read_bytes() for path in root.iterdir()}
    original_validate = reporting_module.validate_public_artifacts
    original_replace = reporting_module.os.replace

    def fail_installed_validation(path: Path):
        if Path(path) == root:
            return (object(),)
        return original_validate(path)

    def fail_new_generation_move(source, target):
        if Path(source) == root and ".staging-" in Path(target).name:
            raise OSError("injected rollback move failure")
        return original_replace(source, target)

    monkeypatch.setattr(reporting_module, "validate_public_artifacts", fail_installed_validation)
    monkeypatch.setattr(reporting_module.os, "replace", fail_new_generation_move)

    with pytest.raises(ValueError, match="public bundle publication rollback failed"):
        write_public_report(_result(frozen_failures=1), root)

    backups = list(tmp_path.glob(".public.backup-*"))
    assert len(backups) == 1
    assert {path.name: path.read_bytes() for path in backups[0].iterdir()} == before


def test_public_writer_does_not_delete_substituted_staging_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: pathname-only cleanup deletes a path no longer owned by the transaction."""
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    write_public_report(_result(), root)
    before = {path.name: path.read_bytes() for path in root.iterdir()}
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("unchanged", encoding="utf-8")
    original_write = reporting_module._atomic_public_write
    substituted: Path | None = None

    def substitute_staging(path: Path, filename: str, data: bytes):
        nonlocal substituted
        written = original_write(path, filename, data)
        if substituted is None:
            owned = path.with_name(path.name + "-owned")
            path.rename(owned)
            path.symlink_to(outside, target_is_directory=True)
            substituted = path
            raise ValueError("injected staging substitution")
        return written

    monkeypatch.setattr(reporting_module, "_atomic_public_write", substitute_staging)

    with pytest.raises(ValueError, match="staging substitution"):
        write_public_report(_result(frozen_failures=1), root)

    assert substituted is not None and substituted.is_symlink()
    assert sentinel.read_text(encoding="utf-8") == "unchanged"
    assert {path.name: path.read_bytes() for path in root.iterdir()} == before


def test_public_writer_does_not_restore_or_delete_substituted_backup_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: a replaced backup pathname is restored or deleted without identity proof."""
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    write_public_report(_result(), root)
    before = {path.name: path.read_bytes() for path in root.iterdir()}
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("unchanged", encoding="utf-8")
    displaced = tmp_path / "displaced-valid-backup"
    original_replace = reporting_module.os.replace
    substituted: Path | None = None

    def substitute_backup_after_move(source, target):
        nonlocal substituted
        result = original_replace(source, target)
        if Path(source) == root and ".backup-" in Path(target).name and substituted is None:
            backup = Path(target)
            backup.rename(displaced)
            backup.symlink_to(outside, target_is_directory=True)
            substituted = backup
        return result

    monkeypatch.setattr(reporting_module.os, "replace", substitute_backup_after_move)

    with pytest.raises(ValueError, match="public bundle publication rollback failed"):
        write_public_report(_result(frozen_failures=1), root)

    assert substituted is not None and substituted.is_symlink()
    assert sentinel.read_text(encoding="utf-8") == "unchanged"
    assert {path.name: path.read_bytes() for path in displaced.iterdir()} == before


def test_public_writer_rejects_substituted_installed_generation_without_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: a substituted valid root is accepted and records describe intended bytes."""
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    alternate = tmp_path / "alternate"
    displaced = tmp_path / "displaced-generation"
    write_public_report(_result(), root)
    write_public_report(_result(frozen_failures=1), alternate)
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("unchanged", encoding="utf-8")
    original_replace = reporting_module.os.replace
    substituted = False

    def substitute_after_install(source, target):
        nonlocal substituted
        result = original_replace(source, target)
        if Path(target) == root and ".staging-" in Path(source).name and not substituted:
            substituted = True
            root.rename(displaced)
            alternate.rename(root)
        return result

    monkeypatch.setattr(reporting_module.os, "replace", substitute_after_install)

    with pytest.raises(ValueError, match="public bundle publication rollback failed"):
        write_public_report(_result(), root)

    assert substituted
    assert sentinel.read_text(encoding="utf-8") == "unchanged"


@pytest.mark.parametrize("mismatch", ["meeting_count", "summary"])
def test_benchmark_result_rejects_incoherent_overall_slice(mismatch: str) -> None:
    """Break caught: aggregate CSV can describe a different population or accuracy summary."""
    result = _result()
    aggregate = result.slice_reports[0]
    report = SliceReport(
        aggregate.policy_version,
        aggregate.category,
        aggregate.label,
        2 if mismatch == "meeting_count" else aggregate.meeting_count,
        aggregate.duration_ms,
        aggregate.preliminary,
        _summary(frozen_failures=1) if mismatch == "summary" else aggregate.summary,
    )

    with pytest.raises(ValueError, match="aggregate slice must match accuracy summary"):
        _with_slices(result, report)


@pytest.mark.parametrize(
    "reports",
    [
        (),
        (
            SliceReport(
                "real-meeting-slices-v1", "__overall__", "__all__", 1, 1, False, _summary()
            ),
            SliceReport("real-meeting-slices-v1", "__overall__", "other", 1, 1, False, _summary()),
        ),
        (
            SliceReport(
                "real-meeting-slices-v1", "__overall__", "__all__", 1, 1, False, _summary()
            ),
            SliceReport("real-meeting-slices-v1", "domain", "__all__", 1, 1, False, _summary()),
        ),
        (
            SliceReport(
                "real-meeting-slices-v1", "__overall__", "__all__", 1, 1, False, _summary()
            ),
            SliceReport(
                "real-meeting-slices-v1", "__overall__", "__all__", 1, 1, False, _summary()
            ),
        ),
    ],
    ids=("missing", "duplicate-overall-category", "duplicate-all-label", "duplicate-pair"),
)
def test_benchmark_result_requires_one_unambiguous_overall_slice(
    reports: tuple[SliceReport, ...],
) -> None:
    """Break caught: absent or ambiguous reserved aggregate rows select nothing/first/last."""
    with pytest.raises(ValueError, match="exactly one aggregate slice"):
        _with_slices(_result(), *reports)


def test_benchmark_result_accepts_one_overall_slice_with_specific_slices() -> None:
    """Break caught: enforcing reserved cardinality accidentally rejects ordinary slices."""
    result = _result()
    specific = SliceReport("real-meeting-slices-v1", "domain", "synthetic", 1, 1, False, _summary())

    projected = _with_slices(result, result.slice_reports[0], specific)

    assert projected.slice_reports == (result.slice_reports[0], specific)


def test_public_csv_validator_requires_exactly_one_overall_data_row(tmp_path: Path) -> None:
    """Break caught: a structurally valid duplicate overall CSV row is accepted."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    path = root / "slices.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join((*lines, lines[1])) + "\n", encoding="utf-8")

    assert [issue.code for issue in validate_public_artifacts(root)] == ["invalid_csv"]


@pytest.mark.parametrize(
    "cells",
    [
        ("2", "0.1", "0.05", "0.1", "0.05"),
        ("1", "0.9", "0.05", "0.1", "0.05"),
        ("1", "", "0.05", "0.1", "0.05"),
        ("1", "", "", "", ""),
    ],
    ids=("meeting-count", "metric", "mixed-availability", "unavailable-when-available"),
)
def test_public_validator_cross_checks_csv_against_authoritative_summary(
    tmp_path: Path, cells: tuple[str, str, str, str, str]
) -> None:
    """Break caught: independently valid CSV disagrees with the authoritative summary."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    path = root / "slices.csv"
    meeting_count, *metrics = cells
    path.write_text(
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
        + "\n"
        + ",".join(("__overall__", "__all__", meeting_count, "1800000", "false", *metrics))
        + "\n",
        encoding="utf-8",
    )

    assert [issue.code for issue in validate_public_artifacts(root)] == ["invalid_csv"]


def test_public_validator_rejects_metrics_when_summary_headline_is_unavailable(
    tmp_path: Path,
) -> None:
    """Break caught: failed-run CSV fabricates metrics despite unavailable headlines."""
    root = tmp_path / "public"
    write_public_report(_result(frozen_failures=1), root)
    path = root / "slices.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    cells = lines[1].split(",")
    cells[5:] = ["0", "0", "0", "0"]
    path.write_text(lines[0] + "\n" + ",".join(cells) + "\n", encoding="utf-8")

    assert [issue.code for issue in validate_public_artifacts(root)] == ["invalid_csv"]


def test_public_validator_safely_rejects_huge_csv_meeting_count(tmp_path: Path) -> None:
    """Break caught: converting an attacker-sized CSV integer escapes public validation."""
    root = tmp_path / "public"
    write_public_report(_result(), root)
    path = root / "slices.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    cells = lines[1].split(",")
    cells[2] = "9" * 5000
    path.write_text(lines[0] + "\n" + ",".join(cells) + "\n", encoding="utf-8")

    assert [issue.code for issue in validate_public_artifacts(root)] == ["invalid_csv"]


def test_public_validator_rejects_regular_to_symlink_swap_without_reading_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break caught: validation reads outside after a regular file becomes a symlink."""
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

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
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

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
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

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
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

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

    import vietmeet.evaluation.real_meeting.reporting as reporting_module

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

    import vietmeet.evaluation.real_meeting.reporting as reporting_module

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
    import vietmeet.evaluation.real_meeting.reporting as reporting_module

    root = tmp_path / "public"
    original_replace = reporting_module.os.replace
    swapped = False

    def swap_root(source, target):
        nonlocal swapped
        result = original_replace(source, target)
        if Path(target) == root and ".staging-" in Path(source).name and not swapped:
            swapped = True
            root.rename(tmp_path / "public_old")
            root.mkdir()
        return result

    monkeypatch.setattr(reporting_module.os, "replace", swap_root)

    with pytest.raises(ValueError, match="public bundle publication rollback failed"):
        write_public_report(_result(), root)

    assert swapped
    assert root.is_dir()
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
            "duration_ms": 1_800_000,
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


@pytest.mark.parametrize("duration", [None, 0, -1, True, 1.5])
def test_cli_serialized_input_requires_a_positive_integer_duration(duration: object) -> None:
    """Break caught: CLI fabricates or accepts an invalid duration for its aggregate slice."""
    from scripts.generate_real_meeting_report import _result_from_serialized

    result = _result()
    accuracy: dict[str, object] = {
        "meeting_count": result.accuracy_summary.meeting_count,
        "duration_ms": duration,
        "frozen_failures": result.accuracy_summary.frozen_failures,
        "headline_metrics": result.accuracy_summary.headline_metrics.as_dict(),
    }
    if duration is None:
        del accuracy["duration_ms"]
    payload = {
        "run": result.run_record.model_dump(mode="json"),
        "accuracy": accuracy,
        "private_meeting_material": {},
    }

    with pytest.raises(ValueError, match="invalid serialized report input"):
        _result_from_serialized(payload)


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
