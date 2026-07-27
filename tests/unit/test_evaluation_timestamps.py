from types import SimpleNamespace

import pytest

from vietmeet.evaluation.timestamps import validate_timestamps


def segment(
    sequence_number: object,
    start: object,
    end: object,
    text: object = "xin chào",
) -> SimpleNamespace:
    return SimpleNamespace(
        sequence_number=sequence_number,
        start=start,
        end=end,
        text=text,
    )


def error_codes(*segments: SimpleNamespace, duration: float = 3.0) -> set[str]:
    result = validate_timestamps(list(segments), duration)
    return {issue.code for issue in result.errors}


def test_valid_timestamps_pass_without_modification() -> None:
    original = segment(0, 0.0, 3.4)

    result = validate_timestamps([original], 3.0, duration_tolerance_seconds=0.5)

    assert result.is_valid
    assert original.end == 3.4


def test_equal_start_and_end_and_equal_adjacent_values_are_valid() -> None:
    result = validate_timestamps(
        [segment(0, 0.0, 1.0), segment(1, 0.0, 1.0), segment(2, 1.0, 1.0)],
        1.0,
    )

    assert result.is_valid


def test_realistic_one_based_sequence_ids_are_valid_without_renumbering() -> None:
    segments = [
        segment(1, 0.0, 1.0),
        segment(2, 1.0, 2.0),
        segment(3, 2.0, 3.0),
    ]

    result = validate_timestamps(segments, 3.0)

    assert result.is_valid
    assert [item.sequence_number for item in segments] == [1, 2, 3]


def test_contiguous_zero_based_sequence_ids_remain_valid() -> None:
    result = validate_timestamps(
        [segment(0, 0.0, 1.0), segment(1, 1.0, 2.0), segment(2, 2.0, 3.0)],
        3.0,
    )

    assert result.is_valid


def test_empty_transcript_is_invalid() -> None:
    assert error_codes() == {"empty_segment"}


@pytest.mark.parametrize(
    ("item", "expected_code"),
    [
        (segment(0, -0.1, 1.0), "negative_start"),
        (segment(0, 1.5, 1.0), "end_before_start"),
        (segment(0, 0.0, 3.51), "end_after_audio"),
        (segment(0, float("nan"), 1.0), "nan_timestamp"),
        (segment(0, 0.0, float("nan")), "nan_timestamp"),
        (segment(0, float("inf"), 1.0), "infinite_timestamp"),
        (segment(0, 0.0, float("-inf")), "infinite_timestamp"),
        (segment(0, "0", 1.0), "non_numeric_timestamp"),
        (segment(0, 0.0, 1.0, "  "), "empty_segment"),
    ],
)
def test_individual_integrity_failures_have_structured_codes(
    item: SimpleNamespace,
    expected_code: str,
) -> None:
    assert expected_code in error_codes(item)


def test_duplicate_sequence_ids_are_reported() -> None:
    codes = error_codes(segment(1, 0.0, 1.0), segment(1, 1.0, 2.0))

    assert "duplicate_sequence" in codes


def test_decreasing_sequence_ids_are_reported() -> None:
    codes = error_codes(segment(2, 0.0, 1.0), segment(1, 1.0, 2.0))

    assert "decreasing_sequence" in codes


def test_gapped_sequence_ids_are_reported() -> None:
    codes = error_codes(segment(1, 0.0, 1.0), segment(3, 1.0, 2.0))

    assert "non_contiguous_sequence" in codes


@pytest.mark.parametrize("sequence_number", [1.5, "1", float("nan"), float("inf"), None, True])
def test_non_integer_or_invalid_sequence_values_are_reported(
    sequence_number: object,
) -> None:
    assert "invalid_sequence" in error_codes(segment(sequence_number, 0.0, 1.0))


def test_non_monotonic_starts_are_reported() -> None:
    codes = error_codes(segment(0, 1.0, 2.0), segment(1, 0.5, 2.5))

    assert "non_monotonic_start" in codes


def test_non_monotonic_ends_are_reported() -> None:
    codes = error_codes(segment(0, 0.0, 2.0), segment(1, 1.0, 1.5))

    assert "non_monotonic_end" in codes


def test_excessive_overlap_is_a_warning_not_a_hard_error() -> None:
    result = validate_timestamps(
        [segment(0, 0.0, 2.0), segment(1, 1.0, 2.5)],
        3.0,
        overlap_warning_seconds=0.5,
    )

    assert result.is_valid
    assert [warning.code for warning in result.warnings] == ["excessive_overlap"]


def test_invalid_validation_configuration_is_rejected() -> None:
    with pytest.raises(ValueError):
        validate_timestamps([segment(0, 0.0, 1.0)], 1.0, duration_tolerance_seconds=-1)
