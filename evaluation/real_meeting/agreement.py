"""Deterministic agreement metrics for independent meeting annotations."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from evaluation.metrics import NormalizedTextPair, calculate_pair_metrics
from evaluation.normalization import normalize_punctuation
from evaluation.real_meeting.schema import SegmentRecord

TEXT_REVIEW_THRESHOLD = 0.05
BOUNDARY_MEDIAN_REVIEW_THRESHOLD_MS = 250
BOUNDARY_P95_REVIEW_THRESHOLD_MS = 750


@dataclass(frozen=True, slots=True)
class AnnotationAgreement:
    """Complete comparison of two independently produced annotation streams.

    Precision treats ``left`` as the reference and ``right`` as the prediction.
    Symmetric text rates are arithmetic means of the two possible directions.
    """

    left_to_right_normalized_wer: float
    right_to_left_normalized_wer: float
    symmetric_normalized_wer: float
    left_to_right_normalized_cer: float
    right_to_left_normalized_cer: float
    symmetric_normalized_cer: float
    start_boundary_median_ms: float | None
    start_boundary_p95_ms: float | None
    end_boundary_median_ms: float | None
    end_boundary_p95_ms: float | None
    tag_precision: float
    tag_recall: float
    tag_f1: float
    overlap_mask_precision: float
    overlap_mask_recall: float
    overlap_mask_f1: float
    overlap_mask_iou: float
    matched_segment_count: int
    left_segment_count: int
    right_segment_count: int
    left_matching_coverage: float
    right_matching_coverage: float
    matching_coverage: float
    review_text_disagreement: bool
    review_boundary_median: bool
    review_boundary_p95: bool
    review_required: bool


@dataclass(frozen=True, slots=True)
class _IndexedSegment:
    index: int
    segment: SegmentRecord


@dataclass(frozen=True, slots=True)
class _MatchState:
    pairs: tuple[tuple[_IndexedSegment, _IndexedSegment], ...] = ()
    overlap_ms: int = 0
    boundary_error_ms: int = 0


def _scope(segment: SegmentRecord) -> tuple[str, str, str]:
    return segment.meeting_id, segment.excerpt_id, segment.speaker_id


def _segment_order(item: _IndexedSegment) -> tuple[int, int, str, str]:
    segment = item.segment
    return (
        segment.start_ms,
        segment.end_ms,
        segment.segment_id,
        segment.model_dump_json(),
    )


def _temporal_overlap_ms(left: SegmentRecord, right: SegmentRecord) -> int:
    return max(0, min(left.end_ms, right.end_ms) - max(left.start_ms, right.start_ms))


def _state_is_better(candidate: _MatchState, current: _MatchState) -> bool:
    candidate_score = (
        len(candidate.pairs),
        candidate.overlap_ms,
        -candidate.boundary_error_ms,
    )
    current_score = (
        len(current.pairs),
        current.overlap_ms,
        -current.boundary_error_ms,
    )
    if candidate_score != current_score:
        return candidate_score > current_score
    candidate_keys = tuple(
        (_segment_order(left), _segment_order(right)) for left, right in candidate.pairs
    )
    current_keys = tuple(
        (_segment_order(left), _segment_order(right)) for left, right in current.pairs
    )
    return candidate_keys < current_keys


def _best_state(candidates: Sequence[_MatchState]) -> _MatchState:
    best = candidates[0]
    for candidate in candidates[1:]:
        if _state_is_better(candidate, best):
            best = candidate
    return best


def _match_scope(
    left: Sequence[_IndexedSegment], right: Sequence[_IndexedSegment]
) -> tuple[tuple[_IndexedSegment, _IndexedSegment], ...]:
    ordered_left = tuple(sorted(left, key=_segment_order))
    ordered_right = tuple(sorted(right, key=_segment_order))
    rows = len(ordered_left) + 1
    columns = len(ordered_right) + 1
    table = [[_MatchState() for _ in range(columns)] for _ in range(rows)]

    for left_index in range(1, rows):
        for right_index in range(1, columns):
            candidates = [
                table[left_index - 1][right_index],
                table[left_index][right_index - 1],
            ]
            left_item = ordered_left[left_index - 1]
            right_item = ordered_right[right_index - 1]
            overlap_ms = _temporal_overlap_ms(left_item.segment, right_item.segment)
            if overlap_ms:
                previous = table[left_index - 1][right_index - 1]
                boundary_error_ms = abs(
                    left_item.segment.start_ms - right_item.segment.start_ms
                ) + abs(left_item.segment.end_ms - right_item.segment.end_ms)
                candidates.append(
                    _MatchState(
                        pairs=(*previous.pairs, (left_item, right_item)),
                        overlap_ms=previous.overlap_ms + overlap_ms,
                        boundary_error_ms=previous.boundary_error_ms + boundary_error_ms,
                    )
                )
            table[left_index][right_index] = _best_state(candidates)
    return table[-1][-1].pairs


def _match_segments(
    left: Sequence[SegmentRecord], right: Sequence[SegmentRecord]
) -> tuple[tuple[_IndexedSegment, _IndexedSegment], ...]:
    left_groups: dict[tuple[str, str, str], list[_IndexedSegment]] = defaultdict(list)
    right_groups: dict[tuple[str, str, str], list[_IndexedSegment]] = defaultdict(list)
    for index, segment in enumerate(left):
        left_groups[_scope(segment)].append(_IndexedSegment(index, segment))
    for index, segment in enumerate(right):
        right_groups[_scope(segment)].append(_IndexedSegment(index, segment))

    pairs: list[tuple[_IndexedSegment, _IndexedSegment]] = []
    for scope in sorted(left_groups.keys() & right_groups.keys()):
        pairs.extend(_match_scope(left_groups[scope], right_groups[scope]))
    return tuple(pairs)


def _scorable_normalized_text(segments: Sequence[SegmentRecord]) -> str:
    ordered = sorted(
        (segment for segment in segments if segment.is_scorable_speech),
        key=lambda segment: (
            segment.meeting_id,
            segment.excerpt_id,
            segment.start_ms,
            segment.end_ms,
            segment.speaker_id,
            segment.segment_id,
        ),
    )
    stream = " ".join(
        segment.verbatim_text.strip() for segment in ordered if segment.verbatim_text.strip()
    )
    return normalize_punctuation(stream)


def _directional_text_rates(reference: str, hypothesis: str) -> tuple[float, float]:
    pair = NormalizedTextPair(
        strict_reference=reference,
        strict_hypothesis=hypothesis,
        normalized_reference=reference,
        normalized_hypothesis=hypothesis,
        semantic_normalized_reference=reference,
        semantic_normalized_hypothesis=hypothesis,
    )
    metrics = calculate_pair_metrics(pair)
    return metrics.normalized_words.error_rate, metrics.normalized_characters.error_rate


def _percentile(values: Sequence[int], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower_index = math.floor(position)
    upper_index = math.ceil(position)
    lower = ordered[lower_index]
    upper = ordered[upper_index]
    return float(lower + (upper - lower) * (position - lower_index))


def _boundary_statistics(
    pairs: Sequence[tuple[_IndexedSegment, _IndexedSegment]],
) -> tuple[float | None, float | None, float | None, float | None]:
    start_errors = [abs(left.segment.start_ms - right.segment.start_ms) for left, right in pairs]
    end_errors = [abs(left.segment.end_ms - right.segment.end_ms) for left, right in pairs]
    return (
        float(statistics.median(start_errors)) if start_errors else None,
        _percentile(start_errors, 0.95),
        float(statistics.median(end_errors)) if end_errors else None,
        _percentile(end_errors, 0.95),
    )


def _set_rates(
    true_positive: int, reference_count: int, predicted_count: int
) -> tuple[float, float, float]:
    if reference_count == 0 and predicted_count == 0:
        return 1.0, 1.0, 1.0
    precision = true_positive / predicted_count if predicted_count else 0.0
    recall = true_positive / reference_count if reference_count else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def _tag_rates(
    left: Sequence[SegmentRecord],
    right: Sequence[SegmentRecord],
    pairs: Sequence[tuple[_IndexedSegment, _IndexedSegment]],
) -> tuple[float, float, float]:
    left_tag_count = sum(segment.non_speech_event is not None for segment in left)
    right_tag_count = sum(segment.non_speech_event is not None for segment in right)
    true_positive = sum(
        left_item.segment.non_speech_event is not None
        and left_item.segment.non_speech_event == right_item.segment.non_speech_event
        for left_item, right_item in pairs
    )
    return _set_rates(true_positive, left_tag_count, right_tag_count)


def _overlap_mask(segments: Sequence[SegmentRecord], frame_ms: int) -> set[tuple[str, str, int]]:
    grouped: dict[tuple[str, str], list[SegmentRecord]] = defaultdict(list)
    for segment in segments:
        if segment.is_scorable_speech:
            grouped[(segment.meeting_id, segment.excerpt_id)].append(segment)

    mask: set[tuple[str, str, int]] = set()
    for scope, scoped_segments in grouped.items():
        ordered = sorted(
            scoped_segments,
            key=lambda segment: (segment.start_ms, segment.end_ms, segment.segment_id),
        )
        for index, first in enumerate(ordered):
            for second in ordered[index + 1 :]:
                if second.start_ms >= first.end_ms:
                    break
                if first.speaker_id == second.speaker_id:
                    continue
                overlap_start = max(first.start_ms, second.start_ms)
                overlap_end = min(first.end_ms, second.end_ms)
                first_frame = overlap_start // frame_ms
                final_frame = (overlap_end + frame_ms - 1) // frame_ms
                mask.update((*scope, frame) for frame in range(first_frame, final_frame))
    return mask


def _overlap_rates(
    left: Sequence[SegmentRecord], right: Sequence[SegmentRecord], frame_ms: int
) -> tuple[float, float, float, float]:
    left_mask = _overlap_mask(left, frame_ms)
    right_mask = _overlap_mask(right, frame_ms)
    intersection_count = len(left_mask & right_mask)
    precision, recall, f1 = _set_rates(
        intersection_count,
        len(left_mask),
        len(right_mask),
    )
    union_count = len(left_mask | right_mask)
    iou = intersection_count / union_count if union_count else 1.0
    return precision, recall, f1, iou


def _coverage(matched_count: int, side_count: int, other_count: int) -> float:
    if side_count:
        return matched_count / side_count
    return 1.0 if other_count == 0 else 0.0


def _over_threshold(value: float | None, threshold: float) -> bool:
    return value is not None and value > threshold


def compare_annotations(
    left: Sequence[SegmentRecord],
    right: Sequence[SegmentRecord],
    frame_ms: int = 10,
) -> AnnotationAgreement:
    """Compare independent annotations without reading or retaining source files.

    Segment matching is one-to-one and monotonic within each
    ``(meeting_id, excerpt_id, speaker_id)`` stream. Only temporally overlapping
    intervals may match. Empty tag/mask sets agree perfectly only when both sides
    are empty; a one-sided empty set receives zero precision, recall, F1, and IoU.
    """

    if isinstance(frame_ms, bool) or not isinstance(frame_ms, int) or frame_ms <= 0:
        raise ValueError("frame_ms must be a positive integer")

    left_segments = tuple(left)
    right_segments = tuple(right)
    pairs = _match_segments(left_segments, right_segments)

    left_text = _scorable_normalized_text(left_segments)
    right_text = _scorable_normalized_text(right_segments)
    left_to_right_wer, left_to_right_cer = _directional_text_rates(left_text, right_text)
    right_to_left_wer, right_to_left_cer = _directional_text_rates(right_text, left_text)
    symmetric_wer = (left_to_right_wer + right_to_left_wer) / 2
    symmetric_cer = (left_to_right_cer + right_to_left_cer) / 2

    start_median, start_p95, end_median, end_p95 = _boundary_statistics(pairs)
    tag_precision, tag_recall, tag_f1 = _tag_rates(left_segments, right_segments, pairs)
    overlap_precision, overlap_recall, overlap_f1, overlap_iou = _overlap_rates(
        left_segments, right_segments, frame_ms
    )

    matched_count = len(pairs)
    left_coverage = _coverage(matched_count, len(left_segments), len(right_segments))
    right_coverage = _coverage(matched_count, len(right_segments), len(left_segments))
    matching_coverage = (left_coverage + right_coverage) / 2

    review_text = symmetric_wer > TEXT_REVIEW_THRESHOLD
    review_median = any(
        _over_threshold(value, BOUNDARY_MEDIAN_REVIEW_THRESHOLD_MS)
        for value in (start_median, end_median)
    )
    review_p95 = any(
        _over_threshold(value, BOUNDARY_P95_REVIEW_THRESHOLD_MS) for value in (start_p95, end_p95)
    )

    return AnnotationAgreement(
        left_to_right_normalized_wer=left_to_right_wer,
        right_to_left_normalized_wer=right_to_left_wer,
        symmetric_normalized_wer=symmetric_wer,
        left_to_right_normalized_cer=left_to_right_cer,
        right_to_left_normalized_cer=right_to_left_cer,
        symmetric_normalized_cer=symmetric_cer,
        start_boundary_median_ms=start_median,
        start_boundary_p95_ms=start_p95,
        end_boundary_median_ms=end_median,
        end_boundary_p95_ms=end_p95,
        tag_precision=tag_precision,
        tag_recall=tag_recall,
        tag_f1=tag_f1,
        overlap_mask_precision=overlap_precision,
        overlap_mask_recall=overlap_recall,
        overlap_mask_f1=overlap_f1,
        overlap_mask_iou=overlap_iou,
        matched_segment_count=matched_count,
        left_segment_count=len(left_segments),
        right_segment_count=len(right_segments),
        left_matching_coverage=left_coverage,
        right_matching_coverage=right_coverage,
        matching_coverage=matching_coverage,
        review_text_disagreement=review_text,
        review_boundary_median=review_median,
        review_boundary_p95=review_p95,
        review_required=review_text or review_median or review_p95,
    )
