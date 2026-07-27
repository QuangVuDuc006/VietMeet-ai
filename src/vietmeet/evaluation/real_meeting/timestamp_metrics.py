"""Timestamp validation adapter and aligned boundary diagnostics."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from vietmeet.evaluation.timestamps import (
    TimestampIssue,
    TimestampValidationResult,
    validate_timestamps,
)
from vietmeet.stt.contracts import TranscriptionOutcome


@dataclass(frozen=True, slots=True)
class TimestampBoundary:
    start_ms: int
    end_ms: int

    def __post_init__(self) -> None:
        if type(self.start_ms) is not int or type(self.end_ms) is not int:
            raise TypeError("timestamp boundaries must be integer milliseconds")
        if self.start_ms < 0 or self.end_ms <= self.start_ms:
            raise ValueError("timestamp boundaries must be ordered and nonnegative")


@dataclass(frozen=True, slots=True)
class SegmentAlignment:
    reference_index: int
    prediction_index: int

    def __post_init__(self) -> None:
        if type(self.reference_index) is not int or type(self.prediction_index) is not int:
            raise TypeError("alignment indices must be integers")
        if self.reference_index < 0 or self.prediction_index < 0:
            raise ValueError("alignment indices must be nonnegative")


@dataclass(frozen=True, slots=True)
class TimestampMetrics:
    validation: TimestampValidationResult
    reference_segment_count: int
    prediction_segment_count: int
    aligned_segment_count: int
    alignment_coverage: float
    boundary_mae_ms: float | None
    boundary_median_ms: float | None
    boundary_p95_ms: float | None


def _require_duration(duration_ms: object) -> int:
    if type(duration_ms) is not int:
        raise TypeError("duration_ms must be an integer")
    if duration_ms <= 0:
        raise ValueError("duration_ms must be positive")
    return duration_ms


def _field(value: object, name: str) -> object:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _adapt_predictions(
    predictions: Sequence[object],
) -> tuple[list[dict[str, object]], list[TimestampIssue], list[tuple[int, int] | None]]:
    adapted: list[dict[str, object]] = []
    strict_errors: list[TimestampIssue] = []
    boundaries: list[tuple[int, int] | None] = []
    for index, prediction in enumerate(predictions):
        raw_start = _field(prediction, "start_ms")
        raw_end = _field(prediction, "end_ms")
        strict = type(raw_start) is int and type(raw_end) is int
        if not strict:
            for field_name, raw_value in (("start_ms", raw_start), ("end_ms", raw_end)):
                if type(raw_value) is not int:
                    observed = raw_value
                    if isinstance(raw_value, float) and not math.isfinite(raw_value):
                        observed = str(raw_value)
                    elif not isinstance(raw_value, (int, float, str)) and raw_value is not None:
                        observed = type(raw_value).__name__
                    strict_errors.append(
                        TimestampIssue(
                            "non_integer_millisecond_timestamp",
                            "error",
                            index,
                            field_name,
                            observed,
                        )
                    )
            boundaries.append(None)
        else:
            if raw_end == raw_start:
                strict_errors.append(
                    TimestampIssue(
                        "end_not_after_start",
                        "error",
                        index,
                        "end_ms",
                        raw_end,
                    )
                )
            boundaries.append((raw_start, raw_end))
        adapted.append(
            {
                "sequence_number": _field(prediction, "sequence_number"),
                "start": raw_start / 1_000 if type(raw_start) is int else raw_start,
                "end": raw_end / 1_000 if type(raw_end) is int else raw_end,
                "text": _field(prediction, "text"),
            }
        )
    return adapted, strict_errors, boundaries


def _validate_alignment(
    alignment: Sequence[SegmentAlignment],
    reference_count: int,
    prediction_count: int,
) -> None:
    previous: SegmentAlignment | None = None
    for pair in alignment:
        if not isinstance(pair, SegmentAlignment):
            raise TypeError("alignment must contain SegmentAlignment values")
        if pair.reference_index >= reference_count or pair.prediction_index >= prediction_count:
            raise ValueError("alignment index is out of range")
        if previous is not None and (
            pair.reference_index <= previous.reference_index
            or pair.prediction_index <= previous.prediction_index
        ):
            raise ValueError("alignment must be unique and strictly ordered")
        previous = pair


def _percentile(values: Sequence[int], quantile: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(ordered[lower])
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def calculate_timestamp_metrics(
    reference: Sequence[TimestampBoundary],
    predictions: Sequence[object],
    duration_ms: int,
    alignment: Sequence[SegmentAlignment],
    *,
    outcome: TranscriptionOutcome = TranscriptionOutcome.TRANSCRIBED,
) -> TimestampMetrics:
    """Validate persisted predictions and score boundaries from explicit alignments only."""

    checked_duration = _require_duration(duration_ms)
    if isinstance(reference, (str, bytes)) or not isinstance(reference, Sequence):
        raise TypeError("reference must be a sequence")
    if isinstance(predictions, (str, bytes)) or not isinstance(predictions, Sequence):
        raise TypeError("predictions must be a sequence")
    if isinstance(alignment, (str, bytes)) or not isinstance(alignment, Sequence):
        raise TypeError("alignment must be a sequence")
    if not isinstance(outcome, TranscriptionOutcome):
        raise TypeError("outcome must be a TranscriptionOutcome")
    if any(not isinstance(boundary, TimestampBoundary) for boundary in reference):
        raise TypeError("reference must contain TimestampBoundary values")
    if any(boundary.end_ms > checked_duration for boundary in reference):
        raise ValueError("reference timestamp exceeds audio duration")

    adapted, strict_errors, prediction_boundaries = _adapt_predictions(predictions)
    validation = validate_timestamps(
        adapted,
        checked_duration / 1_000,
        duration_tolerance_seconds=0.0,
    )
    validation.errors[:0] = strict_errors
    if outcome is TranscriptionOutcome.NO_SPEECH:
        if predictions:
            validation.errors.append(
                TimestampIssue(
                    "no_speech_requires_empty_segments",
                    "error",
                    0,
                    "outcome",
                    outcome.value,
                )
            )
        else:
            validation.errors[:] = [
                issue for issue in validation.errors if issue.code != "empty_segment"
            ]
    _validate_alignment(alignment, len(reference), len(predictions))

    invalid_boundary_indices = {
        issue.segment_index
        for issue in validation.errors
        if issue.field in {"start", "end", "start_ms", "end_ms"}
    }
    errors: list[int] = []
    aligned_segment_count = 0
    for pair in alignment:
        prediction = prediction_boundaries[pair.prediction_index]
        if prediction is None or pair.prediction_index in invalid_boundary_indices:
            continue
        target = reference[pair.reference_index]
        errors.extend(
            (
                abs(target.start_ms - prediction[0]),
                abs(target.end_ms - prediction[1]),
            )
        )
        aligned_segment_count += 1
    coverage = aligned_segment_count / len(reference) if reference else 1.0
    return TimestampMetrics(
        validation=validation,
        reference_segment_count=len(reference),
        prediction_segment_count=len(predictions),
        aligned_segment_count=aligned_segment_count,
        alignment_coverage=coverage,
        boundary_mae_ms=(sum(errors) / len(errors) if errors else None),
        boundary_median_ms=(_percentile(errors, 0.5) if errors else None),
        boundary_p95_ms=(_percentile(errors, 0.95) if errors else None),
    )
