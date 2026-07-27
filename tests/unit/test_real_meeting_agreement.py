from __future__ import annotations

import tracemalloc

import pytest

from vietmeet.evaluation.real_meeting import agreement as agreement_module
from vietmeet.evaluation.real_meeting.agreement import AnnotationAgreement, compare_annotations
from vietmeet.evaluation.real_meeting.schema import SegmentRecord


def _segment(
    segment_id: str,
    start_ms: int,
    end_ms: int,
    text: str = "xin chao",
    *,
    speaker_id: str = "speaker_a",
    excerpt_id: str = "excerpt_001",
    meeting_id: str = "meeting_001",
    overlap_role: str = "none",
    uncertainty: str = "certain",
    scorable: bool = True,
    non_speech_event: str | None = None,
) -> SegmentRecord:
    overlap_group_id = "overlap_001" if overlap_role != "none" else None
    overlap_rank = 0 if overlap_role == "primary" else 1 if overlap_role == "secondary" else None
    return SegmentRecord(
        segment_id=segment_id,
        excerpt_id=excerpt_id,
        meeting_id=meeting_id,
        speaker_id=speaker_id,
        start_ms=start_ms,
        end_ms=end_ms,
        verbatim_text=text,
        display_text=text,
        normalized_text=text.lower(),
        overlap_role=overlap_role,
        overlap_group_id=overlap_group_id,
        overlap_rank=overlap_rank,
        uncertainty=uncertainty,
        scorable=scorable,
        non_speech_event=non_speech_event,
        review_state="double_annotated",
    )


def test_identical_annotations_report_perfect_agreement() -> None:
    annotations = (
        _segment("one", 0, 1000, "Xin, chao!"),
        _segment("two", 1000, 2000, "Viet Nam"),
    )

    agreement = compare_annotations(annotations, tuple(reversed(annotations)))

    assert isinstance(agreement, AnnotationAgreement)
    assert agreement.left_to_right_normalized_wer == 0.0
    assert agreement.right_to_left_normalized_wer == 0.0
    assert agreement.symmetric_normalized_wer == 0.0
    assert agreement.left_to_right_normalized_cer == 0.0
    assert agreement.right_to_left_normalized_cer == 0.0
    assert agreement.symmetric_normalized_cer == 0.0
    assert agreement.start_boundary_median_ms == 0.0
    assert agreement.start_boundary_p95_ms == 0.0
    assert agreement.end_boundary_median_ms == 0.0
    assert agreement.end_boundary_p95_ms == 0.0
    assert agreement.tag_precision == 1.0
    assert agreement.tag_recall == 1.0
    assert agreement.tag_f1 == 1.0
    assert agreement.overlap_mask_precision == 1.0
    assert agreement.overlap_mask_recall == 1.0
    assert agreement.overlap_mask_f1 == 1.0
    assert agreement.overlap_mask_iou == 1.0
    assert agreement.matched_segment_count == 2
    assert agreement.left_matching_coverage == 1.0
    assert agreement.right_matching_coverage == 1.0
    assert agreement.matching_coverage == 1.0
    assert agreement.review_required is False


def test_insert_delete_disagreement_is_symmetric_and_does_not_shift_matches() -> None:
    left = (
        _segment("left_one", 0, 1000, "mot"),
        _segment("left_two", 2000, 3000, "hai"),
    )
    right = (
        _segment("right_one", 0, 1000, "mot"),
        _segment("insertion", 1000, 1500, "chen"),
        _segment("right_two", 2000, 3000, "hai"),
    )

    agreement = compare_annotations(left, right)

    assert agreement.matched_segment_count == 2
    assert agreement.left_matching_coverage == 1.0
    assert agreement.right_matching_coverage == pytest.approx(2 / 3)
    assert agreement.matching_coverage == pytest.approx(5 / 6)
    assert agreement.left_to_right_normalized_wer == pytest.approx(0.5)
    assert agreement.right_to_left_normalized_wer == pytest.approx(1 / 3)
    assert agreement.symmetric_normalized_wer == pytest.approx(5 / 12)
    assert agreement.start_boundary_median_ms == 0.0
    assert agreement.end_boundary_median_ms == 0.0


