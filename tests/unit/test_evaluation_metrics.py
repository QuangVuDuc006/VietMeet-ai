import pytest

from vietmeet.evaluation.metrics import (
    NormalizedTextPair,
    calculate_corpus_metrics,
    calculate_pair_metrics,
)


def pair(reference: str, hypothesis: str) -> NormalizedTextPair:
    return NormalizedTextPair(
        reference,
        hypothesis,
        reference,
        hypothesis,
        reference,
        hypothesis,
    )


def test_exact_match_has_zero_word_and_character_error() -> None:
    metrics = calculate_pair_metrics(pair("xin chào", "xin chào"))

    assert metrics.strict_words.error_rate == 0
    assert metrics.strict_characters.error_rate == 0


@pytest.mark.parametrize(
    ("reference", "hypothesis", "field"),
    [
        ("xin chào", "xin chào bạn", "insertions"),
        ("xin chào bạn", "xin chào", "deletions"),
        ("xin chào", "xin bạn", "substitutions"),
    ],
)
def test_word_insertions_deletions_and_substitutions_are_counted(
    reference: str,
    hypothesis: str,
    field: str,
) -> None:
    metrics = calculate_pair_metrics(pair(reference, hypothesis))

    assert getattr(metrics.strict_words, field) == 1


def test_empty_reference_and_hypothesis_behavior_is_defined() -> None:
    both_empty = calculate_pair_metrics(pair("", ""))
    insertion = calculate_pair_metrics(pair("", "xin"))
    deletion = calculate_pair_metrics(pair("xin", ""))

    assert both_empty.strict_words.error_rate == 0
    assert insertion.strict_words.insertions == 1
    assert insertion.strict_words.error_rate == 1
    assert deletion.strict_words.deletions == 1
    assert deletion.strict_words.error_rate == 1


def test_corpus_rate_uses_corpus_edit_counts_not_mean_sample_rate() -> None:
    pairs = [
        pair("a", "a extra"),
        pair("một hai ba bốn năm sáu bảy tám chín", "một hai ba bốn năm sáu bảy tám chín"),
    ]

    metrics = calculate_corpus_metrics(pairs)

    assert metrics.strict_words.insertions == 1
    assert metrics.strict_words.reference_units == 10
    assert metrics.strict_words.error_rate == pytest.approx(0.1)
    assert metrics.strict_words.error_rate != pytest.approx(0.5)


def test_strict_and_normalized_statistics_are_independent() -> None:
    value = NormalizedTextPair(
        "xin, chào",
        "xin chào",
        "xin chào",
        "xin chào",
        "xin chào",
        "xin chào",
    )

    metrics = calculate_pair_metrics(value)

    assert metrics.strict_words.error_rate > 0
    assert metrics.normalized_words.error_rate == 0


def test_semantic_normalized_statistics_are_additional() -> None:
    value = NormalizedTextPair(
        "chín mươi sáu",
        "96",
        "chín mươi sáu",
        "96",
        "96",
        "96",
    )

    metrics = calculate_pair_metrics(value)
    payload = metrics.as_dict()

    assert metrics.strict_words.error_rate > 0
    assert metrics.normalized_words.error_rate > 0
    assert metrics.semantic_normalized_words.error_rate == 0
    assert metrics.semantic_normalized_characters.error_rate == 0
    assert payload["semantic_normalized_wer"] == 0
    assert payload["semantic_normalized_cer"] == 0
