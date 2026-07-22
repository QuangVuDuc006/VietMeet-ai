import pytest

from evaluation.real_meeting.reference import ScorableReference
from evaluation.real_meeting.schema import SegmentRecord
from evaluation.real_meeting.scoring import score_meeting
from evaluation.real_meeting.slices import (
    MeetingEvaluation,
    SlicePolicy,
    build_slice_reports,
)


def _evaluation(
    meeting_id: str,
    *,
    duration_ms: int = 600_000,
    labels: tuple[str, ...] = ("noisy",),
) -> MeetingEvaluation:
    text = "alpha beta"
    segment = SegmentRecord(
        segment_id=f"segment_{meeting_id}",
        excerpt_id=f"excerpt_{meeting_id}",
        meeting_id=meeting_id,
        speaker_id="speaker_001",
        start_ms=0,
        end_ms=1_000,
        verbatim_text=text,
        display_text=text,
        normalized_text=text,
        overlap_role="none",
        uncertainty="certain",
        scorable=True,
        review_state="adjudicated",
    )
    reference = ScorableReference(
        segments=(segment,),
        unscorable_segments=(),
        non_speech_segments=(),
        verbatim_text=text,
        normalized_text=text,
        semantic_normalized_text=text,
    )
    return MeetingEvaluation(
        meeting_id=meeting_id,
        duration_ms=duration_ms,
        score=score_meeting(reference, "alpha beta"),
        slice_memberships={"acoustic": labels},
    )


def test_multilabel_slices_do_not_double_count_overall_totals() -> None:
    meetings = (
        _evaluation("one", labels=("noisy", "reverb", "noisy")),
        _evaluation("two"),
        _evaluation("three"),
    )
    policy = SlicePolicy(required_categories=("acoustic",))

    reports = build_slice_reports(meetings, policy)
    by_key = {(report.category, report.label): report for report in reports}

    assert by_key[("__overall__", "__all__")].meeting_count == 3
    assert by_key[("__overall__", "__all__")].duration_ms == 1_800_000
    assert by_key[("acoustic", "noisy")].meeting_count == 3
    assert by_key[("acoustic", "noisy")].duration_ms == 1_800_000
    assert by_key[("acoustic", "reverb")].meeting_count == 1
    assert by_key[("acoustic", "reverb")].duration_ms == 600_000


def test_support_policy_marks_below_either_threshold_preliminary_at_strict_boundary() -> None:
    reports = build_slice_reports(
        (_evaluation("one"), _evaluation("two"), _evaluation("three")),
        SlicePolicy(required_categories=("acoustic",)),
    )
    by_key = {(report.category, report.label): report for report in reports}

    assert by_key[("acoustic", "noisy")].preliminary is False
    assert by_key[("acoustic", "noisy")].summary is not None
    assert by_key[("__overall__", "__all__")].preliminary is False
    assert (
        build_slice_reports(
            (_evaluation("one", duration_ms=1_800_000),),
            SlicePolicy(required_categories=("acoustic",)),
        )[0].preliminary
        is True
    )


@pytest.mark.parametrize(
    "override",
    (
        {"min_duration_ms": 1_799_999},
        {"min_duration_ms": 1_800_001},
        {"min_duration_ms": 1_800_000.0},
        {"min_meetings": 2},
        {"min_meetings": 4},
        {"min_meetings": 3.0},
    ),
)
def test_public_v1_policy_rejects_every_threshold_override(override) -> None:
    with pytest.raises(ValueError, match="real-meeting-slices-v1 thresholds"):
        SlicePolicy(**override)


def test_policy_can_suppress_low_support_slice_scores() -> None:
    reports = build_slice_reports(
        (_evaluation("one"),),
        SlicePolicy(required_categories=("acoustic",), low_support_action="suppress"),
    )

    assert all(report.preliminary for report in reports)
    assert all(report.summary is None for report in reports)


def test_slice_builder_rejects_missing_categories_invalid_durations_and_duplicates() -> None:
    valid = _evaluation("same")
    missing = MeetingEvaluation(
        meeting_id="missing",
        duration_ms=600_000,
        score=_evaluation("missing").score,
        slice_memberships={},
    )

    with pytest.raises(ValueError, match="meeting identities must be unique"):
        build_slice_reports((valid, valid), SlicePolicy(required_categories=("acoustic",)))
    with pytest.raises(ValueError, match="required slice category"):
        build_slice_reports((missing,), SlicePolicy(required_categories=("acoustic",)))
    with pytest.raises(ValueError, match="duration_ms"):
        MeetingEvaluation(
            meeting_id="bad_duration",
            duration_ms=0,
            score=_evaluation("bad_duration").score,
            slice_memberships={"acoustic": ("noisy",)},
        )