def test_text_agreement_excludes_unscorable_unknown_and_non_speech() -> None:
    left = (
        _segment("speech_left", 0, 1000, "giu lai"),
        _segment("unknown_left", 1000, 2000, "[UNK]", scorable=False, uncertainty="unscorable"),
        _segment(
            "noise_left",
            2000,
            3000,
            "[noise]",
            scorable=False,
            non_speech_event="noise",
        ),
    )
    right = (
        _segment("speech_right", 0, 1000, "giu lai"),
        _segment(
            "unknown_right",
            1000,
            2000,
            "completely different",
            scorable=False,
            uncertainty="unscorable",
        ),
        _segment(
            "noise_right",
            2000,
            3000,
            "also different",
            scorable=False,
            non_speech_event="noise",
        ),
    )

    agreement = compare_annotations(left, right)

    assert agreement.symmetric_normalized_wer == 0.0
    assert agreement.symmetric_normalized_cer == 0.0
    assert agreement.tag_f1 == 1.0


def test_matching_is_scoped_by_meeting_excerpt_and_speaker() -> None:
    left = (_segment("left", 0, 1000),)
    right = (
        _segment("wrong_speaker", 0, 1000, speaker_id="speaker_b"),
        _segment("wrong_excerpt", 0, 1000, excerpt_id="excerpt_002"),
        _segment("wrong_meeting", 0, 1000, meeting_id="meeting_002"),
    )

    agreement = compare_annotations(left, right)

    assert agreement.matched_segment_count == 0
    assert agreement.start_boundary_median_ms is None
    assert agreement.start_boundary_p95_ms is None
    assert agreement.end_boundary_median_ms is None
    assert agreement.end_boundary_p95_ms is None
    assert agreement.left_matching_coverage == 0.0
    assert agreement.right_matching_coverage == 0.0
    assert agreement.matching_coverage == 0.0


def test_identical_text_and_timing_with_different_speakers_requires_alignment_review() -> None:
    left = (_segment("left", 0, 1000, "same words", speaker_id="speaker_a"),)
    right = (_segment("right", 0, 1000, "same words", speaker_id="speaker_b"),)

    agreement = compare_annotations(left, right)

    assert agreement.symmetric_normalized_wer == 0.0
    assert agreement.symmetric_normalized_cer == 0.0
    assert agreement.matched_segment_count == 0
    assert agreement.matching_coverage == 0.0
    assert agreement.alignment_available is False
    assert agreement.review_alignment_unavailable is True
    assert agreement.review_text_disagreement is False
    assert agreement.review_boundary_median is False
    assert agreement.review_boundary_p95 is False
    assert agreement.review_required is True


def test_empty_annotations_have_available_alignment_without_review() -> None:
    agreement = compare_annotations((), ())

    assert agreement.alignment_available is True
    assert agreement.review_alignment_unavailable is False
    assert agreement.review_required is False


def test_matching_is_one_to_one_monotonic_and_input_order_independent() -> None:
    left = (
        _segment("left_first", 0, 1000),
        _segment("left_second", 1000, 2000),
    )
    right = (
        _segment("right_second", 1000, 2000),
        _segment("right_first", 0, 1000),
    )

    agreement = compare_annotations(left, right)

    assert agreement.matched_segment_count == 2
    assert agreement.start_boundary_median_ms == 0.0
    assert agreement.end_boundary_median_ms == 0.0


