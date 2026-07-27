"""Meeting-level accuracy scoring and synthetic-safe error diagnostics."""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import jiwer

from vietmeet.evaluation.metrics import EditStatistics
from vietmeet.evaluation.normalization import normalize_punctuation, normalize_semantic_numbers
from vietmeet.evaluation.real_meeting.reference import ScorableReference

METRIC_NAMES = (
    "normalized_wer",
    "normalized_cer",
    "semantic_normalized_wer",
    "semantic_normalized_cer",
)


@dataclass(frozen=True, slots=True)
class AccuracyRates:
    """The four canonical real-meeting headline metrics."""

    normalized_wer: float
    normalized_cer: float
    semantic_normalized_wer: float
    semantic_normalized_cer: float

    def as_dict(self) -> dict[str, float]:
        return {
            "normalized_wer": self.normalized_wer,
            "normalized_cer": self.normalized_cer,
            "semantic_normalized_wer": self.semantic_normalized_wer,
            "semantic_normalized_cer": self.semantic_normalized_cer,
        }


@dataclass(frozen=True, slots=True)
class SubstitutionCount:
    reference: str
    hypothesis: str
    count: int


@dataclass(frozen=True, slots=True)
class TokenCount:
    token: str
    count: int


@dataclass(frozen=True, slots=True)
class SequenceCount:
    tokens: tuple[str, ...]
    count: int


@dataclass(frozen=True, slots=True)
class ErrorAnalysis:
    top_substitutions: tuple[SubstitutionCount, ...]
    top_deletions: tuple[TokenCount, ...]
    repeated_hallucinated_sequences: tuple[SequenceCount, ...]
    empty_transcript_count: int


@dataclass(frozen=True, slots=True)
class MeetingScore:
    """One meeting's pooled counts plus events needed for later diagnostics."""

    meeting_id: str
    normalized_words: EditStatistics
    normalized_characters: EditStatistics
    semantic_normalized_words: EditStatistics
    semantic_normalized_characters: EditStatistics
    substitution_events: tuple[tuple[str, str], ...] = ()
    deletion_events: tuple[str, ...] = ()
    insertion_sequences: tuple[tuple[str, ...], ...] = ()
    empty_hypothesis: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.meeting_id, str) or not self.meeting_id:
            raise ValueError("meeting_id must be a non-empty string")
        for statistics_value in (
            self.normalized_words,
            self.normalized_characters,
            self.semantic_normalized_words,
            self.semantic_normalized_characters,
        ):
            _validate_edit_statistics(statistics_value)
        if type(self.empty_hypothesis) is not bool:
            raise TypeError("empty_hypothesis must be an exact boolean")
        _validate_meeting_diagnostics(
            self.substitution_events,
            self.deletion_events,
            self.insertion_sequences,
        )

    @property
    def rates(self) -> AccuracyRates:
        return AccuracyRates(
            normalized_wer=self.normalized_words.error_rate,
            normalized_cer=self.normalized_characters.error_rate,
            semantic_normalized_wer=self.semantic_normalized_words.error_rate,
            semantic_normalized_cer=self.semantic_normalized_characters.error_rate,
        )


@dataclass(frozen=True, slots=True)
class AccuracySummary:
    meeting_count: int
    frozen_failures: int
    headline_metrics: AccuracyRates | None
    meeting_macro: AccuracyRates | None
    meeting_median: AccuracyRates | None
    meeting_worst: AccuracyRates | None
    normalized_words: EditStatistics
    normalized_characters: EditStatistics
    semantic_normalized_words: EditStatistics
    semantic_normalized_characters: EditStatistics
    error_analysis: ErrorAnalysis


@dataclass(frozen=True, slots=True)
class UnavailableMetric:
    status: Literal["not_available"] = "not_available"
    reason: str = "hypothesis_entity_extractor_and_alias_lexicon_not_versioned"


