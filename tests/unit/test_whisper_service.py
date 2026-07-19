import logging
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from services.stt.whisper_service import (
    EmptyTranscriptionError,
    InvalidProcessedAudioPathError,
    InvalidTranscriptionResultError,
    ProcessedAudioMissingError,
    SpeechToTextService,
    TranscriptionInferenceError,
    resolve_processed_audio_path,
    select_runtime,
)


class FakeModel:
    def __init__(self, segments: list[Any] | None = None, info: Any | None = None) -> None:
        self.segments = segments or [SimpleNamespace(start=0.0, end=1.0, text="Xin chào")]
        self.info = info or SimpleNamespace(language="vi", language_probability=0.97)
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.generator_consumed = False

    def transcribe(self, audio: str, **kwargs: object) -> tuple[Iterator[Any], Any]:
        self.calls.append((audio, kwargs))

        def generate() -> Iterator[Any]:
            yield from self.segments
            self.generator_consumed = True

        return generate(), self.info


def make_audio(tmp_path: Path) -> Path:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"canonical wav")
    return audio


def make_service(model: FakeModel, **overrides: object) -> SpeechToTextService:
    values: dict[str, object] = {
        "model_size": "small",
        "device": "auto",
        "compute_type": "auto",
        "language": "vi",
        "beam_size": 5,
        "model_factory": lambda *_args, **_kwargs: model,
        "cuda_detector": lambda: False,
        **overrides,
    }
    return SpeechToTextService(**values)  # type: ignore[arg-type]


def test_model_is_lazy_loaded_once_and_reused(tmp_path: Path) -> None:
    model = FakeModel()
    factory_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def factory(*args: object, **kwargs: object) -> FakeModel:
        factory_calls.append((args, kwargs))
        return model

    service = make_service(model, model_factory=factory)
    assert factory_calls == []

    service.transcribe(make_audio(tmp_path), 1.0)
    service.transcribe(make_audio(tmp_path), 1.0)

    assert len(factory_calls) == 1
    assert len(model.calls) == 2
    assert factory_calls[0][1] == {"device": "cpu", "compute_type": "int8"}


def test_automatic_cpu_and_explicit_cuda_runtime_selection() -> None:
    assert select_runtime("auto", "auto", lambda: False).device == "cpu"
    assert select_runtime("auto", "auto", lambda: False).compute_type == "int8"
    cuda = select_runtime("cuda", "int8_float16", lambda: False)
    assert cuda.device == "cuda"
    assert cuda.compute_type == "int8_float16"


def test_missing_processed_audio_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ProcessedAudioMissingError):
        resolve_processed_audio_path("missing.wav", tmp_path)


@pytest.mark.parametrize("storage_key", ["../outside.wav", "nested/../../outside.wav"])
def test_path_traversal_is_rejected(tmp_path: Path, storage_key: str) -> None:
    with pytest.raises(InvalidProcessedAudioPathError):
        resolve_processed_audio_path(storage_key, tmp_path)


def test_absolute_path_outside_processed_storage_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.wav"
    outside.write_bytes(b"audio")
    with pytest.raises(InvalidProcessedAudioPathError):
        resolve_processed_audio_path(str(outside.resolve()), tmp_path)


def test_temporary_processing_file_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "meeting.processing.wav").write_bytes(b"audio")
    with pytest.raises(InvalidProcessedAudioPathError):
        resolve_processed_audio_path("meeting.processing.wav", tmp_path)


def test_inference_uses_trusted_vietnamese_baseline_options_and_consumes_generator(
    tmp_path: Path,
) -> None:
    model = FakeModel()
    service = make_service(model)

    service.transcribe(make_audio(tmp_path), 1.0)

    assert model.generator_consumed
    assert model.calls[0][1] == {
        "language": "vi",
        "beam_size": 5,
        "vad_filter": False,
        "word_timestamps": False,
    }


def test_evaluation_entry_point_preserves_raw_segments_without_clamping(
    tmp_path: Path,
) -> None:
    model = FakeModel([SimpleNamespace(id=7, start=0.0, end=1.4, text="  raw text  ")])

    result = make_service(model).transcribe_for_evaluation(make_audio(tmp_path), 1.0)

    assert result.segments[0].sequence_number == 7
    assert result.segments[0].end == 1.4
    assert result.segments[0].text == "  raw text  "