def test_equal_cost_match_ties_use_stable_segment_identity_not_input_index() -> None:
    left = (
        _segment(
            "left",
            0,
            1000,
            "[noise]",
            scorable=False,
            non_speech_event="noise",
        ),
    )
    noise = _segment(
        "a_noise",
        0,
        1000,
        "[noise]",
        scorable=False,
        non_speech_event="noise",
    )
    laugh = _segment(
        "b_laugh",
        0,
        1000,
        "[laugh]",
        scorable=False,
        non_speech_event="laugh",
    )

    forward = compare_annotations(left, (noise, laugh))
    reversed_input = compare_annotations(left, (laugh, noise))

    assert forward == reversed_input


def test_stable_matching_tie_ignores_fields_unrelated_to_alignment() -> None:
    original = _segment("stable", 0, 1000, "first text")
    unrelated_changes = original.model_copy(
        update={
            "verbatim_text": "other text",
            "display_text": "other display",
            "normalized_text": "other normalized",
            "pii_flag": True,
            "review_state": "adjudicated",
        }
    )

    assert agreement_module._stable_record_key(original) == agreement_module._stable_record_key(
        unrelated_changes
    )

    left = (
        _segment(
            "left",
            0,
            1000,
            "[noise]",
            scorable=False,
            non_speech_event="noise",
        ),
    )
    first_candidate = _segment(
        "a_noise",
        0,
        1000,
        "[noise]",
        scorable=False,
        non_speech_event="noise",
    )
    tied_candidate = _segment(
        "b_laugh",
        0,
        1000,
        "[laugh]",
        scorable=False,
        non_speech_event="laugh",
    )
    changed_candidate = first_candidate.model_copy(
        update={"display_text": "future metadata change", "pii_flag": True}
    )

    assert compare_annotations(left, (first_candidate, tied_candidate)) == compare_annotations(
        left, (changed_candidate, tied_candidate)
    )


def test_monotonic_matching_uses_bounded_scalar_dp_storage() -> None:
    segment_count = 400
    left = tuple(
        _segment(f"left_{index:04}", index * 20, index * 20 + 15, f"word {index}")
        for index in range(segment_count)
    )
    right = tuple(
        _segment(f"right_{index:04}", index * 20, index * 20 + 15, f"word {index}")
        for index in range(segment_count)
    )

    tracemalloc.start()
    try:
        agreement = compare_annotations(left, right)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert agreement.matched_segment_count == segment_count
    assert peak_bytes < 6 * 1024 * 1024


def test_unmatched_segments_never_contribute_boundary_errors() -> None:
    left = (
        _segment("matched_left", 0, 1000),
        _segment("unmatched_left", 5000, 6000),
    )
    right = (_segment("matched_right", 100, 1100),)

    agreement = compare_annotations(left, right)

    assert agreement.matched_segment_count == 1
    assert agreement.start_boundary_median_ms == 100.0
    assert agreement.start_boundary_p95_ms == 100.0
    assert agreement.end_boundary_median_ms == 100.0
    assert agreement.end_boundary_p95_ms == 100.0
    assert agreement.left_matching_coverage == 0.5
    assert agreement.right_matching_coverage == 1.0
    assert agreement.matching_coverage == 0.75


def test_tag_disagreement_counts_wrong_labels_as_false_positive_and_negative() -> None:
    left = (
        _segment(
            "left_noise",
            0,
            1000,
            "[noise]",
            scorable=False,
            non_speech_event="noise",
        ),
        _segment(
            "left_laugh",
            1000,
            2000,
            "[laugh]",
            scorable=False,
            non_speech_event="laugh",
        ),
    )
    right = (
        _segment(
            "right_noise",
            0,
            1000,
            "[noise]",
            scorable=False,
            non_speech_event="noise",
        ),
        _segment(
            "right_music",
            1000,
            2000,
            "[music]",
            scorable=False,
            non_speech_event="music",
        ),
    )

    agreement = compare_annotations(left, right)

    assert agreement.tag_precision == 0.5
    assert agreement.tag_recall == 0.5
    assert agreement.tag_f1 == 0.5


