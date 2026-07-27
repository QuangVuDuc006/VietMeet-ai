import pytest

from vietmeet.evaluation.real_meeting.timestamp_metrics import (
    SegmentAlignment,
    TimestampBoundary,
    calculate_timestamp_metrics,
)
from vietmeet.stt.contracts import TranscriptionOutcome


def _prediction(
    sequence_number: object,
    start_ms: object,
    end_ms: object,
    text: object = "speech",
) -> dict[str, object]:
    return {
        "sequence_number": sequence_number,
        "start_ms": start_ms,
        "end_ms": end_ms,
        "text": text,
    }


def test_timestamp_metrics_adapt_integer_milliseconds_and_score_only_aligned_boundaries() -> None:
    metrics = calculate_timestamp_metrics(
        reference=(TimestampBoundary(1_000, 2_000), TimestampBoundary(4_000, 5_000)),
        predictions=(
            _prediction(0, 900, 2_200),
            _prediction(1, 4_300, 5_100),
            _prediction(2, 7_000, 8_000),
        ),
        duration_ms=10_000,
        alignment=(SegmentAlignment(0, 0), SegmentAlignment(1, 1)),
    )

    assert metrics.validation.is_valid
    assert metrics.aligned_segment_count == 2
    assert metrics.reference_segment_count == 2
    assert metrics.prediction_segment_count == 3
    assert metrics.alignment_coverage == 1.0
    assert metrics.boundary_mae_ms == 175.0
    assert metrics.boundary_median_ms == 150.0
    assert metrics.boundary_p95_ms == pytest.approx(285.0)


def test_timestamp_metrics_always_report_zero_coverage_without_alignment() -> None:
    metrics = calculate_timestamp_metrics(
        reference=(TimestampBoundary(1_000, 2_000),),
        predictions=(_prediction(0, 1_000, 2_000),),
        duration_ms=3_000,
        alignment=(),
    )

    assert metrics.alignment_coverage == 0.0
    assert metrics.boundary_mae_ms is None
    assert metrics.boundary_median_ms is None
    assert metrics.boundary_p95_ms is None


def test_no_speech_empty_predictions_are_valid_not_empty_segment_errors() -> None:
    metrics = calculate_timestamp_metrics(
        reference=(),
        predictions=(),
        duration_ms=3_000,
        alignment=(),
        outcome=TranscriptionOutcome.NO_SPEECH,
    )

    assert metrics.validation.is_valid
    assert metrics.validation.errors == []
    assert metrics.alignment_coverage == 1.0


def test_no_speech_with_predictions_reports_contract_validation_error() -> None:
    metrics = calculate_timestamp_metrics(
        reference=(),
        predictions=(_prediction(0, 0, 1_000),),
        duration_ms=3_000,
        alignment=(),
        outcome=TranscriptionOutcome.NO_SPEECH,
    )

    issues = [issue.as_dict() for issue in metrics.validation.errors]
    assert issues == [
        {
            "code": "no_speech_requires_empty_segments",
            "severity": "error",
            "segment_index": 0,
            "field": "outcome",
            "observed_value": "no_speech",
        }
    ]


@pytest.mark.parametrize(
    ("predictions", "code"),
    [
        ((_prediction(0, -1, 100),), "negative_start"),
        ((_prediction(0, 200, 100),), "end_before_start"),
        (
            (_prediction(0, 1_000, 2_000), _prediction(1, 900, 2_100)),
            "non_monotonic_start",
        ),
        ((_prediction(0, 0, 3_001),), "end_after_audio"),
        ((_prediction(0, 0.0, 1_000),), "non_integer_millisecond_timestamp"),
        ((_prediction(0, float("nan"), 1_000),), "non_integer_millisecond_timestamp"),
        ((_prediction(0, True, 1_000),), "non_integer_millisecond_timestamp"),
    ],
)
def test_timestamp_adapter_reports_invalid_persisted_boundaries(
    predictions: tuple[dict[str, object], ...],
    code: str,
) -> None:
    result = calculate_timestamp_metrics(
        reference=(),
        predictions=predictions,
        duration_ms=3_000,
        alignment=(),
    )

    assert code in {issue.code for issue in result.validation.errors}


def test_timestamp_adapter_uses_zero_duration_tolerance() -> None:
    result = calculate_timestamp_metrics(
        reference=(),
        predictions=(_prediction(0, 0, 3_001),),
        duration_ms=3_000,
        alignment=(),
    )

    assert "end_after_audio" in {issue.code for issue in result.validation.errors}


