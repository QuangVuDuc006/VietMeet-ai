import json
import math
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

REQUIRED_FIELDS = {"sample_id", "audio_path", "reference_text", "category"}
OPTIONAL_FIELDS = {
    "duration_seconds",
    "speaker_count",
    "accent",
    "noise_level",
    "domain",
    "contains_technical_terms",
    "notes",
}
SUPPORTED_FIELDS = REQUIRED_FIELDS | OPTIONAL_FIELDS


@dataclass(frozen=True, slots=True)
class EvaluationSample:
    sample_id: str
    audio_path: Path
    audio_path_display: str
    reference_text: str
    category: str
    duration_seconds: float | None = None
    speaker_count: int | None = None
    accent: str | None = None
    noise_level: str | None = None
    domain: str | None = None
    contains_technical_terms: bool | None = None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class ManifestIssue:
    line_number: int | None
    code: str
    message: str


class ManifestValidationError(Exception):
    """Raised after collecting all safe-to-display manifest validation issues."""

    def __init__(self, issues: list[ManifestIssue]) -> None:
        self.issues = issues
        super().__init__(self._summary())

    def _summary(self) -> str:
        prefix = f"Manifest validation failed with {len(self.issues)} error(s)"
        details = "; ".join(
            f"line {issue.line_number}: {issue.code}"
            if issue.line_number is not None
            else issue.code
            for issue in self.issues[:5]
        )
        return f"{prefix}: {details}" if details else prefix


def _issue(line_number: int, code: str, message: str) -> ManifestIssue:
    return ManifestIssue(line_number=line_number, code=code, message=message)


def _required_text(
    record: dict[str, Any],
    field: str,
    line_number: int,
    issues: list[ManifestIssue],
) -> str | None:
    if field not in record:
        issues.append(_issue(line_number, "missing_field", f"Required field '{field}' is missing."))
        return None
    value = record[field]
    if not isinstance(value, str) or not value.strip():
        code = "empty_reference" if field == "reference_text" else "invalid_field"
        issues.append(_issue(line_number, code, f"Field '{field}' must be a non-empty string."))
        return None
    return value.strip() if field != "reference_text" else value


def _optional_text(
    record: dict[str, Any],
    field: str,
    line_number: int,
    issues: list[ManifestIssue],
) -> str | None:
    value = record.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        issues.append(_issue(line_number, "invalid_field", f"Field '{field}' must be a string."))
        return None
    return value.strip()


def _duration(
    record: dict[str, Any],
    line_number: int,
    issues: list[ManifestIssue],
) -> float | None:
    value = record.get("duration_seconds")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        issues.append(
            _issue(line_number, "invalid_duration", "duration_seconds must be a finite number.")
        )
        return None
    parsed = float(value)
    if not math.isfinite(parsed) or parsed <= 0:
        issues.append(
            _issue(
                line_number,
                "invalid_duration",
                "duration_seconds must be finite and greater than zero.",
            )
        )
        return None
    return parsed


def _speaker_count(
    record: dict[str, Any],
    line_number: int,
    issues: list[ManifestIssue],
) -> int | None:
    value = record.get("speaker_count")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        issues.append(
            _issue(line_number, "invalid_field", "speaker_count must be a positive integer.")
        )
        return None
    return value


def _technical_terms(
    record: dict[str, Any],
    line_number: int,
    issues: list[ManifestIssue],
) -> bool | None:
    value = record.get("contains_technical_terms")
    if value is None:
        return None
    if not isinstance(value, bool):
        issues.append(
            _issue(
                line_number,
                "invalid_field",
                "contains_technical_terms must be true or false.",
            )
        )
        return None
    return value


def _resolve_audio_path(
    value: str | None,
    dataset_root: Path,
    line_number: int,
    issues: list[ManifestIssue],
) -> tuple[Path, str] | None:
    if value is None:
        return None
    if "\x00" in value:
        issues.append(
            _issue(line_number, "invalid_audio_path", "audio_path contains invalid data.")
        )
        return None
    portable = value.replace("\\", "/")
    posix_path = PurePosixPath(portable)
    windows_path = PureWindowsPath(value)
    if posix_path.is_absolute() or windows_path.is_absolute() or windows_path.drive:
        issues.append(
            _issue(line_number, "path_outside_dataset", "audio_path must be dataset-relative.")
        )
        return None
    try:
        candidate = (dataset_root / Path(*posix_path.parts)).resolve()
    except OSError:
        issues.append(
            _issue(line_number, "invalid_audio_path", "audio_path could not be resolved.")
        )
        return None
    if not candidate.is_relative_to(dataset_root):
        issues.append(
            _issue(line_number, "path_outside_dataset", "audio_path leaves the dataset directory.")
        )
        return None
    try:
        if not candidate.is_file():
            issues.append(
                _issue(line_number, "missing_audio", "The referenced audio file is missing.")
            )
            return None
    except OSError:
        issues.append(
            _issue(line_number, "missing_audio", "The referenced audio file is unavailable.")
        )
        return None
    return candidate, candidate.relative_to(dataset_root).as_posix()


