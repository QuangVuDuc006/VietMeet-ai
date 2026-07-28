from __future__ import annotations

from collections.abc import Callable, Sequence

import pytest

from vietmeet.evaluation.real_meeting.reference import (
    ScorableReference,
    assemble_meeting_reference,
    assign_overlap_roles,
)
from vietmeet.evaluation.real_meeting.schema import SegmentRecord


def _segment(
    segment_id: str,
    speaker_id: str,
    start_ms: int,
    end_ms: int,
    text: str,
    *,
    scorable: bool = True,
    uncertainty: str = "certain",
    non_speech_event: str | None = None,
) -> SegmentRecord:
    return SegmentRecord(
        segment_id=segment_id,
        excerpt_id="excerpt_001",
        meeting_id="meeting_001",
        speaker_id=speaker_id,
        start_ms=start_ms,
        end_ms=end_ms,
        verbatim_text=text,
        display_text=text,
        normalized_text=text.lower(),
        overlap_role="none",
        uncertainty=uncertainty,
        scorable=scorable,
        non_speech_event=non_speech_event,
        review_state="adjudicated",
    )


def test_assigns_deterministic_overlap_rank_by_start_duration_and_speaker() -> None:
    segments = (
        _segment("later_short", "speaker_b", 100, 300, "b"),
        _segment("earliest", "speaker_c", 90, 250, "c"),
        _segment("later_long", "speaker_a", 100, 400, "a"),
    )

    assigned = assign_overlap_roles(segments)
    by_id = {segment.segment_id: segment for segment in assigned}

    assert [segment.segment_id for segment in assigned] == [
        "earliest",
        "later_long",
        "later_short",
    ]
    assert by_id["earliest"].overlap_rank == 0
    assert by_id["earliest"].overlap_role == "primary"
    assert by_id["later_long"].overlap_rank == 1
    assert by_id["later_short"].overlap_rank == 2
    assert by_id["later_long"].overlap_group_id == by_id["earliest"].overlap_group_id


def test_non_overlapping_segments_have_no_overlap_metadata() -> None:
    assigned = assign_overlap_roles(
        (
            _segment("one", "speaker_a", 0, 100, "one"),
            _segment("two", "speaker_b", 100, 200, "two"),
        )
    )

    assert all(segment.overlap_role == "none" for segment in assigned)
    assert all(segment.overlap_group_id is None for segment in assigned)
    assert all(segment.overlap_rank is None for segment in assigned)


def test_same_speaker_overlap_is_rejected() -> None:
    segments = (
        _segment("one", "speaker_a", 0, 200, "one"),
        _segment("two", "speaker_a", 100, 300, "two"),
    )

    with pytest.raises(ValueError, match="same-speaker overlap"):
        assign_overlap_roles(segments)


def test_overlap_groups_do_not_cross_excerpt_scope() -> None:
    first = _segment("one", "speaker_a", 0, 200, "one")
    second = _segment("two", "speaker_b", 0, 200, "two")
    third = second.model_copy(
        update={"segment_id": "three", "excerpt_id": "excerpt_002", "speaker_id": "speaker_c"}
    )

    assigned = assign_overlap_roles((first, second, third))
    by_id = {segment.segment_id: segment for segment in assigned}

    assert by_id["one"].overlap_role == "primary"
    assert by_id["two"].overlap_role == "secondary"
    assert by_id["three"].overlap_role == "none"


@pytest.mark.parametrize("entrypoint", (assign_overlap_roles, assemble_meeting_reference))
@pytest.mark.parametrize(
    "scope_update",
    ({"meeting_id": "meeting_002"}, {"excerpt_id": "excerpt_002"}),
)
def test_public_reference_entrypoints_reject_global_segment_id_collisions(
    entrypoint: Callable[[Sequence[SegmentRecord]], object], scope_update: dict[str, str]
) -> None:
    private_id = "PRIVATE_COLLISION_ID"
    scorable = _segment(private_id, "speaker_a", 0, 100, "scorable speech")
    unknown = _segment(
        private_id,
        "speaker_b",
        200,
        300,
        "[UNK]",
        scorable=False,
        uncertainty="unscorable",
    ).model_copy(update=scope_update)

    with pytest.raises(ValueError, match="globally unique") as error:
        entrypoint((scorable, unknown))

    assert private_id not in str(error.value)


