import math
from dataclasses import replace

import pytest

from vietmeet.evaluation.real_meeting.reference import ScorableReference
from vietmeet.evaluation.real_meeting.schema import SegmentRecord
from vietmeet.evaluation.real_meeting.scoring import (
    EntitySpanPair,
    aggregate_scores,
    score_entity_spans,
    score_meeting,
)


def _reference(meeting_id: str, text: str) -> ScorableReference:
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
    return ScorableReference(
        segments=(segment,),
        unscorable_segments=(),
        non_speech_segments=(),
        verbatim_text=text,
        normalized_text=text,
        semantic_normalized_text=text,
    )


def test_score_meeting_reports_exact_alignment_counts_and_empty_transcript() -> None:
    edited = score_meeting(_reference("edited", "alpha beta gamma"), "alpha delta")
    empty = score_meeting(_reference("empty", "xin chao"), "")

    assert (
        edited.normalized_words.substitutions,
        edited.normalized_words.deletions,
        edited.normalized_words.insertions,
        edited.normalized_words.hits,
    ) == (1, 1, 0, 1)
    assert empty.normalized_words.deletions == 2
    assert empty.empty_hypothesis is True


def test_normalized_empty_hypotheses_all_count_as_empty_transcripts() -> None:
    scores = tuple(
        score_meeting(_reference(f"empty_{index}", "xin chao"), hypothesis)
        for index, hypothesis in enumerate(("", " \n\t ", "...?!"))
    )

    assert all(score.empty_hypothesis for score in scores)
    assert aggregate_scores(scores, frozen_failures=0).error_analysis.empty_transcript_count == 3


def test_aggregate_uses_pooled_micro_and_separate_meeting_statistics() -> None:
    short = score_meeting(_reference("short", "a"), "a extra")
    medium = score_meeting(_reference("medium", "a b"), "a x")
    long = score_meeting(_reference("long", "a b c d"), "a b c x")

    summary = aggregate_scores((short, medium, long), frozen_failures=0)

    assert summary.headline_metrics is not None
    assert summary.headline_metrics.as_dict()["normalized_wer"] == pytest.approx(3 / 7)
    assert summary.meeting_macro.as_dict()["normalized_wer"] == pytest.approx(7 / 12)
    assert summary.meeting_median.as_dict()["normalized_wer"] == pytest.approx(0.5)
    assert summary.meeting_worst.as_dict()["normalized_wer"] == pytest.approx(1.0)
    assert (
        len(
            {
                summary.headline_metrics.normalized_wer,
                summary.meeting_macro.normalized_wer,
                summary.meeting_median.normalized_wer,
                summary.meeting_worst.normalized_wer,
            }
        )
        == 4
    )
    assert summary.normalized_words.reference_units == 7


def test_frozen_failure_nullifies_headlines_instead_of_scoring_successful_subset() -> None:
    score = score_meeting(_reference("successful", "a b"), "a b")

    summary = aggregate_scores((score,), frozen_failures=1)

    assert summary.headline_metrics is None


def test_error_analysis_reports_top_errors_and_repeated_inserted_sequences() -> None:
    first = score_meeting(_reference("first", "alpha beta gamma"), "alpha delta")
    second = score_meeting(_reference("second", "beta gamma"), "delta")
    hallucination = score_meeting(
        _reference("hallucination", "one two three"),
        "one echo two echo three",
    )

    analysis = aggregate_scores((first, second, hallucination), frozen_failures=0).error_analysis

    assert analysis.top_substitutions[0].reference == "beta"
    assert analysis.top_substitutions[0].hypothesis == "delta"
    assert analysis.top_substitutions[0].count == 2
    assert analysis.top_deletions[0].token == "gamma"
    assert analysis.top_deletions[0].count == 2
    assert analysis.repeated_hallucinated_sequences[0].tokens == ("echo",)
    assert analysis.repeated_hallucinated_sequences[0].count == 2


def test_entity_metrics_require_explicit_aligned_spans_and_leave_prf_unavailable() -> None:
    metrics = score_entity_spans(
        (
            EntitySpanPair("ha noi", "ha noi"),
            EntitySpanPair("viet meet", "viet meat"),
        )
    )

    assert metrics.token_accuracy == pytest.approx(0.75)
    assert metrics.span_exact_match == pytest.approx(0.5)
    assert metrics.precision.status == "not_available"
    assert metrics.recall.status == "not_available"
    assert metrics.f1.status == "not_available"
    assert (
        metrics.precision.reason
        == metrics.recall.reason
        == metrics.f1.reason
        == "hypothesis_entity_extractor_and_alias_lexicon_not_versioned"
    )


def test_entity_reference_span_must_contain_a_canonical_token() -> None:
    with pytest.raises(ValueError, match="reference entity span"):
        EntitySpanPair("...?!", "anything")


def test_entity_empty_hypothesis_is_a_deletion_and_empty_collection_is_perfect() -> None:
    deleted = score_entity_spans((EntitySpanPair("ha noi", ""),))
    empty = score_entity_spans(())

    assert deleted.token_accuracy == 0.0
    assert deleted.span_exact_match == 0.0
    assert deleted.reference_token_count == 2
    assert deleted.matched_token_count == 0
    assert empty.token_accuracy == 1.0
    assert empty.span_exact_match == 1.0
    assert empty.reference_token_count == empty.matched_token_count == 0
    assert empty.span_count == empty.exact_span_count == 0
    assert empty.precision.status == empty.recall.status == empty.f1.status == "not_available"


def test_scoring_rejects_invalid_inputs_and_duplicate_meeting_identities() -> None:
    score = score_meeting(_reference("duplicate", "a"), "a")

    with pytest.raises(ValueError, match="meeting identities must be unique"):
        aggregate_scores((score, score), frozen_failures=0)
    with pytest.raises(ValueError, match="frozen_failures"):
        aggregate_scores((score,), frozen_failures=-1)
    with pytest.raises(TypeError, match="hypothesis"):
        score_meeting(_reference("bad", "a"), math.nan)  # type: ignore[arg-type]


def test_meeting_score_requires_an_exact_boolean_empty_flag() -> None:
    score = score_meeting(_reference("bool_contract", "a"), "a")

    with pytest.raises(TypeError, match="empty_hypothesis"):
        replace(score, empty_hypothesis=1)


@pytest.mark.parametrize(
    "override",
    (
        {"substitution_events": [("a", "b")]},
        {"substitution_events": (["a", "b"],)},
        {"substitution_events": (("a",),)},
        {"substitution_events": (("a", "b", "c"),)},
        {"substitution_events": (("a", 1),)},
        {"deletion_events": ["a"]},
        {"deletion_events": (1,)},
        {"deletion_events": ("",)},
        {"insertion_sequences": [("a",)]},
        {"insertion_sequences": (["a"],)},
        {"insertion_sequences": ((),)},
        {"insertion_sequences": (("a", 1),)},
    ),
)
def test_meeting_score_rejects_mutable_or_malformed_nested_diagnostics(override) -> None:
    score = score_meeting(_reference("nested_contract", "a"), "a")

    with pytest.raises((TypeError, ValueError), match="MeetingScore diagnostics"):
        replace(score, **override)


def test_scored_meeting_diagnostics_are_canonical_immutable_tuples() -> None:
    score = score_meeting(_reference("canonical", "a b"), "a x extra")

    assert type(score.substitution_events) is tuple
    assert all(type(event) is tuple and len(event) == 2 for event in score.substitution_events)
    assert type(score.deletion_events) is tuple
    assert type(score.insertion_sequences) is tuple
    assert all(type(sequence) is tuple for sequence in score.insertion_sequences)