@pytest.mark.parametrize(
    "segment",
    [
        SimpleNamespace(start=float("nan"), end=1.0, text="text"),
        SimpleNamespace(start=0.0, end=float("inf"), text="text"),
        SimpleNamespace(start=-0.1, end=1.0, text="text"),
        SimpleNamespace(start=2.0, end=1.0, text="text"),
        SimpleNamespace(start=0.0, end=11.0, text="text"),
    ],
)
def test_invalid_timestamps_are_rejected(tmp_path: Path, segment: Any) -> None:
    service = make_service(FakeModel([segment]))
    with pytest.raises(InvalidTranscriptionResultError):
        service.transcribe(make_audio(tmp_path), 10.0)


@pytest.mark.parametrize(
    ("raw_end", "expected_end"),
    [
        (10.0, 10.0),
        (10.02, 10.0),
        (10.5, 10.0),
    ],
)
def test_exact_and_small_final_timestamp_overruns_are_bounded_and_clamped(
    tmp_path: Path,
    raw_end: float,
    expected_end: float,
) -> None:
    model = FakeModel([SimpleNamespace(start=9.0, end=raw_end, text="final")])

    result = make_service(model).transcribe(make_audio(tmp_path), 10.0)

    assert result.segments[0].end_time == expected_end


def test_small_overrun_is_rejected_when_clamping_would_invalidate_segment(
    tmp_path: Path,
) -> None:
    model = FakeModel([SimpleNamespace(start=10.1, end=10.2, text="outside")])

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model).transcribe(make_audio(tmp_path), 10.0)

    assert caught.value.validation_rule == "duration_clamp_not_after_start"


def test_small_segment_overlap_is_accepted_without_reordering(tmp_path: Path) -> None:
    model = FakeModel(
        [
            SimpleNamespace(start=0.0, end=1.0, text="first"),
            SimpleNamespace(start=0.95, end=1.5, text="second"),
        ]
    )

    result = make_service(model).transcribe(make_audio(tmp_path), 2.0)

    assert [segment.sequence_number for segment in result.segments] == [0, 1]
    assert [(segment.start_time, segment.end_time) for segment in result.segments] == [
        (0.0, 1.0),
        (0.95, 1.5),
    ]


def test_large_segment_overlap_is_rejected(tmp_path: Path) -> None:
    model = FakeModel(
        [
            SimpleNamespace(start=0.0, end=1.0, text="first"),
            SimpleNamespace(start=0.89, end=1.5, text="second"),
        ]
    )

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model).transcribe(make_audio(tmp_path), 2.0)

    assert caught.value.validation_rule == "segment_overlap_exceeds_tolerance"


def test_non_monotonic_timestamps_are_rejected(tmp_path: Path) -> None:
    model = FakeModel(
        [
            SimpleNamespace(start=1.0, end=2.0, text="first"),
            SimpleNamespace(start=0.5, end=3.0, text="second"),
        ]
    )
    with pytest.raises(InvalidTranscriptionResultError):
        make_service(model).transcribe(make_audio(tmp_path), 3.0)


def test_empty_segments_are_skipped_and_text_and_sequence_are_normalized(tmp_path: Path) -> None:
    model = FakeModel(
        [
            SimpleNamespace(start=0.0, end=0.2, text=" \n "),
            SimpleNamespace(start=0.2, end=0.6, text="  Xin\n  chào  "),
            SimpleNamespace(start=0.6, end=1.0, text=" mọi người "),
        ]
    )
    result = make_service(model).transcribe(make_audio(tmp_path), 1.0)

    assert [segment.sequence_number for segment in result.segments] == [0, 1]
    assert [segment.text for segment in result.segments] == ["Xin chào", "mọi người"]
    assert all(segment.confidence is None for segment in result.segments)


