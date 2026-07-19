import re
import unicodedata

WHITESPACE = re.compile(r"\s+")

CARDINAL_DIGITS = {
    "không": 0,
    "một": 1,
    "hai": 2,
    "ba": 3,
    "bốn": 4,
    "năm": 5,
    "sáu": 6,
    "bảy": 7,
    "tám": 8,
    "chín": 9,
}
TENS_UNITS = {
    **{word: value for word, value in CARDINAL_DIGITS.items() if value > 0},
    "mốt": 1,
    "tư": 4,
    "lăm": 5,
}
CARDINAL_SCALES = {
    "nghìn": 1_000,
    "ngàn": 1_000,
    "triệu": 1_000_000,
    "tỷ": 1_000_000_000,
}
CARDINAL_CONNECTORS = frozenset({"linh", "lẻ"})
NUMERIC_VOCABULARY = frozenset(
    {*CARDINAL_DIGITS, *TENS_UNITS, *CARDINAL_SCALES, *CARDINAL_CONNECTORS, "mười", "mươi", "trăm"}
)
INVALID_NUMERIC_FOLLOWERS = frozenset(
    {*CARDINAL_SCALES, *CARDINAL_CONNECTORS, "mốt", "lăm", "mươi", "trăm"}
)


def normalize_strict(text: str) -> str:
    """Apply only case, Unicode NFC, and whitespace normalization."""

    normalized = unicodedata.normalize("NFC", text).lower()
    return WHITESPACE.sub(" ", normalized).strip()


def normalize_punctuation(text: str) -> str:
    """Apply strict normalization and replace Unicode punctuation with separators."""

    strict = normalize_strict(text)
    without_punctuation = "".join(
        " " if unicodedata.category(character).startswith("P") else character
        for character in strict
    )
    return normalize_strict(without_punctuation)


def _starts_tens_or_hundreds(tokens: list[str], start: int) -> bool:
    return (
        start + 1 < len(tokens)
        and tokens[start] in CARDINAL_DIGITS
        and tokens[start + 1] in {"mươi", "trăm"}
    )


def _parse_tens(tokens: list[str], start: int) -> tuple[int, int] | None:
    word = tokens[start]
    if word == "mười":
        value = 10
        end = start + 1
        if (
            end < len(tokens)
            and tokens[end] in TENS_UNITS
            and not _starts_tens_or_hundreds(tokens, end)
        ):
            value += TENS_UNITS[tokens[end]]
            end += 1
        return value, end

    leading_digit = CARDINAL_DIGITS.get(word)
    if (
        leading_digit is None
        or leading_digit < 2
        or start + 1 >= len(tokens)
        or tokens[start + 1] != "mươi"
    ):
        return None

    value = leading_digit * 10
    end = start + 2
    if (
        end < len(tokens)
        and tokens[end] in TENS_UNITS
        and not _starts_tens_or_hundreds(tokens, end)
    ):
        value += TENS_UNITS[tokens[end]]
        end += 1
    return value, end


def _parse_sub_thousand(
    tokens: list[str],
    start: int,
    *,
    allow_single: bool,
    allow_zero_hundred: bool,
) -> tuple[int, int, bool] | None:
    leading_digit = CARDINAL_DIGITS.get(tokens[start])
    has_hundred = start + 1 < len(tokens) and tokens[start + 1] == "trăm"
    if leading_digit is not None and has_hundred and (leading_digit > 0 or allow_zero_hundred):
        value = leading_digit * 100
        end = start + 2
        if end < len(tokens) and tokens[end] in CARDINAL_CONNECTORS:
            remainder_start = end + 1
            if remainder_start >= len(tokens):
                return None
            tens = _parse_tens(tokens, remainder_start)
            if tens is not None:
                remainder, end = tens
                return value + remainder, end, True
            remainder = TENS_UNITS.get(tokens[remainder_start])
            if remainder is None:
                return None
            return value + remainder, remainder_start + 1, True

        if end < len(tokens):
            tens = _parse_tens(tokens, end)
            if tens is not None:
                remainder, end = tens
                return value + remainder, end, True
            remainder = CARDINAL_DIGITS.get(tokens[end])
            if (
                remainder is not None
                and remainder > 0
                and not _starts_tens_or_hundreds(tokens, end)
            ):
                return value + remainder, end + 1, True
        return value, end, True

    tens = _parse_tens(tokens, start)
    if tens is not None:
        value, end = tens
        return value, end, True

    if allow_single and leading_digit is not None:
        return leading_digit, start + 1, False
    return None


def _has_invalid_numeric_follower(tokens: list[str], end: int) -> bool:
    return end < len(tokens) and tokens[end] in INVALID_NUMERIC_FOLLOWERS


def _parse_cardinal(tokens: list[str], start: int) -> tuple[int, int] | None:
    group = _parse_sub_thousand(
        tokens,
        start,
        allow_single=True,
        allow_zero_hundred=False,
    )
    if group is None:
        return None

    value, end, structured = group
    if end >= len(tokens) or tokens[end] not in CARDINAL_SCALES:
        if not structured or _has_invalid_numeric_follower(tokens, end):
            return None
        return value, end

    total = 0
    previous_scale: int | None = None
    while end < len(tokens) and tokens[end] in CARDINAL_SCALES:
        scale = CARDINAL_SCALES[tokens[end]]
        if value == 0 or (previous_scale is not None and scale >= previous_scale):
            return None
        total += value * scale
        previous_scale = scale
        end += 1

        if end >= len(tokens):
            return total, end

        group = _parse_sub_thousand(
            tokens,
            end,
            allow_single=True,
            allow_zero_hundred=True,
        )
        if group is None:
            if tokens[end] in NUMERIC_VOCABULARY:
                return None
            return total, end

        value, group_end, _ = group
        if group_end < len(tokens) and tokens[group_end] in CARDINAL_SCALES:
            end = group_end
            continue
        if _has_invalid_numeric_follower(tokens, group_end):
            return None
        return total + value, group_end

    return total, end


def _normalize_cardinals_in_segment(segment: str) -> str:
    tokens = segment.split()
    normalized: list[str] = []
    index = 0
    while index < len(tokens):
        parsed = _parse_cardinal(tokens, index)
        if parsed is None:
            normalized.append(tokens[index])
            index += 1
            continue
        value, index = parsed
        normalized.append(str(value))
    return " ".join(normalized)


def normalize_semantic_numbers(text: str) -> str:
    """Normalize punctuation and unambiguous Vietnamese cardinal phrases."""

    strict = normalize_strict(text)
    segments: list[str] = []
    current: list[str] = []
    for character in strict:
        if unicodedata.category(character).startswith("P"):
            segment = _normalize_cardinals_in_segment("".join(current))
            if segment:
                segments.append(segment)
            current = []
        else:
            current.append(character)

    segment = _normalize_cardinals_in_segment("".join(current))
    if segment:
        segments.append(segment)
    return normalize_strict(" ".join(segments))
