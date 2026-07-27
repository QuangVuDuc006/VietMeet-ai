"""Deterministic agreement metrics for independent meeting annotations."""

from __future__ import annotations

import math
import statistics
from array import array
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from vietmeet.evaluation.metrics import NormalizedTextPair, calculate_pair_metrics
from vietmeet.evaluation.normalization import normalize_punctuation
from vietmeet.evaluation.real_meeting.schema import SegmentRecord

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
    alignment_available: bool
    review_text_disagreement: bool
    review_boundary_median: bool
    review_boundary_p95: bool
    review_alignment_unavailable: bool
    review_required: bool


_SKIP_LEFT = 1
_SKIP_RIGHT = 2
_MATCH = 3


def _scope(segment: SegmentRecord) -> tuple[str, str, str]:
    return segment.meeting_id, segment.excerpt_id, segment.speaker_id


def _stable_record_key(segment: SegmentRecord) -> tuple[str, str, str, int, int, str]:
    """Return only fields that define matching scope, order, and identity."""

    return (
        segment.meeting_id,
        segment.excerpt_id,
        segment.speaker_id,
        segment.start_ms,
        segment.end_ms,
        segment.segment_id,
    )


def _temporal_overlap_ms(left: SegmentRecord, right: SegmentRecord) -> int:
    return max(0, min(left.end_ms, right.end_ms) - max(left.start_ms, right.start_ms))


def _score_is_better(
    candidate_matches: int,
    candidate_overlap_ms: int,
    candidate_boundary_error_ms: int,
    current_matches: int,
    current_overlap_ms: int,
    current_boundary_error_ms: int,
) -> bool:
    if candidate_matches != current_matches:
        return candidate_matches > current_matches
    if candidate_overlap_ms != current_overlap_ms:
        return candidate_overlap_ms > current_overlap_ms
    return candidate_boundary_error_ms < current_boundary_error_ms


def _match_scope(
    left: Sequence[SegmentRecord], right: Sequence[SegmentRecord]
) -> tuple[tuple[SegmentRecord, SegmentRecord], ...]:
    ordered_left = tuple(sorted(left, key=_stable_record_key))
    ordered_right = tuple(sorted(right, key=_stable_record_key))
    rows = len(ordered_left) + 1
    columns = len(ordered_right) + 1
    cell_count = rows * columns
    match_counts = array("I", [0]) * cell_count
    overlap_totals = array("Q", [0]) * cell_count
    boundary_error_totals = array("Q", [0]) * cell_count
    actions = bytearray(cell_count)

    for left_index in range(1, rows):
        actions[left_index * columns] = _SKIP_LEFT
    for right_index in range(1, columns):
        actions[right_index] = _SKIP_RIGHT

    for left_index in range(1, rows):
        for right_index in range(1, columns):
            cell = left_index * columns + right_index
            skip_left_cell = cell - columns
            skip_right_cell = cell - 1
            best_matches = match_counts[skip_left_cell]
            best_overlap_ms = overlap_totals[skip_left_cell]
            best_boundary_error_ms = boundary_error_totals[skip_left_cell]
            best_action = _SKIP_LEFT

            # Strict replacement freezes exact-tie precedence as skip-left,
            # then skip-right, then match after stable input ordering.
            if _score_is_better(
                match_counts[skip_right_cell],
                overlap_totals[skip_right_cell],
                boundary_error_totals[skip_right_cell],
                best_matches,
                best_overlap_ms,
                best_boundary_error_ms,
            ):
                best_matches = match_counts[skip_right_cell]
                best_overlap_ms = overlap_totals[skip_right_cell]
                best_boundary_error_ms = boundary_error_totals[skip_right_cell]
                best_action = _SKIP_RIGHT

            left_segment = ordered_left[left_index - 1]
            right_segment = ordered_right[right_index - 1]
            overlap_ms = _temporal_overlap_ms(left_segment, right_segment)
            if overlap_ms:
                diagonal_cell = skip_left_cell - 1
                candidate_matches = match_counts[diagonal_cell] + 1
                candidate_overlap_ms = overlap_totals[diagonal_cell] + overlap_ms
                candidate_boundary_error_ms = (
                    boundary_error_totals[diagonal_cell]
                    + abs(left_segment.start_ms - right_segment.start_ms)
                    + abs(left_segment.end_ms - right_segment.end_ms)
                )
                if _score_is_better(
                    candidate_matches,
                    candidate_overlap_ms,
                    candidate_boundary_error_ms,
                    best_matches,
                    best_overlap_ms,
                    best_boundary_error_ms,
                ):
                    best_matches = candidate_matches
                    best_overlap_ms = candidate_overlap_ms
                    best_boundary_error_ms = candidate_boundary_error_ms
                    best_action = _MATCH

            match_counts[cell] = best_matches
            overlap_totals[cell] = best_overlap_ms
            boundary_error_totals[cell] = best_boundary_error_ms
            actions[cell] = best_action

    pairs: list[tuple[SegmentRecord, SegmentRecord]] = []
    left_index = len(ordered_left)
    right_index = len(ordered_right)
    while left_index or right_index:
        action = actions[left_index * columns + right_index]
        if action == _MATCH:
            pairs.append((ordered_left[left_index - 1], ordered_right[right_index - 1]))
            left_index -= 1
            right_index -= 1
        elif action == _SKIP_LEFT:
            left_index -= 1
        elif action == _SKIP_RIGHT:
            right_index -= 1
        else:  # pragma: no cover - only the initialized origin has no action
            raise RuntimeError("invalid annotation matching backpointer")
    pairs.reverse()
    return tuple(pairs)


