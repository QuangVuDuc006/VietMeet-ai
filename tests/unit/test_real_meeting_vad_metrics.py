import pytest

from vietmeet.evaluation.real_meeting.vad_metrics import (
    TimeInterval,
    calculate_vad_metrics,
    merge_intervals,
)
from vietmeet.stt.contracts import TranscriptionOutcome


def test_merge_intervals_unions_overlapping_touching_and_cross_speaker_regions() -> None:
    assert merge_intervals(
        (
            TimeInterval(3_000, 5_000),
            TimeInterval(1_000, 4_000),
            TimeInterval(5_000, 6_000),
            TimeInterval(8_000, 9_000),
        )
    ) == (TimeInterval(1_000, 6_000), TimeInterval(8_000, 9_000))


def test_vad_metrics_use_union_masks_and_exclude_explicit_unscorable_regions() -> None:
    metrics = calculate_vad_metrics(
        reference=(TimeInterval(1_000, 4_000), TimeInterval(3_000, 5_000)),
        predicted=(TimeInterval(1_500, 3_500), TimeInterval(6_000, 7_000)),
        transcripts=(TimeInterval(6_200, 6_500), TimeInterval(4_500, 6_500)),
        duration_ms=10_000,
        outcome=TranscriptionOutcome.TRANSCRIBED,
        uncertainty=(TimeInterval(2_000, 2_500),),
        unscorable=(TimeInterval(8_000, 8_500),),
    )

    assert metrics.scorable_duration_ms == 9_000
    assert metrics.reference_speech_ms == 3_500
    assert metrics.predicted_speech_ms == 2_500
    assert metrics.speech_miss_ms == 2_000
    assert metrics.silence_intrusion_ms == 1_000
    assert metrics.speech_miss_rate == pytest.approx(2_000 / 3_500)
    assert metrics.silence_intrusion_rate == pytest.approx(1_000 / 5_500)
    assert metrics.transcripts_wholly_in_verified_silence == 1
    assert metrics.correct_no_speech is False
    assert metrics.false_no_speech is False


def test_vad_metrics_distinguish_correct_and_false_no_speech() -> None:
    correct = calculate_vad_metrics(
        reference=(),
        predicted=(),
        transcripts=(),
        duration_ms=5_000,
        outcome=TranscriptionOutcome.NO_SPEECH,
    )
    false = calculate_vad_metrics(
        reference=(TimeInterval(500, 1_500),),
        predicted=(),
        transcripts=(),
        duration_ms=5_000,
        outcome=TranscriptionOutcome.NO_SPEECH,
    )

    assert (correct.correct_no_speech, correct.false_no_speech) == (True, False)
    assert (false.correct_no_speech, false.false_no_speech) == (False, True)
    assert false.speech_miss_ms == 1_000


def test_vad_zero_reference_speech_uses_zero_miss_rate_convention() -> None:
    metrics = calculate_vad_metrics(
        reference=(),
        predicted=(TimeInterval(500, 1_500),),
        transcripts=(),
        duration_ms=2_000,
        outcome=TranscriptionOutcome.TRANSCRIBED,
    )

    assert metrics.reference_speech_ms == 0
    assert metrics.speech_miss_ms == 0
    assert metrics.speech_miss_rate == 0.0


def test_vad_zero_verified_silence_uses_zero_intrusion_rate_convention() -> None:
    metrics = calculate_vad_metrics(
        reference=(TimeInterval(0, 2_000),),
        predicted=(TimeInterval(0, 2_000),),
        transcripts=(),
        duration_ms=2_000,
        outcome=TranscriptionOutcome.TRANSCRIBED,
    )

    assert metrics.silence_intrusion_ms == 0
    assert metrics.silence_intrusion_rate == 0.0


def test_vad_all_unscorable_audio_is_deterministic_without_division_by_zero() -> None:
    metrics = calculate_vad_metrics(
        reference=(TimeInterval(0, 2_000),),
        predicted=(TimeInterval(0, 2_000),),
        transcripts=(),
        duration_ms=2_000,
        outcome=TranscriptionOutcome.NO_SPEECH,
        unscorable=(TimeInterval(0, 2_000),),
    )

    assert metrics.scorable_duration_ms == 0
    assert metrics.reference_speech_ms == 0
    assert metrics.predicted_speech_ms == 0
    assert metrics.speech_miss_ms == 0
    assert metrics.silence_intrusion_ms == 0
    assert metrics.speech_miss_rate == 0.0
    assert metrics.silence_intrusion_rate == 0.0
    assert metrics.correct_no_speech is True
    assert metrics.false_no_speech is False


@pytest.mark.parametrize(
    "constructor",
    [
        lambda: TimeInterval(True, 1),
        lambda: TimeInterval(0.0, 1),
        lambda: TimeInterval(0, 0),
        lambda: TimeInterval(-1, 1),
    ],
)
def test_time_interval_requires_strict_ordered_integer_milliseconds(constructor) -> None:
    with pytest.raises((TypeError, ValueError)):
        constructor()


@pytest.mark.parametrize("duration_ms", [True, 1.0, 0, -1])
def test_vad_metrics_require_a_strict_positive_integer_duration(duration_ms: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        calculate_vad_metrics(
            (),
            (),
            (),
            duration_ms,  # type: ignore[arg-type]
            TranscriptionOutcome.NO_SPEECH,
        )


def test_vad_metrics_reject_intervals_beyond_audio_duration() -> None:
    with pytest.raises(ValueError, match="duration"):
        calculate_vad_metrics(
            (TimeInterval(0, 1_001),),
            (),
            (),
            1_000,
            TranscriptionOutcome.TRANSCRIBED,
        )
