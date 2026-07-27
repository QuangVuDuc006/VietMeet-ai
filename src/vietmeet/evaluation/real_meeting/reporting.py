"""Private and redacted aggregate reports for the real-meeting benchmark.

This module deliberately accepts a small reporting boundary rather than an
orchestrator result: aggregate values are projected publicly, while meeting
material remains private-only.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import shutil
import stat
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any

from vietmeet.evaluation.real_meeting.performance_metrics import (
    PercentileSummary,
    PerformanceSummary,
    ResourceSamplingSummary,
)
from vietmeet.evaluation.real_meeting.privacy import ValidatedPrivateLocation
from vietmeet.evaluation.real_meeting.run_state import ArtifactRecord, RunState, _atomic_write
from vietmeet.evaluation.real_meeting.schema import RunRecord
from vietmeet.evaluation.real_meeting.scoring import AccuracyRates, AccuracySummary
from vietmeet.evaluation.real_meeting.slices import SliceReport

_PUBLIC_FILES = frozenset({"summary.json", "slices.csv", "report.md"})
_PUBLIC_SCHEMA_VERSION = "real-meeting-public-report-v1"
_METRIC_NAMES = (
    "normalized_wer",
    "normalized_cer",
    "semantic_normalized_wer",
    "semantic_normalized_cer",
)
_SLICE_COLUMNS = (
    "category",
    "label",
    "meeting_count",
    "duration_ms",
    "preliminary",
    *_METRIC_NAMES,
)
_VRAM_UNAVAILABLE_CODES = frozenset(
    {
        "optional_dependency_unavailable",
        "collector_initialization_failed",
        "collector_sampling_failed",
        "collector_shutdown_failed",
    }
)
_SAFE_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_SHA256_IDENTITY = re.compile(r"sha256:[0-9a-f]{64}\Z")
_PRIVATE_FIELD_MARKERS = frozenset(
    {
        "meeting_id",
        "subject_key",
        "speaker_id",
        "transcript",
        "verbatim_text",
        "raw_error",
        "filename",
        "path",
        "audio_path",
        "audio_sha256",
        "canonical_audio_sha256",
        "hash",
        "resource_trace",
    }
)


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    """Immutable reporting input with a deliberate private/public boundary.

    ``private_meeting_material`` may contain only JSON-safe values and is never
    used by :func:`write_public_report`. Existing aggregate contracts remain
    their original types so later orchestration can compose this value directly.
    """

    run_record: RunRecord
    accuracy_summary: AccuracySummary
    slice_reports: tuple[SliceReport, ...]
    performance_summary: PerformanceSummary | None
    resource_summary: ResourceSamplingSummary | None
    private_meeting_material: Mapping[str, object]

    def __post_init__(self) -> None:
        if not isinstance(self.run_record, RunRecord):
            raise TypeError("run_record must use RunRecord")
        if not isinstance(self.accuracy_summary, AccuracySummary):
            raise TypeError("accuracy_summary must use AccuracySummary")
        if type(self.slice_reports) is not tuple or any(
            not isinstance(item, SliceReport) for item in self.slice_reports
        ):
            raise TypeError("slice_reports must be a tuple of SliceReport values")
        if self.performance_summary is not None and not isinstance(
            self.performance_summary, PerformanceSummary
        ):
            raise TypeError("performance_summary must use PerformanceSummary or None")
        if self.resource_summary is not None and not isinstance(
            self.resource_summary, ResourceSamplingSummary
        ):
            raise TypeError("resource_summary must use ResourceSamplingSummary or None")
        if not isinstance(self.private_meeting_material, Mapping):
            raise TypeError("private_meeting_material must be a mapping")
        _json_safe(self.private_meeting_material)
        _require_coherent_aggregate_slice(self.slice_reports, self.accuracy_summary)
        frozen = self.accuracy_summary.frozen_failures
        if self.run_record.status == RunState.COMPLETED_WITH_FAILURES.value:
            if frozen < 1 or self.accuracy_summary.headline_metrics is not None:
                raise ValueError(
                    "frozen failures require null headlines and failed completion status"
                )
        elif self.run_record.status == RunState.COMPLETED.value:
            if frozen != 0 or self.accuracy_summary.headline_metrics is None:
                raise ValueError("frozen failures require completed_with_failures status")
        elif frozen:
            raise ValueError("frozen failures require completed_with_failures status")
        _validate_resource_summary(self.resource_summary)


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """A stable, payload-free public artifact validation result."""

    code: str
    artifact: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", self.code):
            raise ValueError("validation issue code is unsafe")
        if self.artifact is not None and self.artifact not in _PUBLIC_FILES:
            raise ValueError("validation issue artifact is unsafe")


@dataclass(frozen=True, slots=True)
class _PublicRootAnchor:
    """No-follow identities for the lexical public root and its extant ancestors."""

    root: Path
    identities: tuple[tuple[Path, tuple[object, object]], ...]


@dataclass(frozen=True, slots=True)
class _OwnedPublicDirectory:
    """A transaction directory owned only while its no-follow identity is unchanged."""

    path: Path
    identity: tuple[object, object]
    parent_anchor: _PublicRootAnchor


def write_private_report(
    result: BenchmarkResult, location: ValidatedPrivateLocation, output_path: PurePosixPath
) -> tuple[ArtifactRecord, ...]:
    """Atomically persist a complete private report through its capability."""

    _require_result(result)
    if not isinstance(location, ValidatedPrivateLocation):
        raise TypeError("validated private location required")
    if not isinstance(output_path, PurePosixPath) or not output_path.parts:
        raise TypeError("output_path must be a non-empty PurePosixPath")
    parent_parts = output_path.parts[:-1]
    if parent_parts:
        location.create_output_directory(PurePosixPath(*parent_parts))
    payload = _private_projection(result)
    data = _json_bytes(payload)
    # run_state's primitive resolves the target again directly before os.replace.
    _atomic_write(location, output_path, data)
    written = location.read_bytes(output_path)
    return (_artifact(output_path, written, "private"),)


def write_public_report(result: BenchmarkResult, output_root: Path) -> tuple[ArtifactRecord, ...]:
    """Transactionally publish one confined aggregate-only public bundle."""

    _require_result(result)
    summary = _public_summary(result)
    files = {
        "summary.json": _json_bytes(summary),
        "slices.csv": _csv_bytes(_public_slice_rows(result.slice_reports, result.accuracy_summary)),
        "report.md": _markdown_bytes(summary),
    }
    parsed_summary, summary_issues = _parse_public_summary(files["summary.json"])
    parsed_slice, slice_issues = _parse_public_slice(files["slices.csv"])
    if (
        summary_issues
        or parsed_summary is None
        or slice_issues
        or parsed_slice is None
        or not _valid_slice_summary_relation(parsed_slice, parsed_summary)
        or files["report.md"] != _markdown_bytes(parsed_summary)
    ):
        raise ValueError("public report projection is invalid")
    root, parent_anchor, previous_root_anchor = _prepare_public_destination(output_root)
    staging: _OwnedPublicDirectory | None = None
    try:
        staging = _create_public_sibling(root, "staging", parent_anchor)
        for filename, data in files.items():
            _atomic_public_write(staging.path, filename, data)
        if validate_public_artifacts(staging.path):
            raise ValueError("staged public report is invalid")
        installed_files = _publish_staged_public_bundle(
            staging, root, parent_anchor, previous_root_anchor
        )
    except (OSError, RuntimeError, ValueError):
        if staging is not None:
            _remove_owned_public_tree(staging)
        raise
    return tuple(
        _artifact(PurePosixPath(filename), installed_files[filename], "public")
        for filename in ("summary.json", "slices.csv", "report.md")
    )


def validate_public_artifacts(output_root: Path) -> tuple[ValidationIssue, ...]:
    """Validate the exact public allowlist without returning file contents or paths."""

    try:
        anchor = _existing_public_root(output_root)
    except (TypeError, ValueError, OSError):
        return (ValidationIssue("public_root_unavailable"),)
    if not _verify_public_root_anchor(anchor):
        return (ValidationIssue("unsafe_public_root"),)
    root = anchor.root
    issues: list[ValidationIssue] = []
    seen: set[str] = set()
    contents: dict[str, bytes] = {}
    try:
        paths = _walk_public_files(root)
    except (OSError, RuntimeError, ValueError):
        return (ValidationIssue("artifact_scan_failed"),)
    if not _verify_public_root_anchor(anchor):
        return (ValidationIssue("unsafe_public_root"),)
    for path in paths:
        if not _verify_public_root_anchor(anchor):
            return (ValidationIssue("unsafe_public_root"),)
        try:
            relative = path.relative_to(root)
            name = relative.as_posix()
            is_link = _is_link_or_reparse(path)
        except (OSError, RuntimeError, ValueError):
            issues.append(ValidationIssue("unsafe_artifact"))
            continue
        if is_link:
            issues.append(
                ValidationIssue("unsafe_artifact", name if name in _PUBLIC_FILES else None)
            )
            continue
        if name not in _PUBLIC_FILES:
            issues.append(ValidationIssue("unknown_artifact"))
            continue
        seen.add(name)
        try:
            content = _read_verified_public(path, anchor)
        except (OSError, RuntimeError, ValueError):
            issues.append(ValidationIssue("artifact_unreadable", name))
            continue
        if not _verify_public_root_anchor(anchor):
            return (ValidationIssue("unsafe_public_root"),)
        contents[name] = content
    if not _verify_public_root_anchor(anchor):
        return (ValidationIssue("unsafe_public_root"),)
    for name in sorted(_PUBLIC_FILES - seen):
        issues.append(ValidationIssue("missing_artifact", name))
    summary: dict[str, object] | None = None
    if "summary.json" in contents:
        summary, summary_issues = _parse_public_summary(contents["summary.json"])
        issues.extend(summary_issues)
    parsed_slice: dict[str, str] | None = None
    if "slices.csv" in contents:
        parsed_slice, slice_issues = _parse_public_slice(contents["slices.csv"])
        issues.extend(slice_issues)
        if (
            not slice_issues
            and parsed_slice is not None
            and summary is not None
            and not _valid_slice_summary_relation(parsed_slice, summary)
        ):
            issues.append(ValidationIssue("invalid_csv", "slices.csv"))
    if "report.md" in contents:
        if summary is None:
            issues.extend(_validate_markdown(contents["report.md"]))
        elif contents["report.md"] != _markdown_bytes(summary):
            issues.append(ValidationIssue("invalid_markdown", "report.md"))
    return tuple(issues)


def _require_result(result: BenchmarkResult) -> None:
    if not isinstance(result, BenchmarkResult):
        raise TypeError("result must use BenchmarkResult")


def _json_safe(value: object) -> Any:
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("private report values must be finite JSON values")
        return value
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for key, nested in value.items():
            if not isinstance(key, str):
                raise TypeError("private report mapping keys must be strings")
            normalized[key] = _json_safe(nested)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    raise TypeError("private report material must be JSON-safe")


def _private_projection(result: BenchmarkResult) -> dict[str, object]:
    return {
        "schema_version": "real-meeting-private-report-v1",
        "run": result.run_record.model_dump(mode="json"),
        "accuracy": _private_accuracy(result.accuracy_summary),
        "slices": [_private_slice(item) for item in result.slice_reports],
        "performance": _private_performance(result.performance_summary),
        "resource": _private_resource(result.resource_summary),
        "private_meeting_material": _json_safe(result.private_meeting_material),
    }


def _private_accuracy(summary: AccuracySummary) -> dict[str, object]:
    return {
        "meeting_count": summary.meeting_count,
        "frozen_failures": summary.frozen_failures,
        "headline_metrics": _rates_or_none(summary.headline_metrics),
        "meeting_macro": _rates_or_none(summary.meeting_macro),
        "meeting_median": _rates_or_none(summary.meeting_median),
        "meeting_worst": _rates_or_none(summary.meeting_worst),
        "normalized_words": summary.normalized_words.as_dict(),
        "normalized_characters": summary.normalized_characters.as_dict(),
        "semantic_normalized_words": summary.semantic_normalized_words.as_dict(),
        "semantic_normalized_characters": summary.semantic_normalized_characters.as_dict(),
        "error_analysis": {
            "top_substitutions": [
                {"reference": item.reference, "hypothesis": item.hypothesis, "count": item.count}
                for item in summary.error_analysis.top_substitutions
            ],
            "top_deletions": [
                {"token": item.token, "count": item.count}
                for item in summary.error_analysis.top_deletions
            ],
            "repeated_hallucinated_sequences": [
                {"tokens": list(item.tokens), "count": item.count}
                for item in summary.error_analysis.repeated_hallucinated_sequences
            ],
            "empty_transcript_count": summary.error_analysis.empty_transcript_count,
        },
    }


def _private_slice(report: SliceReport) -> dict[str, object]:
    return {
        "policy_version": report.policy_version,
        "category": report.category,
        "label": report.label,
        "meeting_count": report.meeting_count,
        "duration_ms": report.duration_ms,
        "preliminary": report.preliminary,
        "summary": None if report.summary is None else _private_accuracy(report.summary),
    }


def _private_performance(summary: PerformanceSummary | None) -> dict[str, object] | None:
    if summary is None:
        return None
    return {
        "meeting_count": summary.meeting_count,
        "included_meeting_count": summary.included_meeting_count,
        "excluded_meeting_count": summary.excluded_meeting_count,
        "excluded_meeting_ids": list(summary.excluded_meeting_ids),
        "corpus_rtf": summary.corpus_rtf,
        "per_meeting_rtf": _percentiles(summary.per_meeting_rtf),
        "model_call_seconds": _percentiles(summary.model_call_seconds),
        "stt_wall_seconds": _percentiles(summary.stt_wall_seconds),
        "job_e2e_seconds": _percentiles(summary.job_e2e_seconds),
    }


def _private_resource(summary: ResourceSamplingSummary | None) -> dict[str, object] | None:
    if summary is None:
        return None
    unavailable = summary.vram_unavailable
    return {
        "sample_count": summary.sample_count,
        "peak_rss_bytes": summary.peak_rss_bytes,
        "peak_vram_bytes": summary.peak_vram_bytes,
        "vram_unavailable": (
            None
            if unavailable is None
            else {"code": unavailable.code, "optional_extra": unavailable.optional_extra}
        ),
    }


def _validate_resource_summary(summary: ResourceSamplingSummary | None) -> None:
    if summary is None or summary.vram_unavailable is None:
        return
    unavailable = summary.vram_unavailable
    if unavailable.code not in _VRAM_UNAVAILABLE_CODES or unavailable.optional_extra not in {
        None,
        "benchmark-gpu",
    }:
        raise ValueError("resource summary has an unsupported unavailable reason")


def _public_summary(result: BenchmarkResult) -> dict[str, object]:
    summary = result.accuracy_summary
    frozen_failure = result.run_record.status == RunState.COMPLETED_WITH_FAILURES.value or bool(
        summary.frozen_failures
    )
    return {
        "schema_version": _PUBLIC_SCHEMA_VERSION,
        "run": {
            "status": result.run_record.status,
            "dataset_hash": result.run_record.dataset_hash,
            "config_hash": result.run_record.config_hash,
        },
        "headline_metrics": None if frozen_failure else _rates_or_none(summary.headline_metrics),
        "accuracy": {
            "meeting_count": summary.meeting_count,
            "frozen_failures": summary.frozen_failures,
        },
        "performance": _public_performance(result.performance_summary),
        "resource": _public_resource(result.resource_summary),
        "slice_publication": {
            "status": "not_available",
            "reason": "public_slice_taxonomy_not_versioned",
        },
    }


def _rates_or_none(rates: AccuracyRates | None) -> dict[str, float] | None:
    return None if rates is None else rates.as_dict()


def _public_performance(summary: PerformanceSummary | None) -> dict[str, object]:
    if summary is None:
        return {"status": "not_available", "reason": "performance_summary_not_collected"}
    return {
        "meeting_count": summary.meeting_count,
        "included_meeting_count": summary.included_meeting_count,
        "excluded_meeting_count": summary.excluded_meeting_count,
        "corpus_rtf": summary.corpus_rtf,
        "per_meeting_rtf": _percentiles(summary.per_meeting_rtf),
        "model_call_seconds": _percentiles(summary.model_call_seconds),
        "stt_wall_seconds": _percentiles(summary.stt_wall_seconds),
        "job_e2e_seconds": _percentiles(summary.job_e2e_seconds),
    }


def _percentiles(value: PercentileSummary) -> dict[str, float | None]:
    return {"p50": value.p50, "p90": value.p90, "maximum": value.maximum}


def _public_resource(summary: ResourceSamplingSummary | None) -> dict[str, object]:
    if summary is None:
        return {"status": "not_available", "reason": "resource_summary_not_collected"}
    unavailable = summary.vram_unavailable
    return {
        "sample_count": summary.sample_count,
        "peak_rss_bytes": summary.peak_rss_bytes,
        "peak_vram_bytes": summary.peak_vram_bytes,
        "vram": (
            {"status": "available"}
            if unavailable is None
            else {"status": "not_available", "reason": unavailable.code}
        ),
    }


def _public_slice_rows(
    reports: tuple[SliceReport, ...], accuracy_summary: AccuracySummary
) -> list[dict[str, object]]:
    report = _require_coherent_aggregate_slice(reports, accuracy_summary)
    if report.summary is None:
        raise ValueError("aggregate slice must include its summary")
    metrics = _rates_or_none(report.summary.headline_metrics)
    return [
        {
            "category": report.category,
            "label": report.label,
            "meeting_count": report.meeting_count,
            "duration_ms": report.duration_ms,
            "preliminary": str(report.preliminary).lower(),
            **{name: "" if metrics is None else metrics[name] for name in _METRIC_NAMES},
        }
    ]


def _require_single_aggregate_slice(reports: tuple[SliceReport, ...]) -> SliceReport:
    overall = [report for report in reports if report.category == "__overall__"]
    all_label = [report for report in reports if report.label == "__all__"]
    exact = [
        report
        for report in reports
        if report.category == "__overall__" and report.label == "__all__"
    ]
    if len(overall) != 1 or len(all_label) != 1 or len(exact) != 1:
        raise ValueError("slice_reports must contain exactly one aggregate slice")
    return exact[0]


def _require_coherent_aggregate_slice(
    reports: tuple[SliceReport, ...], accuracy_summary: AccuracySummary
) -> SliceReport:
    report = _require_single_aggregate_slice(reports)
    if report.meeting_count != accuracy_summary.meeting_count or report.summary != accuracy_summary:
        raise ValueError("aggregate slice must match accuracy summary")
    return report


def _json_bytes(payload: object) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n").encode(
        "utf-8"
    )


def _csv_bytes(rows: list[dict[str, object]]) -> bytes:
    from io import StringIO

    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=_SLICE_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def _markdown_bytes(summary: dict[str, object]) -> bytes:
    run = summary["run"]
    accuracy = summary["accuracy"]
    headline = summary["headline_metrics"]
    publication = summary["slice_publication"]
    assert isinstance(run, dict)
    assert isinstance(accuracy, dict)
    assert headline is None or isinstance(headline, dict)
    assert isinstance(publication, dict)
    availability = "not_available" if headline is None else "available"
    metric_lines = [
        f"{name}: {_markdown_metric(None if headline is None else headline[name])}"
        for name in _METRIC_NAMES
    ]
    lines = [
        "# VietMeet benchmark report",
        f"schema_version: {summary['schema_version']}",
        f"dataset_hash: {run['dataset_hash']}",
        f"config_hash: {run['config_hash']}",
        f"status: {run['status']}",
        f"meeting_count: {accuracy['meeting_count']}",
        f"frozen_failures: {accuracy['frozen_failures']}",
        f"headline_metrics: {availability}",
        *metric_lines,
        f"slice_publication: {publication['status']}/{publication['reason']}",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _markdown_metric(value: object) -> str:
    if value is None:
        return "not_available"
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _artifact(relative_path: PurePosixPath, data: bytes, scope: str) -> ArtifactRecord:
    return ArtifactRecord(
        relative_path=relative_path,
        sha256=f"sha256:{sha256(data).hexdigest()}",
        size_bytes=len(data),
        scope=scope,  # type: ignore[arg-type]
    )


def _is_link_or_reparse(path: Path) -> bool:
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode):
        return True
    return bool(
        getattr(metadata, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def _prepare_public_destination(
    output_root: Path,
) -> tuple[Path, _PublicRootAnchor, _PublicRootAnchor | None]:
    if not isinstance(output_root, Path):
        raise TypeError("output_root must be a Path")
    _assert_no_public_links(output_root)
    absolute = output_root.absolute()
    absolute.parent.mkdir(parents=True, exist_ok=True)
    _assert_no_public_links(absolute.parent)
    parent = absolute.parent.resolve(strict=True)
    root = parent / absolute.name
    parent_anchor = _capture_public_root_anchor(parent)
    root_anchor: _PublicRootAnchor | None = None
    if os.path.lexists(root):
        if _is_link_or_reparse(root) or not root.is_dir():
            raise ValueError("public output root must be a regular directory")
        root_anchor = _assert_safe_public_tree(root)
    if not _verify_public_root_anchor(parent_anchor):
        raise ValueError("public output root changed")
    return root, parent_anchor, root_anchor


def _assert_safe_public_tree(
    root: Path, expected_anchor: _PublicRootAnchor | None = None
) -> _PublicRootAnchor:
    anchor = expected_anchor or _existing_public_root(root)
    if not _verify_public_root_anchor(anchor):
        raise ValueError("public output root changed")
    try:
        paths = _walk_public_files(root)
    except (OSError, RuntimeError, ValueError):
        raise ValueError("public output root is unavailable") from None
    if not _verify_public_root_anchor(anchor):
        raise ValueError("public output root changed")
    for path in paths:
        try:
            if _is_link_or_reparse(path):
                raise ValueError("public output root tree must not contain a link or reparse point")
        except OSError:
            raise ValueError("public output root is unavailable") from None
    if not _verify_public_root_anchor(anchor):
        raise ValueError("public output root changed")
    return anchor


def _create_public_sibling(
    root: Path, purpose: str, parent_anchor: _PublicRootAnchor
) -> _OwnedPublicDirectory:
    for _ in range(8):
        if not _verify_public_root_anchor(parent_anchor):
            raise ValueError("public output root changed")
        candidate = root.parent / f".{root.name}.{purpose}-{uuid.uuid4().hex}"
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        owned: _OwnedPublicDirectory | None = None
        try:
            identity = _public_path_identity(candidate)
            owned = _OwnedPublicDirectory(candidate, identity, parent_anchor)
            if not _verify_owned_public_directory(owned):
                raise ValueError("public output staging is unsafe")
            return owned
        except (OSError, RuntimeError, ValueError):
            if owned is not None:
                _remove_owned_public_tree(owned)
            raise ValueError("public output staging is unsafe") from None
    raise ValueError("public output staging is unavailable")


def _unused_public_sibling(root: Path, purpose: str) -> Path:
    for _ in range(8):
        candidate = root.parent / f".{root.name}.{purpose}-{uuid.uuid4().hex}"
        if not os.path.lexists(candidate):
            return candidate
    raise ValueError("public output staging is unavailable")


def _publish_staged_public_bundle(
    staging: _OwnedPublicDirectory,
    root: Path,
    parent_anchor: _PublicRootAnchor,
    previous_root_anchor: _PublicRootAnchor | None,
) -> dict[str, bytes]:
    backup: _OwnedPublicDirectory | None = None
    installed: _OwnedPublicDirectory | None = None
    committed = False
    try:
        if not _verify_owned_public_directory(staging):
            raise ValueError("public output staging changed")
        _assert_safe_public_tree(staging.path)
        if previous_root_anchor is None:
            if os.path.lexists(root):
                raise ValueError("public output root changed")
        else:
            _assert_safe_public_tree(root, previous_root_anchor)
            old_identity = _public_path_identity(root)
            backup_path = _unused_public_sibling(root, "backup")
            if not _verify_public_root_anchor(parent_anchor):
                raise ValueError("public output root changed")
            os.replace(root, backup_path)
            backup = _OwnedPublicDirectory(backup_path, old_identity, parent_anchor)
            if not _verify_owned_public_directory(backup):
                raise ValueError("public bundle backup changed")
        if not _verify_owned_public_directory(staging) or os.path.lexists(root):
            raise ValueError("public output staging changed")
        os.replace(staging.path, root)
        installed = _OwnedPublicDirectory(root, staging.identity, parent_anchor)
        if not _verify_owned_public_directory(installed):
            raise ValueError("installed public generation changed")
        installed_anchor = _capture_public_root_anchor(root)
        if not _verify_owned_public_directory(installed):
            raise ValueError("installed public generation changed")
        installed_files = _read_installed_public_bundle(installed, installed_anchor)
        committed = True
        if backup is not None and not _remove_owned_public_tree(backup):
            raise ValueError("public bundle cleanup failed")
        backup = None
        return installed_files
    except (OSError, RuntimeError, ValueError):
        if committed:
            raise ValueError("public bundle cleanup failed") from None
        if not _rollback_public_bundle(staging, installed, backup, root, parent_anchor):
            raise ValueError("public bundle publication rollback failed") from None
        raise ValueError("public bundle publication failed") from None


def _rollback_public_bundle(
    staging: _OwnedPublicDirectory,
    installed: _OwnedPublicDirectory | None,
    backup: _OwnedPublicDirectory | None,
    root: Path,
    parent_anchor: _PublicRootAnchor,
) -> bool:
    try:
        recovery_staging = staging
        if installed is not None:
            if (
                not _verify_owned_public_directory(installed)
                or os.path.lexists(staging.path)
                or not _verify_public_root_anchor(parent_anchor)
            ):
                return False
            os.replace(root, staging.path)
            recovery_staging = _OwnedPublicDirectory(
                staging.path, installed.identity, parent_anchor
            )
            if not _verify_owned_public_directory(recovery_staging):
                return False
        if backup is not None:
            if (
                os.path.lexists(root)
                or not _verify_owned_public_directory(backup)
                or not _verify_public_root_anchor(parent_anchor)
            ):
                return False
            os.replace(backup.path, root)
            restored = _OwnedPublicDirectory(root, backup.identity, parent_anchor)
            if not _verify_owned_public_directory(restored):
                return False
        if os.path.lexists(recovery_staging.path):
            return _remove_owned_public_tree(recovery_staging)
        return True
    except (OSError, RuntimeError, ValueError):
        return False


def _verify_owned_public_directory(owned: _OwnedPublicDirectory) -> bool:
    try:
        return (
            owned.path.parent == owned.parent_anchor.root
            and _verify_public_root_anchor(owned.parent_anchor)
            and os.path.lexists(owned.path)
            and not _is_link_or_reparse(owned.path)
            and owned.path.is_dir()
            and _public_path_identity(owned.path) == owned.identity
        )
    except (OSError, RuntimeError, ValueError):
        return False


def _remove_owned_public_tree(owned: _OwnedPublicDirectory) -> bool:
    if not _verify_owned_public_directory(owned):
        return False
    try:
        shutil.rmtree(owned.path)
        return not os.path.lexists(owned.path)
    except OSError:
        return False


def _read_installed_public_bundle(
    installed: _OwnedPublicDirectory, installed_anchor: _PublicRootAnchor
) -> dict[str, bytes]:
    if not _verify_owned_public_directory(installed) or validate_public_artifacts(installed.path):
        raise ValueError("published public report is invalid")
    try:
        paths = _walk_public_files(installed.path)
        relative_names = {path.relative_to(installed.path).as_posix() for path in paths}
    except (OSError, RuntimeError, ValueError):
        raise ValueError("published public report is invalid") from None
    if relative_names != _PUBLIC_FILES or not _verify_owned_public_directory(installed):
        raise ValueError("published public report is invalid")
    contents = {
        name: _read_verified_public(installed.path / name, installed_anchor)
        for name in _PUBLIC_FILES
    }
    summary, summary_issues = _parse_public_summary(contents["summary.json"])
    row, slice_issues = _parse_public_slice(contents["slices.csv"])
    if (
        summary_issues
        or summary is None
        or slice_issues
        or row is None
        or not _valid_slice_summary_relation(row, summary)
        or contents["report.md"] != _markdown_bytes(summary)
        or not _verify_owned_public_directory(installed)
    ):
        raise ValueError("published public report is invalid")
    return contents


def _existing_public_root(output_root: Path) -> _PublicRootAnchor:
    if not isinstance(output_root, Path):
        raise ValueError("public root unavailable")
    absolute = output_root.absolute()
    anchor = _capture_public_root_anchor(absolute)
    if not absolute.is_dir():
        raise ValueError("public root unavailable")
    return anchor


def _capture_public_root_anchor(root: Path) -> _PublicRootAnchor:
    identities: list[tuple[Path, tuple[object, object]]] = []
    for component in [*reversed(root.parents), root]:
        try:
            identity = _public_path_identity(component)
            if _is_link_or_reparse(component):
                raise ValueError("public root contains a link")
        except OSError:
            raise ValueError("public root unavailable") from None
        identities.append((component, identity))
    return _PublicRootAnchor(root=root, identities=tuple(identities))


def _verify_public_root_anchor(anchor: _PublicRootAnchor) -> bool:
    try:
        for component, expected_identity in anchor.identities:
            if _public_path_identity(component) != expected_identity or _is_link_or_reparse(
                component
            ):
                return False
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def _assert_no_public_links(path: Path) -> None:
    absolute = path.absolute()
    for component in [*reversed(absolute.parents), absolute]:
        try:
            if os.path.lexists(component) and _is_link_or_reparse(component):
                raise ValueError("public output root must not contain a link or reparse point")
        except OSError:
            raise ValueError("public output root is unavailable") from None


def _atomic_public_write(root: Path, filename: str, data: bytes) -> bytes:
    target = root / filename
    temporary = root / f".{filename}.{uuid.uuid4().hex}.tmp"
    root_identity = _public_path_identity(root)
    root_anchor = _capture_public_root_anchor(root)
    temporary_identity: tuple[object, object] | None = None
    replaced = False
    try:
        with open(temporary, "xb") as handle:
            temporary_identity = _public_file_identity(os.fstat(handle.fileno()))
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _assert_no_public_links(root)
        if (
            _public_path_identity(root) != root_identity
            or (target.exists() and _is_link_or_reparse(target))
            or target.resolve(strict=False).parent != root
            or _public_path_identity(temporary) != temporary_identity
        ):
            raise ValueError("public output root changed")
        os.replace(temporary, target)
        replaced = True
        if _public_path_identity(root) != root_identity:
            raise ValueError("public output root changed")
        written = _read_verified_public(target, root_anchor, temporary_identity)
        if written != data:
            raise ValueError("public atomic write verification failed")
        return written
    except OSError:
        if _safe_public_path_identity(root) != root_identity:
            raise ValueError("public output root changed") from None
        raise ValueError("public atomic write failed") from None
    finally:
        try:
            if not replaced and temporary.exists() and not _is_link_or_reparse(temporary):
                temporary.unlink()
        except OSError:
            pass


def _public_file_identity(metadata: object) -> tuple[object, object]:
    return (getattr(metadata, "st_dev", None), getattr(metadata, "st_ino", None))


def _public_path_identity(path: Path) -> tuple[object, object]:
    return _public_file_identity(os.stat(path, follow_symlinks=False))


def _safe_public_path_identity(path: Path) -> tuple[object, object] | None:
    try:
        return _public_path_identity(path)
    except OSError:
        return None


def _read_verified_public(
    target: Path,
    root_anchor: _PublicRootAnchor,
    required_identity: tuple[object, object] | None = None,
) -> bytes:
    try:
        if not _verify_public_root_anchor(root_anchor) or _is_link_or_reparse(target):
            raise ValueError("public atomic write verification failed")
        expected_identity = _public_path_identity(target)
        if required_identity is not None and expected_identity != required_identity:
            raise ValueError("public atomic write verification failed")
        if not _verify_public_root_anchor(root_anchor):
            raise ValueError("public atomic write verification failed")
        if not _verify_public_root_anchor(root_anchor):
            raise ValueError("public atomic write verification failed")
        with _open_public_read_no_follow(target) as handle:
            if not _verify_public_root_anchor(root_anchor):
                raise ValueError("public atomic write verification failed")
            opened_identity = _public_file_identity(os.fstat(handle.fileno()))
            if opened_identity != expected_identity:
                raise ValueError("public atomic write verification failed")
            if not _verify_public_root_anchor(root_anchor):
                raise ValueError("public atomic write verification failed")
            if _is_link_or_reparse(target) or _public_path_identity(target) != opened_identity:
                raise ValueError("public atomic write verification failed")
            if not _verify_public_root_anchor(root_anchor):
                raise ValueError("public atomic write verification failed")
            if not _verify_public_root_anchor(root_anchor):
                raise ValueError("public atomic write verification failed")
            content = handle.read()
            if not _verify_public_root_anchor(root_anchor):
                raise ValueError("public atomic write verification failed")
            return content
    except ValueError:
        raise
    except OSError:
        raise ValueError("public atomic write verification failed") from None


def _open_public_read_no_follow(target: Path):
    flags = (
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOINHERIT", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    descriptor = os.open(target, flags)
    try:
        return open(descriptor, "rb", closefd=True)
    except BaseException:
        os.close(descriptor)
        raise


def _walk_public_files(root: Path) -> list[Path]:
    files: list[Path] = []
    stack = [root]
    while stack:
        current = stack.pop()
        for child in current.iterdir():
            if _is_link_or_reparse(child) or child.is_file():
                files.append(child)
            elif child.is_dir():
                files.append(child)
                stack.append(child)
            else:
                files.append(child)
    return files


def _parse_public_summary(
    content: bytes,
) -> tuple[dict[str, object] | None, tuple[ValidationIssue, ...]]:
    try:
        payload = json.loads(content.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None, (ValidationIssue("invalid_json", "summary.json"),)
    if not isinstance(payload, dict):
        return None, (ValidationIssue("invalid_public_schema", "summary.json"),)
    if _contains_private_field(payload):
        return None, (ValidationIssue("forbidden_private_field", "summary.json"),)
    allowed = {
        "schema_version",
        "run",
        "headline_metrics",
        "accuracy",
        "performance",
        "resource",
        "slice_publication",
    }
    unknown = _unknown_or_private_keys(payload, allowed)
    if unknown:
        return None, (ValidationIssue(unknown, "summary.json"),)
    try:
        valid = (
            payload["schema_version"] == _PUBLIC_SCHEMA_VERSION
            and _valid_run(payload["run"])
            and _valid_rates(payload["headline_metrics"], allow_none=True)
            and _valid_accuracy(payload["accuracy"])
            and _valid_performance(payload["performance"])
            and _valid_resource(payload["resource"])
            and _valid_slice_publication(payload["slice_publication"])
            and _valid_frozen_headline_relation(
                payload["run"], payload["accuracy"], payload["headline_metrics"]
            )
        )
    except (KeyError, TypeError):
        valid = False
    if not valid:
        return None, (ValidationIssue("invalid_public_schema", "summary.json"),)
    return payload, ()


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    payload: dict[str, object] = {}
    for key, value in pairs:
        if key in payload:
            raise ValueError("duplicate JSON key")
        payload[key] = value
    return payload


def _unknown_or_private_keys(value: object, allowed: set[str]) -> str | None:
    if not isinstance(value, dict):
        return "invalid_public_schema"
    for key in value:
        if key in _PRIVATE_FIELD_MARKERS or key.endswith("_sha256"):
            return "forbidden_private_field"
        if key not in allowed:
            return "unknown_json_field"
    return None


def _contains_private_field(value: object) -> bool:
    if isinstance(value, dict):
        for key, nested in value.items():
            if key in _PRIVATE_FIELD_MARKERS or key.endswith("_sha256"):
                return True
            if _contains_private_field(nested):
                return True
    elif isinstance(value, list):
        return any(_contains_private_field(item) for item in value)
    return False


def _valid_run(value: object) -> bool:
    if _unknown_or_private_keys(value, {"status", "dataset_hash", "config_hash"}):
        return False
    return (
        isinstance(value, dict)
        and set(value) == {"status", "dataset_hash", "config_hash"}
        and value["status"] in {RunState.COMPLETED.value, RunState.COMPLETED_WITH_FAILURES.value}
        and isinstance(value["dataset_hash"], str)
        and _SHA256_IDENTITY.fullmatch(value["dataset_hash"]) is not None
        and isinstance(value["config_hash"], str)
        and _SHA256_IDENTITY.fullmatch(value["config_hash"]) is not None
    )


def _valid_rates(value: object, *, allow_none: bool = False) -> bool:
    if value is None:
        return allow_none
    if _unknown_or_private_keys(value, set(_METRIC_NAMES)):
        return False
    return isinstance(value, dict) and all(
        _finite_number(value.get(name)) and float(value[name]) >= 0.0 for name in _METRIC_NAMES
    )


def _valid_accuracy(value: object) -> bool:
    if _unknown_or_private_keys(value, {"meeting_count", "frozen_failures"}):
        return False
    return (
        isinstance(value, dict)
        and set(value) == {"meeting_count", "frozen_failures"}
        and all(_nonnegative_int(value[key]) for key in value)
    )


def _valid_frozen_headline_relation(run: object, accuracy: object, headline: object) -> bool:
    if not isinstance(run, dict) or not isinstance(accuracy, dict):
        return False
    frozen_failures = accuracy["frozen_failures"]
    status = run["status"]
    if frozen_failures:
        return status == RunState.COMPLETED_WITH_FAILURES.value and headline is None
    return status == RunState.COMPLETED.value and headline is not None


def _valid_performance(value: object) -> bool:
    if _unknown_or_private_keys(
        value,
        {
            "status",
            "reason",
            "meeting_count",
            "included_meeting_count",
            "excluded_meeting_count",
            "corpus_rtf",
            "per_meeting_rtf",
            "model_call_seconds",
            "stt_wall_seconds",
            "job_e2e_seconds",
        },
    ):
        return False
    if not isinstance(value, dict):
        return False
    if value.get("status") == "not_available":
        return (
            set(value) == {"status", "reason"}
            and value["reason"] == "performance_summary_not_collected"
        )
    required = {
        "meeting_count",
        "included_meeting_count",
        "excluded_meeting_count",
        "corpus_rtf",
        "per_meeting_rtf",
        "model_call_seconds",
        "stt_wall_seconds",
        "job_e2e_seconds",
    }
    count_keys = {"meeting_count", "included_meeting_count", "excluded_meeting_count"}
    return (
        set(value) == required
        and all(_nonnegative_int(value[key]) for key in count_keys)
        and value["included_meeting_count"] + value["excluded_meeting_count"]
        == value["meeting_count"]
        and (
            value["corpus_rtf"] is None
            or (_finite_number(value["corpus_rtf"]) and float(value["corpus_rtf"]) >= 0.0)
        )
        and all(
            _valid_percentiles(value[key])
            for key in {
                "per_meeting_rtf",
                "model_call_seconds",
                "stt_wall_seconds",
                "job_e2e_seconds",
            }
        )
    )


def _valid_percentiles(value: object) -> bool:
    if _unknown_or_private_keys(value, {"p50", "p90", "maximum"}):
        return False
    if not isinstance(value, dict) or set(value) != {"p50", "p90", "maximum"}:
        return False
    values = (value["p50"], value["p90"], value["maximum"])
    if all(item is None for item in values):
        return True
    return all(_finite_number(item) and float(item) >= 0.0 for item in values) and (
        float(value["p50"]) <= float(value["p90"]) <= float(value["maximum"])
    )


def _valid_resource(value: object) -> bool:
    if _unknown_or_private_keys(
        value, {"status", "reason", "sample_count", "peak_rss_bytes", "peak_vram_bytes", "vram"}
    ):
        return False
    if not isinstance(value, dict):
        return False
    if value.get("status") == "not_available":
        return (
            set(value) == {"status", "reason"}
            and value["reason"] == "resource_summary_not_collected"
        )
    if set(value) != {"sample_count", "peak_rss_bytes", "peak_vram_bytes", "vram"}:
        return False
    vram = value["vram"]
    return (
        _nonnegative_int(value["sample_count"])
        and _nonnegative_int(value["peak_rss_bytes"])
        and (value["peak_vram_bytes"] is None or _nonnegative_int(value["peak_vram_bytes"]))
        and isinstance(vram, dict)
        and (
            (
                set(vram) == {"status"}
                and vram["status"] == "available"
                and _nonnegative_int(value["peak_vram_bytes"])
            )
            or (
                set(vram) == {"status", "reason"}
                and vram["status"] == "not_available"
                and vram["reason"] in _VRAM_UNAVAILABLE_CODES
                and value["peak_vram_bytes"] is None
            )
        )
    )


def _valid_slice_publication(value: object) -> bool:
    return value == {
        "status": "not_available",
        "reason": "public_slice_taxonomy_not_versioned",
    }


def _safe_reason(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", value))


def _finite_number(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, TypeError, ValueError):
        return False


def _nonnegative_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _parse_public_slice(
    content: bytes,
) -> tuple[dict[str, str] | None, tuple[ValidationIssue, ...]]:
    try:
        from io import StringIO

        reader = csv.reader(StringIO(content.decode("utf-8"), newline=""), strict=True)
        header = next(reader, None)
        if header != list(_SLICE_COLUMNS) or len(header) != len(set(header)):
            return None, (ValidationIssue("invalid_csv", "slices.csv"),)
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error, ValueError, OverflowError):
        return None, (ValidationIssue("invalid_csv", "slices.csv"),)
    if len(rows) != 1:
        return None, (ValidationIssue("invalid_csv", "slices.csv"),)
    row = rows[0]
    if len(row) != len(_SLICE_COLUMNS) or any(_formula_cell(value) for value in row):
        return None, (ValidationIssue("invalid_csv", "slices.csv"),)
    values = dict(zip(_SLICE_COLUMNS, row, strict=True))
    if not _valid_slice_row(values):
        return None, (ValidationIssue("invalid_csv", "slices.csv"),)
    return values, ()


def _valid_slice_summary_relation(row: Mapping[str, str], summary: Mapping[str, object]) -> bool:
    accuracy = summary.get("accuracy")
    headline = summary.get("headline_metrics")
    try:
        meeting_count = int(row["meeting_count"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    if not isinstance(accuracy, dict) or meeting_count != accuracy.get("meeting_count"):
        return False
    metrics = [row[name] for name in _METRIC_NAMES]
    if headline is None:
        return all(value == "" for value in metrics)
    if not isinstance(headline, dict) or any(value == "" for value in metrics):
        return False
    try:
        return all(float(row[name]) == float(headline[name]) for name in _METRIC_NAMES)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def _formula_cell(value: str) -> bool:
    return bool(value) and value[0] in "=+-@"


def _valid_slice_row(row: Mapping[str, str]) -> bool:
    try:
        metrics_valid = all(
            not row[name] or _finite_number(float(row[name])) and float(row[name]) >= 0.0
            for name in _METRIC_NAMES
        )
    except (TypeError, ValueError, OverflowError):
        return False
    return (
        row["category"] == "__overall__"
        and row["label"] == "__all__"
        and row["meeting_count"].isdigit()
        and row["duration_ms"].isdigit()
        and row["preliminary"] in {"true", "false"}
        and metrics_valid
    )


def _validate_markdown(content: bytes) -> tuple[ValidationIssue, ...]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return (ValidationIssue("invalid_markdown", "report.md"),)
    lines = text.splitlines()
    prefixes = (
        "# VietMeet benchmark report",
        "schema_version: ",
        "dataset_hash: ",
        "config_hash: ",
        "status: ",
        "meeting_count: ",
        "frozen_failures: ",
        "headline_metrics: ",
        "normalized_wer: ",
        "normalized_cer: ",
        "semantic_normalized_wer: ",
        "semantic_normalized_cer: ",
        "slice_publication: ",
    )
    if (
        len(lines) != len(prefixes)
        or lines[0] != prefixes[0]
        or any(
            not line.startswith(prefix)
            for line, prefix in zip(lines[1:], prefixes[1:], strict=True)
        )
    ):
        return (ValidationIssue("invalid_markdown", "report.md"),)
    return ()
