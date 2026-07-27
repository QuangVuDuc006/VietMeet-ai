import pytest

from vietmeet.evaluation.real_meeting.reference import ScorableReference
from vietmeet.evaluation.real_meeting.schema import SegmentRecord
from vietmeet.evaluation.real_meeting.scoring import score_meeting
from vietmeet.evaluation.real_meeting.slices import (
    DEFAULT_SLICE_CATEGORIES,
    MeetingEvaluation,
    SlicePolicy,
    build_slice_reports,
)

REQUIRED_CATEGORIES = (
    "domain",
    "capture_condition",
    "capture_facets",
    "speaker_count_bucket",
    "noise_level",
    "reverb_level",
    "overlap_level",
    "accent",
    "code_switch_level",
    "duration_bucket",
    "original_format",
)


def _memberships(*, capture_facets: tuple[str, ...] = ("distant",)) -> dict[str, tuple[str, ...]]:
    return {
        "domain": ("education",),
        "capture_condition": ("room_mic",),
        "capture_facets": capture_facets,
        "speaker_count_bucket": ("three_to_five",),
        "noise_level": ("moderate",),
        "reverb_level": ("low",),
        "overlap_level": ("medium",),
        "accent": ("northern",),
        "code_switch_level": ("low",),
        "duration_bucket": ("twenty_minutes",),
        "original_format": ("wav",),
    }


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
        slice_memberships=_memberships(capture_facets=labels),
    )


def _failed_evaluation(
    meeting_id: str,
    *,
    duration_ms: int = 600_000,
    labels: tuple[str, ...] = ("shared", "failed_only"),
) -> MeetingEvaluation:
    return MeetingEvaluation(
        meeting_id=meeting_id,
        duration_ms=duration_ms,
        score=None,
        slice_memberships=_memberships(capture_facets=labels),
    )


def test_failed_meetings_nullify_overall_and_affected_slice_headlines() -> None:
    reports = build_slice_reports(
        (
            _evaluation("successful", labels=("shared", "successful_only")),
            _failed_evaluation("failed"),
        ),
        SlicePolicy(),
    )
    by_key = {(report.category, report.label): report for report in reports}

    for key in (("__overall__", "__all__"), ("capture_facets", "shared")):
        report = by_key[key]
        assert report.meeting_count == 2
        assert report.duration_ms == 1_200_000
        assert report.summary is not None
        assert report.summary.frozen_failures == 1
        assert report.summary.headline_metrics is None

    failed_only = by_key[("capture_facets", "failed_only")]
    assert failed_only.meeting_count == 1
    assert failed_only.duration_ms == 600_000
    assert failed_only.summary is not None
    assert failed_only.summary.meeting_count == 0
    assert failed_only.summary.frozen_failures == 1
    assert failed_only.summary.headline_metrics is None

    successful_only = by_key[("capture_facets", "successful_only")]
    assert successful_only.summary is not None
    assert successful_only.summary.frozen_failures == 0
    assert successful_only.summary.headline_metrics is not None


def test_multilabel_slices_do_not_double_count_overall_totals() -> None:
    meetings = (
        _evaluation("one", labels=("noisy", "reverb")),
        _evaluation("two"),
        _evaluation("three"),
    )
    policy = SlicePolicy()

    reports = build_slice_reports(meetings, policy)
    report_identities = [(report.category, report.label) for report in reports]
    by_key = {(report.category, report.label): report for report in reports}

    assert len(report_identities) == len(set(report_identities))
    assert by_key[("__overall__", "__all__")].meeting_count == 3
    assert by_key[("__overall__", "__all__")].duration_ms == 1_800_000
    assert by_key[("capture_facets", "noisy")].meeting_count == 3
    assert by_key[("capture_facets", "noisy")].duration_ms == 1_800_000
    assert by_key[("capture_facets", "reverb")].meeting_count == 1
    assert by_key[("capture_facets", "reverb")].duration_ms == 600_000


def test_support_policy_marks_below_either_threshold_preliminary_at_strict_boundary() -> None:
    reports = build_slice_reports(
        (_evaluation("one"), _evaluation("two"), _evaluation("three")),
        SlicePolicy(),
    )
    by_key = {(report.category, report.label): report for report in reports}

    assert by_key[("capture_facets", "noisy")].preliminary is False
    assert by_key[("capture_facets", "noisy")].summary is not None
    assert by_key[("__overall__", "__all__")].preliminary is False
    assert (
        build_slice_reports(
            (_evaluation("one", duration_ms=1_800_000),),
            SlicePolicy(),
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
        SlicePolicy(low_support_action="suppress"),
    )

    assert all(report.preliminary for report in reports)
    assert all(report.summary is None for report in reports)


def test_slice_builder_rejects_invalid_durations_and_duplicate_meetings() -> None:
    valid = _evaluation("same")

    with pytest.raises(ValueError, match="meeting identities must be unique"):
        build_slice_reports((valid, valid), SlicePolicy())
    with pytest.raises(ValueError, match="duration_ms"):
        MeetingEvaluation(
            meeting_id="bad_duration",
            duration_ms=0,
            score=_evaluation("bad_duration").score,
            slice_memberships=_memberships(),
        )


def test_v1_freezes_exact_categories_and_rejects_unknown_or_missing_categories() -> None:
    assert DEFAULT_SLICE_CATEGORIES == REQUIRED_CATEGORIES
    with pytest.raises(ValueError, match="real-meeting-slices-v1 categories"):
        SlicePolicy(required_categories=REQUIRED_CATEGORIES[:-1])
    with pytest.raises(ValueError, match="real-meeting-slices-v1 categories"):
        SlicePolicy(required_categories=(*REQUIRED_CATEGORIES, "other"))

    missing_memberships = _memberships()
    missing_memberships.pop("domain")
    with pytest.raises(ValueError, match="slice categories"):
        MeetingEvaluation(
            meeting_id="missing",
            duration_ms=600_000,
            score=_evaluation("missing").score,
            slice_memberships=missing_memberships,
        )
    with pytest.raises(ValueError, match="slice categories"):
        MeetingEvaluation(
            meeting_id="reserved",
            duration_ms=600_000,
            score=_evaluation("reserved").score,
            slice_memberships={**_memberships(), "__overall__": ("unsafe",)},
        )


@pytest.mark.parametrize(
    "labels",
    (
        ("__all__",),
        ("duplicate", "duplicate"),
        ("../escape",),
        ("path/to",),
        ("path\\to",),
        ("=SUM(A1)",),
        ("+formula",),
        ("-formula",),
        ("@formula",),
        ("line\nbreak",),
        ("has space",),
        ("a" * 65,),
    ),
)
def test_slice_labels_are_bounded_unique_safe_tokens(labels) -> None:
    with pytest.raises(ValueError, match="slice labels"):
        MeetingEvaluation(
            meeting_id="unsafe",
            duration_ms=600_000,
            score=_evaluation("unsafe").score,
            slice_memberships=_memberships(capture_facets=labels),
        )