def _parse_record(
    record: object,
    *,
    dataset_root: Path,
    line_number: int,
    issues: list[ManifestIssue],
    allow_empty_reference: bool,
) -> EvaluationSample | None:
    issue_count = len(issues)
    if not isinstance(record, dict):
        issues.append(_issue(line_number, "malformed_record", "Each JSONL line must be an object."))
        return None
    unknown_fields = sorted(set(record) - SUPPORTED_FIELDS)
    if unknown_fields:
        issues.append(
            _issue(
                line_number,
                "unknown_field",
                f"Unsupported field(s): {', '.join(unknown_fields)}.",
            )
        )

    sample_id = _required_text(record, "sample_id", line_number, issues)
    raw_audio_path = _required_text(record, "audio_path", line_number, issues)
    reference_text = _required_text(record, "reference_text", line_number, issues)
    if (
        allow_empty_reference
        and record.get("reference_text") == ""
        and reference_text is None
        and issues
        and issues[-1].code == "empty_reference"
    ):
        issues.pop()
        reference_text = ""
    category = _required_text(record, "category", line_number, issues)
    resolved_audio = _resolve_audio_path(raw_audio_path, dataset_root, line_number, issues)
    duration_seconds = _duration(record, line_number, issues)
    speaker_count = _speaker_count(record, line_number, issues)
    contains_technical_terms = _technical_terms(record, line_number, issues)
    accent = _optional_text(record, "accent", line_number, issues)
    noise_level = _optional_text(record, "noise_level", line_number, issues)
    domain = _optional_text(record, "domain", line_number, issues)
    notes = _optional_text(record, "notes", line_number, issues)

    if len(issues) != issue_count or not all((sample_id, category, resolved_audio)):
        return None
    if reference_text is None:
        return None
    audio_path, audio_path_display = resolved_audio
    return EvaluationSample(
        sample_id=sample_id,
        audio_path=audio_path,
        audio_path_display=audio_path_display,
        reference_text=reference_text,
        category=category,
        duration_seconds=duration_seconds,
        speaker_count=speaker_count,
        accent=accent,
        noise_level=noise_level,
        domain=domain,
        contains_technical_terms=contains_technical_terms,
        notes=notes,
    )


def load_manifest(
    manifest_path: Path,
    *,
    allow_empty_reference: bool = False,
) -> list[EvaluationSample]:
    """Load and fully validate a dataset-relative JSONL manifest."""

    try:
        resolved_manifest = manifest_path.expanduser().resolve()
        if not resolved_manifest.is_file():
            raise OSError
        dataset_root = resolved_manifest.parent.resolve()
        lines = resolved_manifest.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise ManifestValidationError(
            [
                ManifestIssue(
                    None,
                    "manifest_unavailable",
                    "The manifest could not be read as UTF-8.",
                )
            ]
        ) from exc

    issues: list[ManifestIssue] = []
    samples: list[EvaluationSample] = []
    seen_sample_ids: dict[str, int] = {}
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            issues.append(_issue(line_number, "malformed_json", "Line is not valid JSON."))
            continue
        sample = _parse_record(
            record,
            dataset_root=dataset_root,
            line_number=line_number,
            issues=issues,
            allow_empty_reference=allow_empty_reference,
        )
        if sample is None:
            continue
        if sample.sample_id in seen_sample_ids:
            issues.append(
                _issue(
                    line_number,
                    "duplicate_sample_id",
                    f"sample_id duplicates line {seen_sample_ids[sample.sample_id]}.",
                )
            )
            continue
        seen_sample_ids[sample.sample_id] = line_number
        samples.append(sample)

    if not samples and not issues:
        issues.append(ManifestIssue(None, "empty_manifest", "The manifest contains no samples."))
    if issues:
        raise ManifestValidationError(issues)
    return samples