def test_all_empty_segments_fail(tmp_path: Path) -> None:
    model = FakeModel([SimpleNamespace(start=0.0, end=1.0, text="  ")])
    with pytest.raises(EmptyTranscriptionError):
        make_service(model).transcribe(make_audio(tmp_path), 1.0)


@pytest.mark.parametrize("text", [None, 123, "bad\x00text"])
def test_non_text_or_null_bytes_are_rejected(tmp_path: Path, text: object) -> None:
    model = FakeModel([SimpleNamespace(start=0.0, end=1.0, text=text)])
    with pytest.raises(InvalidTranscriptionResultError):
        make_service(model).transcribe(make_audio(tmp_path), 1.0)


def test_numpy_float_like_timestamps_and_probability_are_accepted(tmp_path: Path) -> None:
    model = FakeModel(
        [
            SimpleNamespace(
                start=np.float32(0.0),
                end=np.float64(1.0),
                text="numeric scalars",
            )
        ],
        info=SimpleNamespace(language="vi", language_probability=np.float32(0.75)),
    )

    result = make_service(model).transcribe(make_audio(tmp_path), 1.0)

    assert result.segments[0].start_time == 0.0
    assert result.segments[0].end_time == 1.0
    assert result.language_probability == pytest.approx(0.75)


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (float("nan"), "language_probability_not_finite"),
        (1.01, "language_probability_out_of_range"),
        ("0.75", "language_probability_unsupported_type"),
    ],
)
def test_malformed_language_probability_is_rejected(
    tmp_path: Path,
    value: object,
    rule: str,
) -> None:
    model = FakeModel(info=SimpleNamespace(language="vi", language_probability=value))

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model).transcribe(make_audio(tmp_path), 1.0)

    assert caught.value.validation_rule == rule
    assert str(caught.value) == "The speech-to-text model returned an invalid result."


@pytest.mark.parametrize("value", ["0.0", True, object()])
def test_unsupported_timestamp_field_types_are_rejected(
    tmp_path: Path,
    value: object,
) -> None:
    model = FakeModel([SimpleNamespace(start=value, end=1.0, text="text")])

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model).transcribe(make_audio(tmp_path), 1.0)

    assert caught.value.validation_rule == "start_unsupported_type"


def test_real_gpu_large_overrun_is_rejected_with_sanitized_diagnostics(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    private_text = "private transcript text"
    model = FakeModel([SimpleNamespace(start=0.0, end=21.16, text=private_text)])
    service = make_service(model, device="cuda", compute_type="float16")

    with (
        caplog.at_level(logging.WARNING, logger="services.stt.whisper_service"),
        pytest.raises(InvalidTranscriptionResultError) as caught,
    ):
        service.transcribe(make_audio(tmp_path), 15.072688)

    assert caught.value.validation_rule == "end_beyond_duration_tolerance"
    diagnostic = caplog.messages[-1]
    assert "segment_index=0" in diagnostic
    assert "start=0.0" in diagnostic
    assert "end=21.16" in diagnostic
    assert "previous_start=None" in diagnostic
    assert "previous_end=None" in diagnostic
    assert "audio_duration_seconds=15.072688" in diagnostic
    assert "duration_tolerance_seconds=0.5" in diagnostic
    assert f"raw_text_length={len(private_text)}" in diagnostic
    assert f"normalized_text_length={len(private_text)}" in diagnostic
    assert "validation_rule=end_beyond_duration_tolerance" in diagnostic
    assert "model=small" in diagnostic
    assert "device=cuda" in diagnostic
    assert "compute_type=float16" in diagnostic
    assert private_text not in diagnostic
    assert str(tmp_path) not in diagnostic
    assert "meeting.wav" not in diagnostic


def test_model_exception_is_sanitized(tmp_path: Path) -> None:
    class BrokenModel(FakeModel):
        def transcribe(self, audio: str, **kwargs: object) -> tuple[Iterator[Any], Any]:
            raise RuntimeError(f"private failure at {audio}")

    with pytest.raises(TranscriptionInferenceError) as caught:
        make_service(BrokenModel()).transcribe(make_audio(tmp_path), 1.0)
    assert "private" not in str(caught.value)
    assert str(tmp_path) not in str(caught.value)
