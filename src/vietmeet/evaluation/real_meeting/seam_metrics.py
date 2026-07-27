"""Ownership-boundary diagnostics for chunked transcription."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import jiwer

from vietmeet.evaluation.metrics import EditStatistics
from vietmeet.stt.contracts import CanonicalWavChunkPlan, CanonicalWavWindow

SEAM_WINDOW_RADIUS_MS = 10_000


@dataclass(frozen=True, slots=True)
class TimedToken:
    token: str
    start_ms: int
    end_ms: int

    def __post_init__(self) -> None:
        if (
            type(self.token) is not str
            or not self.token
            or any(character.isspace() for character in self.token)
        ):
            raise ValueError("token must be one nonempty whitespace-free string")
        if type(self.start_ms) is not int or type(self.end_ms) is not int:
            raise TypeError("token boundaries must be integer milliseconds")
        if self.start_ms < 0 or self.end_ms <= self.start_ms:
            raise ValueError("token boundaries must be nonnegative and increasing")


@dataclass(frozen=True, slots=True)
class SeamMetrics:
    seams_ms: tuple[int, ...]
    seam_window_radius_ms: int
    inside: EditStatistics
    outside: EditStatistics
    duplicate_reference_sequences: tuple[tuple[str, ...], ...]
    omitted_reference_sequences: tuple[tuple[str, ...], ...]
    duplicate_event_count: int
    omission_event_count: int
    duplicate_events_per_hour: float
    omission_events_per_hour: float


def _milliseconds(seconds: float) -> int:
    return math.floor(seconds * 1_000 + 0.5)


def ownership_seams(
    windows: Sequence[CanonicalWavWindow | CanonicalWavChunkPlan],
) -> tuple[int, ...]:
    """Derive public integer-ms seams from adjacent ownership intervals."""

    if isinstance(windows, (str, bytes)) or not isinstance(windows, Sequence):
        raise TypeError("windows must be a sequence of canonical windows or plans")
    canonical: list[CanonicalWavWindow] = []
    for item in windows:
        if isinstance(item, CanonicalWavChunkPlan):
            canonical.append(item.window)
        elif isinstance(item, CanonicalWavWindow):
            canonical.append(item)
        else:
            raise TypeError("windows must contain canonical windows or plans")
    seams: list[int] = []
    for previous, current in zip(canonical, canonical[1:], strict=False):
        if current.sequence_number != previous.sequence_number + 1:
            raise ValueError("canonical windows must have contiguous sequence numbers")
        if previous.ownership.end_seconds != current.ownership.start_seconds:
            raise ValueError("adjacent ownership intervals must share a boundary")
        seam_ms = _milliseconds(current.ownership.start_seconds)
        if seam_ms <= 0 or (seams and seam_ms <= seams[-1]):
            raise ValueError("rounded ownership seams must be positive and increasing")
        seams.append(seam_ms)
    return tuple(seams)


def _require_duration(duration_ms: object) -> int:
    if type(duration_ms) is not int:
        raise TypeError("duration_ms must be an integer")
    if duration_ms <= 0:
        raise ValueError("duration_ms must be positive")
    return duration_ms


def _validate_seams(seams_ms: Sequence[int], duration_ms: int) -> tuple[int, ...]:
    if isinstance(seams_ms, (str, bytes)) or not isinstance(seams_ms, Sequence):
        raise TypeError("seams_ms must be a sequence")
    seams = tuple(seams_ms)
    if any(type(seam) is not int for seam in seams):
        raise TypeError("seams must be integer milliseconds")
    if any(seam <= 0 or seam >= duration_ms for seam in seams):
        raise ValueError("seams must be internal audio boundaries")
    if any(current <= previous for previous, current in zip(seams, seams[1:], strict=False)):
        raise ValueError("seams must be unique and strictly ordered")
    return seams


def _validate_tokens(tokens: Sequence[TimedToken], duration_ms: int, label: str) -> None:
    if isinstance(tokens, (str, bytes)) or not isinstance(tokens, Sequence):
        raise TypeError(f"{label} must be a sequence")
    previous_start = -1
    for token in tokens:
        if not isinstance(token, TimedToken):
            raise TypeError(f"{label} must contain TimedToken values")
        if token.end_ms > duration_ms:
            raise ValueError(f"{label} token exceeds audio duration")
        if token.start_ms < previous_start:
            raise ValueError(f"{label} tokens must be timestamp ordered")
        previous_start = token.start_ms


def _inside(token: TimedToken, seams: Sequence[int]) -> bool:
    doubled_midpoint = token.start_ms + token.end_ms
    return any(
        2 * (seam - SEAM_WINDOW_RADIUS_MS) <= doubled_midpoint <= 2 * (seam + SEAM_WINDOW_RADIUS_MS)
        for seam in seams
    )


def _contains_sequence(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    return any(
        tuple(haystack[index : index + len(needle)]) == tuple(needle)
        for index in range(len(haystack) - len(needle) + 1)
    )


def _runs(tokens: Sequence[TimedToken], seams: Sequence[int]) -> tuple[tuple[str, ...], ...]:
    runs: list[tuple[str, ...]] = []
    current: list[str] = []
    for token in tokens:
        if _inside(token, seams):
            current.append(token.token)
        elif current:
            runs.append(tuple(current))
            current = []
    if current:
        runs.append(tuple(current))
    return tuple(runs)


def _statistics(counts: list[int]) -> EditStatistics:
    return EditStatistics(
        hits=counts[0],
        substitutions=counts[1],
        deletions=counts[2],
        insertions=counts[3],
    )


def calculate_seam_metrics(
    reference_tokens: Sequence[TimedToken],
    hypothesis_tokens: Sequence[TimedToken],
    seams_ms: Sequence[int],
    duration_ms: int,
) -> SeamMetrics:
    """Partition one global word alignment using an inclusive +/-10-second seam policy."""

    checked_duration = _require_duration(duration_ms)
    seams = _validate_seams(seams_ms, checked_duration)
    _validate_tokens(reference_tokens, checked_duration, "reference_tokens")
    _validate_tokens(hypothesis_tokens, checked_duration, "hypothesis_tokens")
    inside_counts = [0, 0, 0, 0]
    outside_counts = [0, 0, 0, 0]
    duplicate_events: list[tuple[str, ...]] = []
    omission_events: list[tuple[str, ...]] = []
    reference_text = [token.token for token in reference_tokens]

    if reference_tokens and hypothesis_tokens:
        output = jiwer.process_words(
            " ".join(reference_text),
            " ".join(token.token for token in hypothesis_tokens),
        )
        chunks = output.alignments[0]
    elif reference_tokens:
        chunks = (jiwer.AlignmentChunk("delete", 0, len(reference_tokens), 0, 0),)
    elif hypothesis_tokens:
        chunks = (jiwer.AlignmentChunk("insert", 0, 0, 0, len(hypothesis_tokens)),)
    else:
        chunks = ()

    for chunk in chunks:
        references = reference_tokens[chunk.ref_start_idx : chunk.ref_end_idx]
        hypotheses = hypothesis_tokens[chunk.hyp_start_idx : chunk.hyp_end_idx]
        if chunk.type == "equal":
            for token in references:
                (inside_counts if _inside(token, seams) else outside_counts)[0] += 1
        elif chunk.type == "substitute":
            paired_count = min(len(references), len(hypotheses))
            for token in references[:paired_count]:
                (inside_counts if _inside(token, seams) else outside_counts)[1] += 1
            for token in references[paired_count:]:
                (inside_counts if _inside(token, seams) else outside_counts)[2] += 1
            for token in hypotheses[paired_count:]:
                (inside_counts if _inside(token, seams) else outside_counts)[3] += 1
            omission_events.extend(_runs(references[paired_count:], seams))
            for sequence in _runs(hypotheses[paired_count:], seams):
                if _contains_sequence(reference_text, sequence):
                    duplicate_events.append(sequence)
        elif chunk.type == "delete":
            for token in references:
                (inside_counts if _inside(token, seams) else outside_counts)[2] += 1
            omission_events.extend(_runs(references, seams))
        elif chunk.type == "insert":
            for token in hypotheses:
                (inside_counts if _inside(token, seams) else outside_counts)[3] += 1
            for sequence in _runs(hypotheses, seams):
                if _contains_sequence(reference_text, sequence):
                    duplicate_events.append(sequence)

    hours = checked_duration / 3_600_000
    return SeamMetrics(
        seams_ms=seams,
        seam_window_radius_ms=SEAM_WINDOW_RADIUS_MS,
        inside=_statistics(inside_counts),
        outside=_statistics(outside_counts),
        duplicate_reference_sequences=tuple(duplicate_events),
        omitted_reference_sequences=tuple(omission_events),
        duplicate_event_count=len(duplicate_events),
        omission_event_count=len(omission_events),
        duplicate_events_per_hour=len(duplicate_events) / hours,
        omission_events_per_hour=len(omission_events) / hours,
    )