@dataclass(frozen=True, slots=True)
class EntitySpanPair:
    """An explicitly aligned entity span; no extraction or alias matching is implied."""

    reference_span: str
    hypothesis_span: str

    def __post_init__(self) -> None:
        if not isinstance(self.reference_span, str) or not isinstance(self.hypothesis_span, str):
            raise TypeError("entity spans must be strings")
        if not normalize_punctuation(self.reference_span):
            raise ValueError("reference entity span must contain a canonical token")


@dataclass(frozen=True, slots=True)
class EntityMetrics:
    token_accuracy: float
    span_exact_match: float
    reference_token_count: int
    matched_token_count: int
    span_count: int
    exact_span_count: int
    precision: UnavailableMetric
    recall: UnavailableMetric
    f1: UnavailableMetric


def _validate_edit_statistics(value: EditStatistics) -> None:
    if not isinstance(value, EditStatistics):
        raise TypeError("edit statistics must use EditStatistics")
    for count in (value.hits, value.substitutions, value.deletions, value.insertions):
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("edit counts must be non-negative integers")


def _is_token(value: object) -> bool:
    return (
        type(value) is str and bool(value) and not any(character.isspace() for character in value)
    )


def _validate_meeting_diagnostics(
    substitutions: object,
    deletions: object,
    insertions: object,
) -> None:
    if type(substitutions) is not tuple:
        raise TypeError("MeetingScore diagnostics must use immutable tuples")
    if any(
        type(event) is not tuple or len(event) != 2 or not all(_is_token(token) for token in event)
        for event in substitutions
    ):
        raise ValueError("MeetingScore diagnostics contain a malformed substitution")
    if type(deletions) is not tuple:
        raise TypeError("MeetingScore diagnostics must use immutable tuples")
    if any(not _is_token(token) for token in deletions):
        raise ValueError("MeetingScore diagnostics contain a malformed deletion")
    if type(insertions) is not tuple:
        raise TypeError("MeetingScore diagnostics must use immutable tuples")
    if any(
        type(sequence) is not tuple
        or not sequence
        or not all(_is_token(token) for token in sequence)
        for sequence in insertions
    ):
        raise ValueError("MeetingScore diagnostics contain a malformed insertion sequence")


def _statistics_from_words(output: jiwer.WordOutput) -> EditStatistics:
    return EditStatistics(
        hits=output.hits,
        substitutions=output.substitutions,
        deletions=output.deletions,
        insertions=output.insertions,
    )


def _statistics_from_characters(output: jiwer.CharacterOutput) -> EditStatistics:
    return EditStatistics(
        hits=output.hits,
        substitutions=output.substitutions,
        deletions=output.deletions,
        insertions=output.insertions,
    )


def _meeting_id(reference: ScorableReference) -> str:
    segments = (
        *reference.segments,
        *reference.unscorable_segments,
        *reference.non_speech_segments,
    )
    meeting_ids = {segment.meeting_id for segment in segments}
    if len(meeting_ids) != 1:
        raise ValueError("a scorable reference must identify exactly one meeting")
    return meeting_ids.pop()


def _word_events(
    output: jiwer.WordOutput,
) -> tuple[tuple[tuple[str, str], ...], tuple[str, ...], tuple[tuple[str, ...], ...]]:
    substitutions: list[tuple[str, str]] = []
    deletions: list[str] = []
    insertions: list[tuple[str, ...]] = []
    reference_tokens = output.references[0]
    hypothesis_tokens = output.hypotheses[0]
    for chunk in output.alignments[0]:
        reference_chunk = reference_tokens[chunk.ref_start_idx : chunk.ref_end_idx]
        hypothesis_chunk = hypothesis_tokens[chunk.hyp_start_idx : chunk.hyp_end_idx]
        if chunk.type == "substitute":
            paired_count = min(len(reference_chunk), len(hypothesis_chunk))
            substitutions.extend(
                zip(
                    reference_chunk[:paired_count],
                    hypothesis_chunk[:paired_count],
                    strict=True,
                )
            )
            deletions.extend(reference_chunk[paired_count:])
            if hypothesis_chunk[paired_count:]:
                insertions.append(tuple(hypothesis_chunk[paired_count:]))
        elif chunk.type == "delete":
            deletions.extend(reference_chunk)
        elif chunk.type == "insert" and hypothesis_chunk:
            insertions.append(tuple(hypothesis_chunk))
    return tuple(substitutions), tuple(deletions), tuple(insertions)