def _match_segments(
    left: Sequence[SegmentRecord], right: Sequence[SegmentRecord]
) -> tuple[tuple[SegmentRecord, SegmentRecord], ...]:
    left_groups: dict[tuple[str, str, str], list[SegmentRecord]] = defaultdict(list)
    right_groups: dict[tuple[str, str, str], list[SegmentRecord]] = defaultdict(list)
    for segment in left:
        left_groups[_scope(segment)].append(segment)
    for segment in right:
        right_groups[_scope(segment)].append(segment)

    pairs: list[tuple[SegmentRecord, SegmentRecord]] = []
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
    pairs: Sequence[tuple[SegmentRecord, SegmentRecord]],
) -> tuple[float | None, float | None, float | None, float | None]:
    start_errors = [abs(left.start_ms - right.start_ms) for left, right in pairs]
    end_errors = [abs(left.end_ms - right.end_ms) for left, right in pairs]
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
    pairs: Sequence[tuple[SegmentRecord, SegmentRecord]],
) -> tuple[float, float, float]:
    left_tag_count = sum(segment.non_speech_event is not None for segment in left)
    right_tag_count = sum(segment.non_speech_event is not None for segment in right)
    true_positive = sum(
        left_segment.non_speech_event is not None
        and left_segment.non_speech_event == right_segment.non_speech_event
        for left_segment, right_segment in pairs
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
    alignment_available = matched_count > 0 or not left_segments and not right_segments

    review_text = symmetric_wer > TEXT_REVIEW_THRESHOLD
    review_median = any(
        _over_threshold(value, BOUNDARY_MEDIAN_REVIEW_THRESHOLD_MS)
        for value in (start_median, end_median)
    )
    review_p95 = any(
        _over_threshold(value, BOUNDARY_P95_REVIEW_THRESHOLD_MS) for value in (start_p95, end_p95)
    )
    review_alignment = not alignment_available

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
        alignment_available=alignment_available,
        review_text_disagreement=review_text,
        review_boundary_median=review_median,
        review_boundary_p95=review_p95,
        review_alignment_unavailable=review_alignment,
        review_required=review_text or review_median or review_p95 or review_alignment,
    )
