import unicodedata

import pytest

from vietmeet.evaluation.normalization import (
    normalize_punctuation,
    normalize_semantic_numbers,
    normalize_strict,
)


def test_strict_normalization_produces_unicode_nfc() -> None:
    decomposed = "A\u0302\u0301n trưa"

    result = normalize_strict(decomposed)

    assert result == "ấn trưa"
    assert unicodedata.is_normalized("NFC", result)


def test_vietnamese_diacritics_are_preserved() -> None:
    assert normalize_strict("ĐẮK LẮK, tiếng Việt") == "đắk lắk, tiếng việt"


def test_whitespace_is_trimmed_and_collapsed() -> None:
    assert normalize_strict("  Xin\n\tchào\u2003mọi người  ") == "xin chào mọi người"


def test_strict_mode_retains_punctuation() -> None:
    assert normalize_strict("Xin-chào, Việt Nam!") == "xin-chào, việt nam!"


def test_normalized_mode_removes_unicode_punctuation_as_separators() -> None:
    assert normalize_punctuation("“Xin-chào, Việt Nam…”") == "xin chào việt nam"


def test_normalized_mode_does_not_rewrite_symbols_or_acronyms() -> None:
    assert normalize_punctuation("API C++") == "api c++"


def test_empty_text_stays_empty() -> None:
    assert normalize_strict(" \n ") == ""
    assert normalize_punctuation("…?!") == ""
    assert normalize_semantic_numbers("…?!") == ""


@pytest.mark.parametrize(
    ("number_words", "expected"),
    [
        ("chín mươi sáu, chín mươi bảy", "96 97"),
        ("chín mươi, chín mươi mốt", "90 91"),
        ("một trăm linh năm", "105"),
        ("hai nghìn không trăm hai mươi bốn", "2024"),
    ],
)
def test_semantic_normalization_converts_vietnamese_cardinals(
    number_words: str,
    expected: str,
) -> None:
    assert normalize_semantic_numbers(number_words) == expected


@pytest.mark.parametrize(
    ("number_words", "expected"),
    [
        ("chín mươi chín mươi mốt", "90 91"),
        ("tám mươi chín mươi", "80 90"),
        ("một trăm hai trăm linh năm", "100 205"),
    ],
)
def test_adjacent_cardinal_phrases_are_segmented(
    number_words: str,
    expected: str,
) -> None:
    assert normalize_semantic_numbers(number_words) == expected


def test_composed_cardinal_before_thousands_is_not_split() -> None:
    assert normalize_semantic_numbers("chín mươi chín nghìn") == "99000"


def test_digits_and_vietnamese_number_words_are_semantically_equivalent() -> None:
    digits = normalize_semantic_numbers("96, 97")
    number_words = normalize_semantic_numbers("chín mươi sáu, chín mươi bảy")

    assert digits == number_words == "96 97"


def test_semantic_normalization_handles_punctuation_around_digits() -> None:
    assert normalize_semantic_numbers("(96), [97]!") == "96 97"


def test_semantic_normalization_leaves_ordinary_vietnamese_text_unchanged() -> None:
    text = "Một người có năm kinh nghiệm và ba mẹ đang ở Huế."

    assert normalize_semantic_numbers(text) == normalize_punctuation(text)


@pytest.mark.parametrize(
    "text",
    [
        "một trăm linh",
        "hai mươi linh năm",
        "hai nghìn nghìn",
        "một hai ba",
    ],
)
def test_malformed_or_ambiguous_number_phrases_remain_unchanged(text: str) -> None:
    assert normalize_semantic_numbers(text) == normalize_punctuation(text)