def score_meeting(reference: ScorableReference, hypothesis: str) -> MeetingScore:
    """Score one meeting using public jiwer alignment primitives."""

    if not isinstance(reference, ScorableReference):
        raise TypeError("reference must be a ScorableReference")
    if not isinstance(hypothesis, str):
        raise TypeError("hypothesis must be a string")

    normalized_hypothesis = normalize_punctuation(hypothesis)
    semantic_hypothesis = normalize_semantic_numbers(hypothesis)
    normalized_words_output = jiwer.process_words(reference.normalized_text, normalized_hypothesis)
    normalized_characters_output = jiwer.process_characters(
        reference.normalized_text, normalized_hypothesis
    )
    semantic_words_output = jiwer.process_words(
        reference.semantic_normalized_text, semantic_hypothesis
    )
    semantic_characters_output = jiwer.process_characters(
        reference.semantic_normalized_text, semantic_hypothesis
    )
    substitutions, deletions, insertions = _word_events(normalized_words_output)
    return MeetingScore(
        meeting_id=_meeting_id(reference),
        normalized_words=_statistics_from_words(normalized_words_output),
        normalized_characters=_statistics_from_characters(normalized_characters_output),
        semantic_normalized_words=_statistics_from_words(semantic_words_output),
        semantic_normalized_characters=_statistics_from_characters(semantic_characters_output),
        substitution_events=substitutions,
        deletion_events=deletions,
        insertion_sequences=insertions,
        empty_hypothesis=normalized_hypothesis == "",
    )


def validate_meeting_scores(scores: Sequence[MeetingScore], *, allow_empty: bool) -> None:
    if isinstance(scores, (str, bytes)) or not isinstance(scores, Sequence):
        raise TypeError("scores must be a sequence of MeetingScore values")
    if not scores and not allow_empty:
        raise ValueError("at least one meeting score is required")
    meeting_ids: set[str] = set()
    for score in scores:
        if not isinstance(score, MeetingScore):
            raise TypeError("scores must contain MeetingScore values")
        if score.meeting_id in meeting_ids:
            raise ValueError("meeting identities must be unique")
        meeting_ids.add(score.meeting_id)


def pool_edit_statistics(values: Sequence[EditStatistics]) -> EditStatistics:
    for value in values:
        _validate_edit_statistics(value)
    return EditStatistics(
        hits=sum(value.hits for value in values),
        substitutions=sum(value.substitutions for value in values),
        deletions=sum(value.deletions for value in values),
        insertions=sum(value.insertions for value in values),
    )


def rates_from_counts(
    normalized_words: EditStatistics,
    normalized_characters: EditStatistics,
    semantic_normalized_words: EditStatistics,
    semantic_normalized_characters: EditStatistics,
) -> AccuracyRates:
    return AccuracyRates(
        normalized_wer=normalized_words.error_rate,
        normalized_cer=normalized_characters.error_rate,
        semantic_normalized_wer=semantic_normalized_words.error_rate,
        semantic_normalized_cer=semantic_normalized_characters.error_rate,
    )


def _statistic_rates(scores: Sequence[MeetingScore], function) -> AccuracyRates:
    dictionaries = [score.rates.as_dict() for score in scores]
    return AccuracyRates(
        **{
            metric_name: function([values[metric_name] for values in dictionaries])
            for metric_name in METRIC_NAMES
        }
    )


