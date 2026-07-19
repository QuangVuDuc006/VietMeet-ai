import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True, slots=True)
class TimestampIssue:
    code: str
    severity: Literal["error", "warning"]
    segment_index: int
    field: str | None = None
    observed_value: int | float | str | None = None

    def as_dict(self) -> dict[str, int | float | str | None]:
        return {
            "code": self.code,
            "severity": self.severity,
            "segment_index": self.segment_index,
            "field": self.field,
            "observed_value": self.observed_value,
        }


@dataclass(frozen=True, slots=True)
class TimestampValidationResult:
    errors: list[TimestampIssue]
    warnings: list[TimestampIssue]

    @property
    def is_valid(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, object]:
        return {
            "is_valid": self.is_valid,
            "errors": [issue.as_dict() for issue in self.errors],
            "warnings": [issue.as_dict() for issue in self.warnings],
        }


def _field(segment: object, *names: str) -> object:
    if isinstance(segment, dict):
        for name in names:
            if name in segment:
                return segment[name]
        return None
    for name in names:
        if hasattr(segment, name):
            return getattr(segment, name)
    return None


def _number(value: object) -> tuple[float | None, str | None]:
    if isinstance(value, (bool, str, bytes, bytearray)):
        return None, "non_numeric_timestamp"
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None, "non_numeric_timestamp"
    if math.isnan(parsed):
        return None, "nan_timestamp"
    if math.isinf(parsed):
        return None, "infinite_timestamp"
    return parsed, None


def _sequence_number(value: object) -> int | None:
    if isinstance(value, (bool, str, bytes, bytearray)):
        return None
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(parsed) or not parsed.is_integer() or parsed < 0:
        return None
    return int(parsed)


def _safe_value(value: object) -> int | float | str | None:
    if value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    return type(value).__name__


def validate_timestamps(
    segments: Sequence[Any],
    audio_duration_seconds: float,
    *,
    duration_tolerance_seconds: float = 0.5,
    overlap_warning_seconds: float = 0.1,
) -> TimestampValidationResult:
    """Inspect segment integrity without changing timestamps, text, or ordering."""

    if (
        not math.isfinite(audio_duration_seconds)
        or audio_duration_seconds <= 0
        or not math.isfinite(duration_tolerance_seconds)
        or duration_tolerance_seconds < 0
        or not math.isfinite(overlap_warning_seconds)
        or overlap_warning_seconds < 0
    ):
        raise ValueError("Timestamp validation configuration must be finite and non-negative.")

    errors: list[TimestampIssue] = []
    warnings: list[TimestampIssue] = []
    previous_start: float | None = None
    previous_end: float | None = None
    previous_sequence_number: int | None = None
    seen_sequence_numbers: set[int] = set()

    if not segments:
        errors.append(TimestampIssue("empty_segment", "error", 0, "text"))

    for segment_index, segment in enumerate(segments):
        raw_sequence_number = _field(segment, "sequence_number", "id")
        sequence_number = _sequence_number(raw_sequence_number)
        if sequence_number is None:
            errors.append(
                TimestampIssue(
                    code="invalid_sequence",
                    severity="error",
                    segment_index=segment_index,
                    field="sequence_number",
                    observed_value=_safe_value(raw_sequence_number),
                )
            )
        else:
            if sequence_number in seen_sequence_numbers:
                errors.append(
                    TimestampIssue(
                        code="duplicate_sequence",
                        severity="error",
                        segment_index=segment_index,
                        field="sequence_number",
                        observed_value=sequence_number,
                    )
                )
            elif previous_sequence_number is not None:
                if sequence_number < previous_sequence_number:
                    errors.append(
                        TimestampIssue(
                            code="decreasing_sequence",
                            severity="error",
                            segment_index=segment_index,
                            field="sequence_number",
                            observed_value=sequence_number,
                        )
                    )
                elif sequence_number != previous_sequence_number + 1:
                    errors.append(
                        TimestampIssue(
                            code="non_contiguous_sequence",
                            severity="error",
                            segment_index=segment_index,
                            field="sequence_number",
                            observed_value=sequence_number,
                        )
                    )
            seen_sequence_numbers.add(sequence_number)
            previous_sequence_number = sequence_number

        text = _field(segment, "text")
        if not isinstance(text, str) or not text.strip():
            errors.append(
                TimestampIssue(
                    code="empty_segment",
                    severity="error",
                    segment_index=segment_index,
                    field="text",
                )
            )

        raw_start = _field(segment, "start", "start_time")
        raw_end = _field(segment, "end", "end_time")
        start, start_error = _number(raw_start)
        end, end_error = _number(raw_end)
        if start_error:
            errors.append(
                TimestampIssue(
                    code=start_error,
                    severity="error",
                    segment_index=segment_index,
                    field="start",
                    observed_value=_safe_value(raw_start),
                )
            )
        if end_error:
            errors.append(
                TimestampIssue(
                    code=end_error,
                    severity="error",
                    segment_index=segment_index,
                    field="end",
                    observed_value=_safe_value(raw_end),
                )
            )
        if start is not None:
            if start < 0:
                errors.append(
                    TimestampIssue("negative_start", "error", segment_index, "start", start)
                )
            if previous_start is not None and start < previous_start:
                errors.append(
                    TimestampIssue(
                        "non_monotonic_start",
                        "error",
                        segment_index,
                        "start",
                        start,
                    )
                )
            if previous_end is not None and previous_end - start > overlap_warning_seconds:
                warnings.append(
                    TimestampIssue("excessive_overlap", "warning", segment_index, "start", start)
                )
            previous_start = start

        if end is not None:
            if end > audio_duration_seconds + duration_tolerance_seconds:
                errors.append(TimestampIssue("end_after_audio", "error", segment_index, "end", end))
            if previous_end is not None and end < previous_end:
                errors.append(
                    TimestampIssue("non_monotonic_end", "error", segment_index, "end", end)
                )
            previous_end = end

        if start is not None and end is not None and end < start:
            errors.append(TimestampIssue("end_before_start", "error", segment_index, "end", end))

    return TimestampValidationResult(errors=errors, warnings=warnings)