def test_reference_orders_same_meeting_excerpts_by_absolute_time_not_opaque_id() -> None:
    early = _segment("early", "speaker_a", 100, 200, "early").model_copy(
        update={"excerpt_id": "z_reverse_id"}
    )
    late = _segment("late", "speaker_a", 300, 400, "late").model_copy(
        update={"excerpt_id": "a_reverse_id"}
    )

    reference = assemble_meeting_reference((late, early))

    assert tuple(segment.segment_id for segment in reference.segments) == ("early", "late")
    assert reference.verbatim_text == "early late"


@pytest.mark.parametrize(
    ("text", "segment_changes"),
    (
        ("[UNK]", {"scorable": False, "uncertainty": "unscorable"}),
        ("[noise]", {"scorable": False, "non_speech_event": "noise"}),
    ),
)
def test_unscorable_and_non_speech_overlap_never_determine_primary(
    text: str, segment_changes: dict[str, object]
) -> None:
    excluded = _segment("excluded", "speaker_x", 0, 500, text).model_copy(update=segment_changes)
    primary = _segment("primary", "speaker_a", 100, 300, "keep primary")
    secondary = _segment("secondary", "speaker_b", 150, 250, "drop secondary")

    assigned = assign_overlap_roles((excluded, secondary, primary))
    by_id = {segment.segment_id: segment for segment in assigned}
    reference = assemble_meeting_reference(assigned)

    assert by_id["excluded"].overlap_role == "none"
    assert by_id["excluded"].overlap_rank is None
    assert by_id["primary"].overlap_role == "primary"
    assert by_id["primary"].overlap_rank == 0
    assert by_id["secondary"].overlap_role == "secondary"
    assert reference.verbatim_text == "keep primary"


def test_assembles_primary_stream_and_separates_unk_and_non_speech() -> None:
    speech = _segment("speech", "speaker_a", 0, 100, "Xin,")
    secondary = _segment("secondary", "speaker_b", 0, 100, "không lấy").model_copy(
        update={
            "overlap_role": "secondary",
            "overlap_group_id": "overlap_1",
            "overlap_rank": 1,
        }
    )
    speech = speech.model_copy(
        update={
            "overlap_role": "primary",
            "overlap_group_id": "overlap_1",
            "overlap_rank": 0,
        }
    )
    unknown = _segment(
        "unknown",
        "speaker_a",
        100,
        200,
        "[UNK]",
        scorable=False,
        uncertainty="unscorable",
    )
    noise = _segment(
        "noise",
        "speaker_a",
        200,
        300,
        "[noise]",
        scorable=False,
        non_speech_event="noise",
    )
    final = _segment("final", "speaker_a", 300, 400, "chào!")

    reference = assemble_meeting_reference((noise, final, secondary, unknown, speech))

    assert isinstance(reference, ScorableReference)
    assert tuple(segment.segment_id for segment in reference.segments) == ("speech", "final")
    assert tuple(segment.segment_id for segment in reference.unscorable_segments) == ("unknown",)
    assert tuple(segment.segment_id for segment in reference.non_speech_segments) == ("noise",)
    assert reference.verbatim_text == "Xin, chào!"
    assert reference.normalized_text == "xin chào"
    assert "unk" not in reference.normalized_text
    assert "không lấy" not in reference.verbatim_text


def test_normalizes_semantic_text_after_the_stream_is_concatenated() -> None:
    segments = (
        _segment("one", "speaker_a", 0, 100, "một"),
        _segment("two", "speaker_a", 100, 200, "trăm linh năm."),
    )

    reference = assemble_meeting_reference(segments)

    assert reference.normalized_text == "một trăm linh năm"
    assert reference.semantic_normalized_text == "105"


def test_explicit_unscorable_flag_never_becomes_a_wildcard() -> None:
    unknown = _segment(
        "unknown",
        "speaker_a",
        0,
        100,
        "anything at all",
        scorable=False,
        uncertainty="unscorable",
    )

    reference = assemble_meeting_reference((unknown,))

    assert reference.segments == ()
    assert reference.verbatim_text == ""
    assert reference.normalized_text == ""
    assert reference.semantic_normalized_text == ""
    assert reference.unscorable_segments == (unknown,)


def test_unk_remains_separate_even_if_non_speech_metadata_is_inconsistent() -> None:
    unknown = _segment(
        "unknown",
        "speaker_a",
        0,
        100,
        "[UNK]",
        scorable=False,
        uncertainty="unscorable",
        non_speech_event="unknown",
    )

    reference = assemble_meeting_reference((unknown,))

    assert reference.unscorable_segments == (unknown,)
    assert reference.non_speech_segments == ()