def _error_analysis(scores: Sequence[MeetingScore]) -> ErrorAnalysis:
    substitutions = Counter(event for score in scores for event in score.substitution_events)
    deletions = Counter(event for score in scores for event in score.deletion_events)
    insertions = Counter(event for score in scores for event in score.insertion_sequences)
    return ErrorAnalysis(
        top_substitutions=tuple(
            SubstitutionCount(reference, hypothesis, count)
            for (reference, hypothesis), count in sorted(
                substitutions.items(), key=lambda item: (-item[1], item[0])
            )
        ),
        top_deletions=tuple(
            TokenCount(token, count)
            for token, count in sorted(deletions.items(), key=lambda item: (-item[1], item[0]))
        ),
        repeated_hallucinated_sequences=tuple(
            SequenceCount(tokens, count)
            for tokens, count in sorted(insertions.items(), key=lambda item: (-item[1], item[0]))
            if count > 1
        ),
        empty_transcript_count=sum(score.empty_hypothesis for score in scores),
    )


def aggregate_scores(scores: Sequence[MeetingScore], *, frozen_failures: int) -> AccuracySummary:
    """Pool corpus counts while retaining separate meeting-level summaries."""

    if (
        isinstance(frozen_failures, bool)
        or not isinstance(frozen_failures, int)
        or frozen_failures < 0
    ):
        raise ValueError("frozen_failures must be a non-negative integer")
    validate_meeting_scores(scores, allow_empty=frozen_failures > 0)
    normalized_words = pool_edit_statistics([score.normalized_words for score in scores])
    normalized_characters = pool_edit_statistics([score.normalized_characters for score in scores])
    semantic_words = pool_edit_statistics([score.semantic_normalized_words for score in scores])
    semantic_characters = pool_edit_statistics(
        [score.semantic_normalized_characters for score in scores]
    )
    pooled_rates = rates_from_counts(
        normalized_words, normalized_characters, semantic_words, semantic_characters
    )
    macro = _statistic_rates(scores, statistics.fmean) if scores else None
    median = _statistic_rates(scores, statistics.median) if scores else None
    worst = _statistic_rates(scores, max) if scores else None
    return AccuracySummary(
        meeting_count=len(scores),
        frozen_failures=frozen_failures,
        headline_metrics=None if frozen_failures else pooled_rates,
        meeting_macro=macro,
        meeting_median=median,
        meeting_worst=worst,
        normalized_words=normalized_words,
        normalized_characters=normalized_characters,
        semantic_normalized_words=semantic_words,
        semantic_normalized_characters=semantic_characters,
        error_analysis=_error_analysis(scores),
    )


def score_entity_spans(pairs: Sequence[EntitySpanPair]) -> EntityMetrics:
    """Score caller-aligned entity spans without extracting or alias-matching entities."""

    if isinstance(pairs, (str, bytes)) or not isinstance(pairs, Sequence):
        raise TypeError("entity pairs must be a sequence")
    normalized_pairs: list[tuple[str, str]] = []
    for pair in pairs:
        if not isinstance(pair, EntitySpanPair):
            raise TypeError("entity pairs must contain EntitySpanPair values")
        normalized_pairs.append(
            (
                normalize_punctuation(pair.reference_span),
                normalize_punctuation(pair.hypothesis_span),
            )
        )
    if normalized_pairs:
        output = jiwer.process_words(
            [reference for reference, _ in normalized_pairs],
            [hypothesis for _, hypothesis in normalized_pairs],
        )
        reference_token_count = output.hits + output.substitutions + output.deletions
        matched_token_count = output.hits
    else:
        reference_token_count = 0
        matched_token_count = 0
    exact_span_count = sum(reference == hypothesis for reference, hypothesis in normalized_pairs)
    unavailable = UnavailableMetric()
    return EntityMetrics(
        token_accuracy=(
            matched_token_count / reference_token_count if reference_token_count else 1.0
        ),
        span_exact_match=(exact_span_count / len(normalized_pairs) if normalized_pairs else 1.0),
        reference_token_count=reference_token_count,
        matched_token_count=matched_token_count,
        span_count=len(normalized_pairs),
        exact_span_count=exact_span_count,
        precision=unavailable,
        recall=unavailable,
        f1=unavailable,
    )