def test_unmatched_tags_count_against_precision_and_recall() -> None:
    left = (
        _segment(
            "left_matched",
            0,
            1000,
            "[noise]",
            scorable=False,
            non_speech_event="noise",
        ),
        _segment(
            "left_unmatched",
            3000,
            4000,
            "[laugh]",
            scorable=False,
            non_speech_event="laugh",
        ),
    )
    right = (
        _segment(
            "right_matched",
            0,
            1000,
            "[noise]",
            scorable=False,
            non_speech_event="noise",
        ),
        _segment(
            "right_unmatched",
            5000,
            6000,
            "[music]",
            scorable=False,
            non_speech_event="music",
        ),
    )

    agreement = compare_annotations(left, right)

    assert agreement.tag_precision == 0.5
    assert agreement.tag_recall == 0.5
    assert agreement.tag_f1 == 0.5


def test_overlap_masks_use_integer_frames_and_report_all_set_metrics() -> None:
    left = (
        _segment("left_a", 5, 25, speaker_id="speaker_a"),
        _segment("left_b", 5, 25, speaker_id="speaker_b"),
    )
    right = (
        _segment("right_a", 15, 35, speaker_id="speaker_a"),
        _segment("right_b", 15, 35, speaker_id="speaker_b"),
    )

    agreement = compare_annotations(left, right, frame_ms=10)

    assert agreement.overlap_mask_precision == pytest.approx(2 / 3)
    assert agreement.overlap_mask_recall == pytest.approx(2 / 3)
    assert agreement.overlap_mask_f1 == pytest.approx(2 / 3)
    assert agreement.overlap_mask_iou == 0.5


def test_mask_scopes_do_not_alias_equal_frame_numbers() -> None:
    left = (
        _segment("left_a", 0, 100, speaker_id="speaker_a"),
        _segment("left_b", 0, 100, speaker_id="speaker_b"),
    )
    right = (
        _segment(
            "right_a",
            0,
            100,
            speaker_id="speaker_a",
            excerpt_id="excerpt_002",
        ),
        _segment(
            "right_b",
            0,
            100,
            speaker_id="speaker_b",
            excerpt_id="excerpt_002",
        ),
    )

    agreement = compare_annotations(left, right, frame_ms=10)

    assert agreement.overlap_mask_precision == 0.0
    assert agreement.overlap_mask_recall == 0.0
    assert agreement.overlap_mask_f1 == 0.0
    assert agreement.overlap_mask_iou == 0.0


def test_adjacent_cross_speaker_segments_do_not_create_quantization_overlap() -> None:
    left = (
        _segment("speaker_a", 5, 15, speaker_id="speaker_a"),
        _segment("speaker_b", 15, 25, speaker_id="speaker_b"),
    )

    agreement = compare_annotations(left, (), frame_ms=10)

    assert agreement.overlap_mask_precision == 1.0
    assert agreement.overlap_mask_recall == 1.0
    assert agreement.overlap_mask_f1 == 1.0
    assert agreement.overlap_mask_iou == 1.0


def test_zero_denominator_convention_is_perfect_only_when_both_sets_are_empty() -> None:
    neither = compare_annotations((), ())
    right_only_tag = compare_annotations(
        (),
        (
            _segment(
                "right_tag",
                0,
                100,
                "[noise]",
                scorable=False,
                non_speech_event="noise",
            ),
        ),
    )
    left_only_overlap = compare_annotations(
        (
            _segment("left_overlap_a", 0, 100, speaker_id="speaker_a"),
            _segment("left_overlap_b", 0, 100, speaker_id="speaker_b"),
        ),
        (),
    )

    assert (neither.tag_precision, neither.tag_recall, neither.tag_f1) == (1.0, 1.0, 1.0)
    assert (
        neither.overlap_mask_precision,
        neither.overlap_mask_recall,
        neither.overlap_mask_f1,
        neither.overlap_mask_iou,
    ) == (1.0, 1.0, 1.0, 1.0)
    assert (
        right_only_tag.tag_precision,
        right_only_tag.tag_recall,
        right_only_tag.tag_f1,
    ) == (0.0, 0.0, 0.0)
    assert (
        left_only_overlap.overlap_mask_precision,
        left_only_overlap.overlap_mask_recall,
        left_only_overlap.overlap_mask_f1,
        left_only_overlap.overlap_mask_iou,
    ) == (0.0, 0.0, 0.0, 0.0)
    assert neither.matched_segment_count == 0
    assert neither.matching_coverage == 1.0


