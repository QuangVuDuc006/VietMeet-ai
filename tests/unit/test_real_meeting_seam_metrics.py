import jiwer
import pytest

from vietmeet.evaluation.real_meeting.seam_metrics import (
    TimedToken,
    calculate_seam_metrics,
    ownership_seams,
)
from vietmeet.stt.chunking import plan_wav_chunks
from vietmeet.stt.contracts import ChunkPolicy


def _token(text: str, midpoint_ms: int) -> TimedToken:
    return TimedToken(text, midpoint_ms - 1, midpoint_ms + 1)


def test_ownership_seams_come_from_canonical_chunk_plan_ownership_boundaries() -> None:
    plans = plan_wav_chunks(
        610 * 16_000,
        16_000,
        ChunkPolicy(enabled=True, max_chunk_seconds=300, overlap_seconds=5),
    )

    assert ownership_seams(plans) == (297_500, 592_500)
    assert ownership_seams(tuple(plan.window for plan in plans)) == (297_500, 592_500)


def test_seam_window_policy_is_plus_or_minus_ten_seconds_inclusive() -> None:
    reference = (
        _token("lower", 10_000),
        _token("upper", 30_000),
        _token("outside", 30_001),
    )

    metrics = calculate_seam_metrics(reference, reference, (20_000,), 40_000)

    assert metrics.seam_window_radius_ms == 10_000
    assert metrics.inside.reference_units == 2
    assert metrics.outside.reference_units == 1


def test_seam_metrics_pool_edit_counts_and_detect_duplicate_and_omission_sequences() -> None:
    reference = (
        _token("a", 10_000),
        _token("b", 95_000),
        _token("c", 96_000),
        _token("x", 97_000),
        _token("y", 98_000),
        _token("d", 200_000),
    )
    hypothesis = (
        _token("wrong", 10_000),
        _token("b", 95_000),
        _token("b", 95_500),
        _token("c", 96_000),
        _token("x", 97_000),
        _token("d", 200_000),
    )

    metrics = calculate_seam_metrics(reference, hypothesis, (100_000,), 300_000)

    assert metrics.inside.as_dict() == {
        "hits": 3,
        "substitutions": 0,
        "deletions": 1,
        "insertions": 1,
        "reference_units": 4,
        "hypothesis_units": 4,
        "error_rate": 0.5,
    }
    assert metrics.outside.as_dict() == {
        "hits": 1,
        "substitutions": 1,
        "deletions": 0,
        "insertions": 0,
        "reference_units": 2,
        "hypothesis_units": 2,
        "error_rate": 0.5,
    }
    global_alignment = jiwer.process_words(
        " ".join(token.token for token in reference),
        " ".join(token.token for token in hypothesis),
    )
    assert (
        metrics.inside.hits + metrics.outside.hits,
        metrics.inside.substitutions + metrics.outside.substitutions,
        metrics.inside.deletions + metrics.outside.deletions,
        metrics.inside.insertions + metrics.outside.insertions,
    ) == (
        global_alignment.hits,
        global_alignment.substitutions,
        global_alignment.deletions,
        global_alignment.insertions,
    )
    assert metrics.duplicate_reference_sequences == (("b",),)
    assert metrics.omitted_reference_sequences == (("y",),)
    assert metrics.duplicate_event_count == 1
    assert metrics.omission_event_count == 1
    assert metrics.duplicate_events_per_hour == pytest.approx(12.0)
    assert metrics.omission_events_per_hour == pytest.approx(12.0)


def test_seam_hourly_rates_use_actual_audio_duration_not_chunk_defaults() -> None:
    reference = (_token("a", 95_000), _token("b", 96_000))
    hypothesis = (_token("a", 95_000), _token("a", 95_500), _token("b", 96_000))

    one_hour = calculate_seam_metrics(reference, hypothesis, (100_000,), 3_600_000)
    half_hour = calculate_seam_metrics(reference, hypothesis, (100_000,), 1_800_000)

    assert one_hour.duplicate_events_per_hour == 1.0
    assert half_hour.duplicate_events_per_hour == 2.0


@pytest.mark.parametrize("duration_ms", [True, 1.0, 0, -1])
def test_seam_metrics_require_strict_positive_integer_duration(duration_ms: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        calculate_seam_metrics((), (), (), duration_ms)  # type: ignore[arg-type]


@pytest.mark.parametrize("seams", [(1.0,), (True,), (-1,), (1_001,), (500, 500), (600, 500)])
def test_seam_metrics_require_unique_ordered_internal_integer_boundaries(seams) -> None:
    with pytest.raises((TypeError, ValueError)):
        calculate_seam_metrics((), (), seams, 1_000)


def test_timed_tokens_require_ordered_integer_millisecond_boundaries() -> None:
    with pytest.raises(TypeError):
        TimedToken("token", 0.0, 1)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        TimedToken("token", 1, 1)
    with pytest.raises(ValueError):
        TimedToken("two tokens", 0, 1)
