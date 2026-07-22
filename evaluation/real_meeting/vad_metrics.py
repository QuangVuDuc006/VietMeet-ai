"""Pure interval-mask diagnostics for voice activity detection."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from services.stt.contracts import TranscriptionOutcome


@dataclass(frozen=True, slots=True, order=True)
class TimeInterval:
    """A half-open interval persisted in integer milliseconds."""

    start_ms: int
    end_ms: int

    def __post_init__(self) -> None:
        if type(self.start_ms) is not int or type(self.end_ms) is not int:
            raise TypeError("interval boundaries must be integer milliseconds")
        if self.start_ms < 0 or self.end_ms <= self.start_ms:
            raise ValueError("interval boundaries must be nonnegative and increasing")

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(frozen=True, slots=True)
class VadMetrics:
    scorable_duration_ms: int
    reference_speech_ms: int
    predicted_speech_ms: int
    speech_miss_ms: int
    silence_intrusion_ms: int
    speech_miss_rate: float
    silence_intrusion_rate: float
    correct_no_speech: bool
    false_no_speech: bool
    transcripts_wholly_in_verified_silence: int


def merge_intervals(intervals: Iterable[TimeInterval]) -> tuple[TimeInterval, ...]:
    """Return the deterministic union of overlapping or touching intervals."""

    if isinstance(intervals, (str, bytes)):
        raise TypeError("intervals must be an iterable of TimeInterval values")
    values = tuple(intervals)
    if any(not isinstance(interval, TimeInterval) for interval in values):
        raise TypeError("intervals must contain TimeInterval values")
    ordered = sorted(values)
    merged: list[TimeInterval] = []
    for interval in ordered:
        if not merged or interval.start_ms > merged[-1].end_ms:
            merged.append(interval)
            continue
        previous = merged[-1]
        merged[-1] = TimeInterval(previous.start_ms, max(previous.end_ms, interval.end_ms))
    return tuple(merged)


def _require_duration(duration_ms: object) -> int:
    if type(duration_ms) is not int:
        raise TypeError("duration_ms must be an integer")
    if duration_ms <= 0:
        raise ValueError("duration_ms must be positive")
    return duration_ms


def _validate_mask(intervals: Iterable[TimeInterval], duration_ms: int) -> tuple[TimeInterval, ...]:
    merged = merge_intervals(intervals)
    if any(interval.end_ms > duration_ms for interval in merged):
        raise ValueError("interval exceeds audio duration")
    return merged


def _subtract(
    intervals: Sequence[TimeInterval],
    exclusions: Sequence[TimeInterval],
) -> tuple[TimeInterval, ...]:
    result: list[TimeInterval] = []
    for interval in intervals:
        cursor = interval.start_ms
        for exclusion in exclusions:
            if exclusion.end_ms <= cursor:
                continue
            if exclusion.start_ms >= interval.end_ms:
                break
            if exclusion.start_ms > cursor:
                result.append(TimeInterval(cursor, min(exclusion.start_ms, interval.end_ms)))
            cursor = max(cursor, exclusion.end_ms)
            if cursor >= interval.end_ms:
                break
        if cursor < interval.end_ms:
            result.append(TimeInterval(cursor, interval.end_ms))
    return tuple(result)


def _intersection_duration(
    left: Sequence[TimeInterval],
    right: Sequence[TimeInterval],
) -> int:
    total = 0
    left_index = 0
    right_index = 0
    while left_index < len(left) and right_index < len(right):
        first = left[left_index]
        second = right[right_index]
        total += max(0, min(first.end_ms, second.end_ms) - max(first.start_ms, second.start_ms))
        if first.end_ms <= second.end_ms:
            left_index += 1
        else:
            right_index += 1
    return total


def _is_contained(interval: TimeInterval, mask: Sequence[TimeInterval]) -> bool:
    return any(
        region.start_ms <= interval.start_ms and interval.end_ms <= region.end_ms for region in mask
    )


def calculate_vad_metrics(
    reference: Iterable[TimeInterval],
    predicted: Iterable[TimeInterval],
    transcripts: Iterable[TimeInterval],
    duration_ms: int,
    outcome: TranscriptionOutcome,
    *,
    uncertainty: Iterable[TimeInterval] = (),
    unscorable: Iterable[TimeInterval] = (),
) -> VadMetrics:
    """Compare explicit speech masks after removing explicit evaluation exclusions."""

    checked_duration = _require_duration(duration_ms)
    if not isinstance(outcome, TranscriptionOutcome):
        raise TypeError("outcome must be a TranscriptionOutcome")
    excluded = _validate_mask((*tuple(uncertainty), *tuple(unscorable)), checked_duration)
    reference_mask = _subtract(_validate_mask(reference, checked_duration), excluded)
    predicted_mask = _subtract(_validate_mask(predicted, checked_duration), excluded)
    transcript_intervals = tuple(transcripts)
    if any(not isinstance(interval, TimeInterval) for interval in transcript_intervals):
        raise TypeError("transcripts must contain TimeInterval values")
    if any(interval.end_ms > checked_duration for interval in transcript_intervals):
        raise ValueError("transcript interval exceeds audio duration")
    scorable_mask = _subtract((TimeInterval(0, checked_duration),), excluded)
    verified_silence = _subtract(scorable_mask, reference_mask)

    reference_speech_ms = sum(interval.duration_ms for interval in reference_mask)
    predicted_speech_ms = sum(interval.duration_ms for interval in predicted_mask)
    matched_speech_ms = _intersection_duration(reference_mask, predicted_mask)
    speech_miss_ms = reference_speech_ms - matched_speech_ms
    silence_intrusion_ms = predicted_speech_ms - matched_speech_ms
    scorable_duration_ms = sum(interval.duration_ms for interval in scorable_mask)
    verified_silence_ms = scorable_duration_ms - reference_speech_ms
    reported_no_speech = outcome is TranscriptionOutcome.NO_SPEECH

    return VadMetrics(
        scorable_duration_ms=scorable_duration_ms,
        reference_speech_ms=reference_speech_ms,
        predicted_speech_ms=predicted_speech_ms,
        speech_miss_ms=speech_miss_ms,
        silence_intrusion_ms=silence_intrusion_ms,
        speech_miss_rate=(speech_miss_ms / reference_speech_ms if reference_speech_ms else 0.0),
        silence_intrusion_rate=(
            silence_intrusion_ms / verified_silence_ms if verified_silence_ms else 0.0
        ),
        correct_no_speech=reported_no_speech and reference_speech_ms == 0,
        false_no_speech=reported_no_speech and reference_speech_ms > 0,
        transcripts_wholly_in_verified_silence=sum(
            _is_contained(interval, verified_silence) for interval in transcript_intervals
        ),
    )