def test_text_metrics_are_bidirectional_and_symmetric_means_are_arithmetic() -> None:
    left = (_segment("left", 0, 1000, "a b"),)
    right = (_segment("right", 0, 1000, "a b c"),)

    agreement = compare_annotations(left, right)

    assert agreement.left_to_right_normalized_wer == 0.5
    assert agreement.right_to_left_normalized_wer == pytest.approx(1 / 3)
    assert agreement.symmetric_normalized_wer == pytest.approx(5 / 12)
    assert agreement.symmetric_normalized_wer == pytest.approx(
        (agreement.left_to_right_normalized_wer + agreement.right_to_left_normalized_wer) / 2
    )
    assert agreement.symmetric_normalized_cer == pytest.approx(
        (agreement.left_to_right_normalized_cer + agreement.right_to_left_normalized_cer) / 2
    )


@pytest.mark.parametrize("word_count", (20, 40))
def test_exact_five_percent_text_disagreement_does_not_trigger_review(word_count: int) -> None:
    left_words = [f"w{index}" for index in range(word_count)]
    right_words = left_words.copy()
    right_words[-1] = "replacement"

    agreement = compare_annotations(
        (_segment("left", 0, 2000, " ".join(left_words)),),
        (_segment("right", 0, 2000, " ".join(right_words)),),
    )

    assert agreement.symmetric_normalized_wer == pytest.approx(0.05 if word_count == 20 else 0.025)
    assert agreement.review_text_disagreement is False


def test_text_disagreement_just_over_five_percent_triggers_review() -> None:
    left_words = [f"w{index}" for index in range(19)]
    right_words = left_words.copy()
    right_words[-1] = "replacement"

    agreement = compare_annotations(
        (_segment("left", 0, 2000, " ".join(left_words)),),
        (_segment("right", 0, 2000, " ".join(right_words)),),
    )

    assert agreement.symmetric_normalized_wer == pytest.approx(1 / 19)
    assert agreement.review_text_disagreement is True
    assert agreement.review_required is True


@pytest.mark.parametrize(
    ("offset_ms", "median_trigger", "p95_trigger"),
    ((250, False, False), (251, True, False), (750, True, False), (751, True, True)),
)
def test_boundary_review_triggers_are_strictly_over_frozen_thresholds(
    offset_ms: int, median_trigger: bool, p95_trigger: bool
) -> None:
    agreement = compare_annotations(
        (_segment("left", 0, 3000),),
        (_segment("right", offset_ms, 3000 + offset_ms),),
    )

    assert agreement.start_boundary_median_ms == float(offset_ms)
    assert agreement.start_boundary_p95_ms == float(offset_ms)
    assert agreement.end_boundary_median_ms == float(offset_ms)
    assert agreement.end_boundary_p95_ms == float(offset_ms)
    assert agreement.review_boundary_median is median_trigger
    assert agreement.review_boundary_p95 is p95_trigger
    assert agreement.review_required is (median_trigger or p95_trigger)


@pytest.mark.parametrize("frame_ms", (0, -1, True, 1.5))
def test_frame_size_must_be_a_positive_integer(frame_ms: object) -> None:
    with pytest.raises(ValueError, match="frame_ms must be a positive integer"):
        compare_annotations((), (), frame_ms=frame_ms)  # type: ignore[arg-type]
