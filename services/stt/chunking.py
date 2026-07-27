"""Plan original-audio decode windows and merge their timestamped segments."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass

from services.stt.contracts import (
    AbsoluteRawTranscriptSegment,
    CanonicalWavChunkPlan,
    CanonicalWavWindow,
    ChunkPolicy,
    ChunkTranscriptionResult,
    OwnershipInterval,
    TranscriptSegment,
)

TIMESTAMP_OVERLAP_TOLERANCE_SECONDS = 0.1
TIMESTAMP_COMPARISON_EPSILON_SECONDS = 1e-12
# 16,384 permits four hours of one-second windows while bounding memory use.
MAX_PLANNED_WINDOWS = 16_384
_WHITESPACE = re.compile(r"\s+")


class ChunkMergeError(ValueError):
    """Chunk output cannot be merged without losing timeline integrity."""


class AmbiguousSegmentOverlapError(ChunkMergeError):
    """Distinct segments overlap beyond the accepted timestamp tolerance."""

    def __init__(self, conflicts: Iterable[SegmentOverlapConflict]) -> None:
        captured_conflicts = tuple(conflicts)
        if not captured_conflicts:
            raise ValueError("at least one overlap conflict is required")
        super().__init__("distinct transcript segments overlap ambiguously")
        self.conflicts = captured_conflicts
        self.overlap_seconds = captured_conflicts[0].overlap_seconds
        self.implicated_ownership_seams = tuple(
            sorted(
                {
                    seam
                    for conflict in captured_conflicts
                    for seam in conflict.implicated_ownership_seams
                }
            )
        )


@dataclass(frozen=True, slots=True)
class SegmentOverlapConflict:
    """One strict-merge conflict with enough provenance for seam recovery."""

    left: AbsoluteRawTranscriptSegment
    right: AbsoluteRawTranscriptSegment
    overlap_seconds: float
    implicated_ownership_seams: tuple[float, ...]

    @property
    def left_normalized_text(self) -> str:
        return self.left.text.casefold()

    @property
    def right_normalized_text(self) -> str:
        return self.right.text.casefold()


@dataclass(frozen=True, slots=True)
class SeamReconciliationBand:
    """A bounded original-audio region decoded once to reconcile seams."""

    start_seconds: float
    end_seconds: float
    implicated_seams: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class CanonicalWavReconciliationPlan:
    """Frame-authoritative source slice for one combined seam band."""

    start_frame: int
    end_frame: int
    band: SeamReconciliationBand


@dataclass(frozen=True, slots=True)
class ReconciledChunkMerge:
    """Strict merge output plus the exact candidates changed by reconciliation."""

    segments: tuple[TranscriptSegment, ...]
    removed_primary_candidates: tuple[AbsoluteRawTranscriptSegment, ...]
    inserted_secondary_candidates: tuple[AbsoluteRawTranscriptSegment, ...]


def _validate_duration(duration_seconds: float) -> None:
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValueError("duration_seconds must be finite and positive")


def plan_chunks(
    duration_seconds: float,
    policy: ChunkPolicy,
) -> tuple[CanonicalWavWindow, ...]:
    """Plan bounded windows with midpoint-split ownership in original time."""

    _validate_duration(duration_seconds)
    if not policy.enabled or duration_seconds <= policy.max_chunk_seconds:
        return (
            CanonicalWavWindow(
                sequence_number=0,
                start_seconds=0.0,
                end_seconds=duration_seconds,
                ownership=OwnershipInterval(0.0, duration_seconds, includes_end=True),
            ),
        )

    stride_seconds = policy.stride_seconds
    remaining_seconds = duration_seconds - policy.max_chunk_seconds
    raw_additional_windows = remaining_seconds / stride_seconds
    if not math.isfinite(raw_additional_windows):
        raise ValueError("chunk plan requires too many windows")
    nearest_integer = round(raw_additional_windows)
    if math.isclose(
        raw_additional_windows,
        nearest_integer,
        rel_tol=0.0,
        abs_tol=TIMESTAMP_COMPARISON_EPSILON_SECONDS,
    ):
        additional_windows = nearest_integer
    else:
        additional_windows = math.ceil(raw_additional_windows)
    window_count = 1 + additional_windows
    if window_count > MAX_PLANNED_WINDOWS:
        raise ValueError("chunk plan requires too many windows")

    bounds: list[tuple[float, float]] = []
    previous_start = -1.0
    for index in range(window_count):
        start = index * stride_seconds
        if start <= previous_start:
            raise ValueError("chunk window start did not advance")
        end = min(start + policy.max_chunk_seconds, duration_seconds)
        bounds.append((start, end))
        previous_start = start

    ownership_boundaries = [0.0]
    ownership_boundaries.extend(
        (left_end + right_start) / 2
        for (_, left_end), (right_start, _) in zip(bounds, bounds[1:], strict=False)
    )
    ownership_boundaries.append(duration_seconds)
    final_index = len(bounds) - 1
    return tuple(
        CanonicalWavWindow(
            sequence_number=index,
            start_seconds=start_seconds,
            end_seconds=end_seconds,
            ownership=OwnershipInterval(
                ownership_boundaries[index],
                ownership_boundaries[index + 1],
                includes_end=index == final_index,
            ),
        )
        for index, (start_seconds, end_seconds) in enumerate(bounds)
    )


def _require_exact_positive_integer(value: int, field_name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")


def _single_frame_plan(
    frame_count: int,
    sample_rate: int,
) -> tuple[CanonicalWavChunkPlan, ...]:
    duration_seconds = frame_count / sample_rate
    window = CanonicalWavWindow(
        sequence_number=0,
        start_seconds=0.0,
        end_seconds=duration_seconds,
        ownership=OwnershipInterval(0.0, duration_seconds, includes_end=True),
    )
    return (CanonicalWavChunkPlan(start_frame=0, end_frame=frame_count, window=window),)


def plan_wav_chunks(
    frame_count: int,
    sample_rate: int,
    policy: ChunkPolicy,
) -> tuple[CanonicalWavChunkPlan, ...]:
    """Plan WAV slices in frames, then derive compatibility timestamps.

    Maximum duration rounds up with ``ceil`` so it can exceed the configured
    duration by less than one source frame. Overlap rounds to the nearest frame,
    with exact half frames rounded up, then clamps to keep a one-frame stride.
    """

    _require_exact_positive_integer(frame_count, "frame_count")
    _require_exact_positive_integer(sample_rate, "sample_rate")
    if not policy.enabled:
        return _single_frame_plan(frame_count, sample_rate)

    try:
        max_frames = math.ceil(policy.max_chunk_seconds * sample_rate)
        overlap_frames = math.floor(policy.overlap_seconds * sample_rate + 0.5)
    except OverflowError as exc:
        raise ValueError("frame policy is not representable") from exc
    max_frames = max(1, max_frames)
    overlap_frames = min(max(0, overlap_frames), max_frames - 1)
    if frame_count <= max_frames:
        return _single_frame_plan(frame_count, sample_rate)

    stride_frames = max_frames - overlap_frames
    additional_windows = (frame_count - max_frames + stride_frames - 1) // stride_frames
    window_count = 1 + additional_windows
    if window_count > MAX_PLANNED_WINDOWS:
        raise ValueError("chunk plan requires too many windows")

    frame_bounds = tuple(
        (
            index * stride_frames,
            min(index * stride_frames + max_frames, frame_count),
        )
        for index in range(window_count)
    )
    ownership_boundaries = [0.0]
    ownership_boundaries.extend(
        (left_end + right_start) / (2 * sample_rate)
        for (_, left_end), (right_start, _) in zip(frame_bounds, frame_bounds[1:], strict=False)
    )
    ownership_boundaries.append(frame_count / sample_rate)
    final_index = window_count - 1
    return tuple(
        CanonicalWavChunkPlan(
            start_frame=start_frame,
            end_frame=end_frame,
            window=CanonicalWavWindow(
                sequence_number=index,
                start_seconds=start_frame / sample_rate,
                end_seconds=end_frame / sample_rate,
                ownership=OwnershipInterval(
                    ownership_boundaries[index],
                    ownership_boundaries[index + 1],
                    includes_end=index == final_index,
                ),
            ),
        )
        for index, (start_frame, end_frame) in enumerate(frame_bounds)
    )


def _normalize_text(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _interval_overlap(
    left: AbsoluteRawTranscriptSegment,
    right: AbsoluteRawTranscriptSegment,
) -> float:
    return max(0.0, min(left.end_time, right.end_time) - max(left.start_time, right.start_time))


def _candidate_quality(segment: AbsoluteRawTranscriptSegment) -> tuple[float, int, int]:
    return (
        segment.decode_edge_distance,
        -segment.chunk_sequence_number,
        -segment.source_sequence_number,
    )


def _absolute_candidates(
    chunk_results: Iterable[ChunkTranscriptionResult],
    duration_seconds: float,
) -> list[AbsoluteRawTranscriptSegment]:
    candidates: list[AbsoluteRawTranscriptSegment] = []
    for result in chunk_results:
        window = result.window
        for segment in result.segments:
            try:
                relative_start = float(segment.start_time)
                relative_end = float(segment.end_time)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ChunkMergeError("segment timestamps must be numeric") from exc
            if (
                not math.isfinite(relative_start)
                or not math.isfinite(relative_end)
                or relative_end <= relative_start
            ):
                raise ChunkMergeError("segment timestamps must be finite and ordered")
            if not isinstance(segment.text, str) or "\x00" in segment.text:
                raise ChunkMergeError("segment text must be valid text")
            text = _normalize_text(segment.text)
            if not text:
                continue

            absolute_start = window.start_seconds + relative_start
            absolute_end = window.start_seconds + relative_end
            start_time = min(duration_seconds, max(0.0, absolute_start))
            end_time = min(duration_seconds, max(0.0, absolute_end))
            if end_time <= start_time:
                raise ChunkMergeError("clamped segment has no positive duration")
            midpoint = (start_time + end_time) / 2
            if not window.ownership.contains(midpoint):
                continue
            decode_edge_distance = min(
                midpoint - window.start_seconds,
                window.end_seconds - midpoint,
            )
            candidates.append(
                AbsoluteRawTranscriptSegment(
                    chunk_sequence_number=window.sequence_number,
                    source_sequence_number=segment.sequence_number,
                    start_time=start_time,
                    end_time=end_time,
                    text=text,
                    confidence=segment.confidence,
                    decode_edge_distance=decode_edge_distance,
                )
            )
    return candidates


def _remove_overlapping_exact_duplicates(
    candidates: list[AbsoluteRawTranscriptSegment],
) -> list[AbsoluteRawTranscriptSegment]:
    selected: list[AbsoluteRawTranscriptSegment] = []
    for candidate in sorted(candidates, key=_candidate_quality, reverse=True):
        normalized = candidate.text.casefold()
        if any(
            normalized == retained.text.casefold() and _interval_overlap(candidate, retained) > 0
            for retained in selected
        ):
            continue
        selected.append(candidate)
    return selected


def _window_seams(
    chunk_results: Iterable[ChunkTranscriptionResult],
) -> tuple[tuple[int, float], ...]:
    windows = {result.window.sequence_number: result.window for result in chunk_results}
    ordered = sorted(windows.values(), key=lambda window: window.sequence_number)
    return tuple(
        (right.sequence_number, right.ownership.start_seconds)
        for left, right in zip(ordered, ordered[1:], strict=False)
        if math.isclose(
            left.ownership.end_seconds,
            right.ownership.start_seconds,
            rel_tol=0.0,
            abs_tol=TIMESTAMP_COMPARISON_EPSILON_SECONDS,
        )
    )


def _conflict_seams(
    left: AbsoluteRawTranscriptSegment,
    right: AbsoluteRawTranscriptSegment,
    seams: tuple[tuple[int, float], ...],
) -> tuple[float, ...]:
    first_chunk = min(left.chunk_sequence_number, right.chunk_sequence_number)
    last_chunk = max(left.chunk_sequence_number, right.chunk_sequence_number)
    if first_chunk == last_chunk:
        return ()
    return tuple(
        seam_seconds
        for right_chunk_sequence, seam_seconds in seams
        if first_chunk < right_chunk_sequence <= last_chunk
    )


def _merge_absolute_candidates(
    candidates: Iterable[AbsoluteRawTranscriptSegment],
    *,
    seams: tuple[tuple[int, float], ...],
) -> tuple[TranscriptSegment, ...]:
    retained = _remove_overlapping_exact_duplicates(list(candidates))
    retained.sort(
        key=lambda segment: (
            segment.start_time,
            segment.end_time,
            segment.chunk_sequence_number,
            segment.source_sequence_number,
            segment.text,
        )
    )

    conflicts: list[SegmentOverlapConflict] = []
    for index, left in enumerate(retained):
        for right in retained[index + 1 :]:
            if right.start_time >= left.end_time:
                break
            overlap = _interval_overlap(left, right)
            if left.text.casefold() != right.text.casefold() and (
                overlap > TIMESTAMP_OVERLAP_TOLERANCE_SECONDS + TIMESTAMP_COMPARISON_EPSILON_SECONDS
            ):
                conflicts.append(
                    SegmentOverlapConflict(
                        left=left,
                        right=right,
                        overlap_seconds=overlap,
                        implicated_ownership_seams=_conflict_seams(left, right, seams),
                    )
                )
    if conflicts:
        raise AmbiguousSegmentOverlapError(conflicts)

    # A cross-chunk overlap can naturally produce a later-starting segment whose
    # end precedes the previous candidate's end. Classify material overlaps first
    # so the caller can reconcile their implicated ownership seam instead of
    # collapsing the recoverable conflict into a generic monotonicity failure.
    previous_end: float | None = None
    for segment in retained:
        if previous_end is not None and segment.end_time < previous_end:
            raise ChunkMergeError("merged segment end timestamps must not decrease")
        previous_end = segment.end_time

    return tuple(
        TranscriptSegment(
            sequence_number=sequence_number,
            start_time=segment.start_time,
            end_time=segment.end_time,
            text=segment.text,
            confidence=segment.confidence,
        )
        for sequence_number, segment in enumerate(retained)
    )


def merge_chunk_segments(
    chunk_results: Iterable[ChunkTranscriptionResult],
    *,
    duration_seconds: float,
) -> tuple[TranscriptSegment, ...]:
    """Restore absolute time, apply ownership, deduplicate, and resequence."""

    _validate_duration(duration_seconds)
    captured_results = tuple(chunk_results)
    return _merge_absolute_candidates(
        _absolute_candidates(captured_results, duration_seconds),
        seams=_window_seams(captured_results),
    )


def plan_seam_reconciliation_bands(
    implicated_seams: Iterable[float],
    *,
    context_seconds: float,
    duration_seconds: float,
) -> tuple[SeamReconciliationBand, ...]:
    """Bound seam context and combine bands that overlap or touch."""

    _validate_duration(duration_seconds)
    if not math.isfinite(context_seconds) or context_seconds <= 0:
        raise ValueError("context_seconds must be finite and positive")
    seams = tuple(sorted(set(implicated_seams)))
    if not seams:
        return ()
    raw_bands: list[SeamReconciliationBand] = []
    for seam in seams:
        if not math.isfinite(seam) or not 0 <= seam <= duration_seconds:
            raise ValueError("implicated seam must be within the audio duration")
        start = max(0.0, seam - context_seconds)
        end = min(duration_seconds, seam + context_seconds)
        if end <= start:
            raise ValueError("seam reconciliation band must have positive duration")
        raw_bands.append(SeamReconciliationBand(start, end, (seam,)))

    merged: list[SeamReconciliationBand] = []
    for band in raw_bands:
        if merged and band.start_seconds <= (
            merged[-1].end_seconds + TIMESTAMP_COMPARISON_EPSILON_SECONDS
        ):
            previous = merged[-1]
            merged[-1] = SeamReconciliationBand(
                start_seconds=previous.start_seconds,
                end_seconds=max(previous.end_seconds, band.end_seconds),
                implicated_seams=previous.implicated_seams + band.implicated_seams,
            )
        else:
            merged.append(band)
    return tuple(merged)


def plan_wav_seam_reconciliation_bands(
    implicated_seams: Iterable[float],
    *,
    context_seconds: float,
    frame_count: int,
    sample_rate: int,
) -> tuple[CanonicalWavReconciliationPlan, ...]:
    """Plan floor/ceil source-frame bands and merge frame-touching regions."""

    _require_exact_positive_integer(frame_count, "frame_count")
    _require_exact_positive_integer(sample_rate, "sample_rate")
    duration_seconds = frame_count / sample_rate
    float_bands = plan_seam_reconciliation_bands(
        implicated_seams,
        context_seconds=context_seconds,
        duration_seconds=duration_seconds,
    )
    raw_plans: list[CanonicalWavReconciliationPlan] = []
    for band in float_bands:
        start_frame = max(0, math.floor(band.start_seconds * sample_rate))
        end_frame = min(frame_count, math.ceil(band.end_seconds * sample_rate))
        if end_frame <= start_frame:
            raise ValueError("seam reconciliation frame band must have positive duration")
        raw_plans.append(
            CanonicalWavReconciliationPlan(
                start_frame=start_frame,
                end_frame=end_frame,
                band=SeamReconciliationBand(
                    start_seconds=start_frame / sample_rate,
                    end_seconds=end_frame / sample_rate,
                    implicated_seams=band.implicated_seams,
                ),
            )
        )

    merged: list[CanonicalWavReconciliationPlan] = []
    for plan in raw_plans:
        if merged and plan.start_frame <= merged[-1].end_frame:
            previous = merged[-1]
            end_frame = max(previous.end_frame, plan.end_frame)
            merged[-1] = CanonicalWavReconciliationPlan(
                start_frame=previous.start_frame,
                end_frame=end_frame,
                band=SeamReconciliationBand(
                    start_seconds=previous.start_frame / sample_rate,
                    end_seconds=end_frame / sample_rate,
                    implicated_seams=(previous.band.implicated_seams + plan.band.implicated_seams),
                ),
            )
        else:
            merged.append(plan)
    return tuple(merged)


def _candidate_identity(
    candidate: AbsoluteRawTranscriptSegment,
) -> tuple[int, int]:
    return (
        candidate.chunk_sequence_number,
        candidate.source_sequence_number,
    )


def _intersects_band(
    candidate: AbsoluteRawTranscriptSegment,
    band: SeamReconciliationBand,
) -> bool:
    return candidate.start_time < band.end_seconds and candidate.end_time > band.start_seconds


def _secondary_replaces_primary(
    primary: AbsoluteRawTranscriptSegment,
    secondary: AbsoluteRawTranscriptSegment,
) -> bool:
    overlap = _interval_overlap(primary, secondary)
    if overlap <= TIMESTAMP_COMPARISON_EPSILON_SECONDS:
        return False
    if primary.text.casefold() == secondary.text.casefold():
        return True
    return overlap > (TIMESTAMP_OVERLAP_TOLERANCE_SECONDS + TIMESTAMP_COMPARISON_EPSILON_SECONDS)


def merge_reconciled_chunk_segments(
    primary_results: Iterable[ChunkTranscriptionResult],
    *,
    conflict_error: AmbiguousSegmentOverlapError,
    seam_bands: Iterable[SeamReconciliationBand],
    secondary_results: Iterable[ChunkTranscriptionResult],
    duration_seconds: float,
) -> ReconciledChunkMerge:
    """Replace only captured seam-conflict participants, then strictly remerge."""

    _validate_duration(duration_seconds)
    captured_primary = tuple(primary_results)
    captured_secondary = tuple(secondary_results)
    captured_bands = tuple(seam_bands)
    participant_identities = {
        _candidate_identity(candidate)
        for conflict in conflict_error.conflicts
        for candidate in (conflict.left, conflict.right)
    }
    primary_candidates = _remove_overlapping_exact_duplicates(
        _absolute_candidates(captured_primary, duration_seconds)
    )
    conflict_participants = tuple(
        candidate
        for candidate in primary_candidates
        if _candidate_identity(candidate) in participant_identities
        and any(_intersects_band(candidate, band) for band in captured_bands)
    )
    mapped_participant_identities = {
        _candidate_identity(candidate) for candidate in conflict_participants
    }
    if mapped_participant_identities != participant_identities:
        raise ChunkMergeError("conflict participant mapping is incomplete")
    inserted = tuple(_absolute_candidates(captured_secondary, duration_seconds))
    removed_identities = participant_identities | {
        _candidate_identity(primary)
        for primary in primary_candidates
        if any(_secondary_replaces_primary(primary, secondary) for secondary in inserted)
    }
    removed = tuple(
        candidate
        for candidate in primary_candidates
        if _candidate_identity(candidate) in removed_identities
    )
    retained_primary = [
        candidate
        for candidate in primary_candidates
        if _candidate_identity(candidate) not in removed_identities
    ]
    segments = _merge_absolute_candidates(
        [*retained_primary, *inserted],
        seams=_window_seams((*captured_primary, *captured_secondary)),
    )
    return ReconciledChunkMerge(
        segments=segments,
        removed_primary_candidates=removed,
        inserted_secondary_candidates=inserted,
    )