def test_timestamp_metrics_report_fractional_alignment_coverage() -> None:
    metrics = calculate_timestamp_metrics(
        reference=(TimestampBoundary(0, 100), TimestampBoundary(200, 300)),
        predictions=(_prediction(0, 0, 100),),
        duration_ms=1_000,
        alignment=(SegmentAlignment(0, 0),),
    )

    assert metrics.aligned_segment_count == 1
    assert metrics.alignment_coverage == 0.5


def test_invalid_aligned_prediction_is_excluded_from_boundary_coverage() -> None:
    metrics = calculate_timestamp_metrics(
        reference=(TimestampBoundary(0, 100),),
        predictions=(_prediction(0, "invalid", 100),),
        duration_ms=1_000,
        alignment=(SegmentAlignment(0, 0),),
    )

    assert not metrics.validation.is_valid
    assert metrics.aligned_segment_count == 0
    assert metrics.alignment_coverage == 0.0
    assert metrics.boundary_mae_ms is None
    assert metrics.boundary_median_ms is None
    assert metrics.boundary_p95_ms is None


def test_zero_duration_aligned_prediction_is_invalid_and_excluded_from_statistics() -> None:
    metrics = calculate_timestamp_metrics(
        reference=(TimestampBoundary(100, 200),),
        predictions=(_prediction(0, 100, 100),),
        duration_ms=1_000,
        alignment=(SegmentAlignment(0, 0),),
    )

    assert [issue.as_dict() for issue in metrics.validation.errors] == [
        {
            "code": "end_not_after_start",
            "severity": "error",
            "segment_index": 0,
            "field": "end_ms",
            "observed_value": 100,
        }
    ]
    assert metrics.aligned_segment_count == 0
    assert metrics.alignment_coverage == 0.0
    assert metrics.boundary_mae_ms is None
    assert metrics.boundary_median_ms is None
    assert metrics.boundary_p95_ms is None


def test_only_valid_aligned_predictions_contribute_to_boundary_metrics() -> None:
    metrics = calculate_timestamp_metrics(
        reference=(TimestampBoundary(0, 100), TimestampBoundary(200, 300)),
        predictions=(_prediction(0, -1, 100), _prediction(1, 190, 320)),
        duration_ms=1_000,
        alignment=(SegmentAlignment(0, 0), SegmentAlignment(1, 1)),
    )

    assert not metrics.validation.is_valid
    assert metrics.aligned_segment_count == 1
    assert metrics.alignment_coverage == 0.5
    assert metrics.boundary_mae_ms == 15.0
    assert metrics.boundary_median_ms == 15.0
    assert metrics.boundary_p95_ms == pytest.approx(19.5)


@pytest.mark.parametrize(
    "alignment",
    [
        (SegmentAlignment(0, 0), SegmentAlignment(0, 1)),
        (SegmentAlignment(0, 0), SegmentAlignment(1, 0)),
        (SegmentAlignment(1, 0), SegmentAlignment(0, 1)),
        (SegmentAlignment(0, 1), SegmentAlignment(1, 0)),
    ],
)
def test_timestamp_metrics_reject_duplicate_or_out_of_order_alignment(alignment) -> None:
    with pytest.raises(ValueError, match="alignment"):
        calculate_timestamp_metrics(
            reference=(TimestampBoundary(0, 100), TimestampBoundary(200, 300)),
            predictions=(_prediction(0, 0, 100), _prediction(1, 200, 300)),
            duration_ms=1_000,
            alignment=alignment,
        )


def test_timestamp_boundary_requires_strict_integer_milliseconds() -> None:
    with pytest.raises(TypeError):
        TimestampBoundary(0.0, 1)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("start_ms", "end_ms"),
    [(0, 0), (-1, 1), (2, 1)],
)
def test_timestamp_boundary_requires_positive_duration_and_nonnegative_ordered_bounds(
    start_ms: int,
    end_ms: int,
) -> None:
    with pytest.raises(ValueError, match="ordered and nonnegative"):
        TimestampBoundary(start_ms, end_ms)


def test_timestamp_metrics_reject_reference_boundary_beyond_audio_duration() -> None:
    with pytest.raises(ValueError, match="reference timestamp exceeds audio duration"):
        calculate_timestamp_metrics(
            reference=(TimestampBoundary(0, 1_001),),
            predictions=(),
            duration_ms=1_000,
            alignment=(),
        )
