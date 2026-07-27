import json
import logging
import math
import struct
import wave
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, asdict, fields
from pathlib import Path
from threading import Event, local
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from vietmeet.stt.contracts import (
    ChunkPolicy,
    TranscriptionDiagnostics,
    TranscriptionOutcome,
    VadPolicy,
)
from vietmeet.stt.whisper_service import (
    EmptyTranscriptionError,
    InvalidProcessedAudioPathError,
    InvalidTranscriptionResultError,
    ProcessedAudioMissingError,
    SpeechToTextError,
    SpeechToTextService,
    TranscriptionInferenceError,
    TranscriptionResult,
    resolve_processed_audio_path,
    select_runtime,
)


class FakeModel:
    def __init__(self, segments: list[Any] | None = None, info: Any | None = None) -> None:
        self.segments = (
            segments
            if segments is not None
            else [SimpleNamespace(start=0.0, end=1.0, text="Xin chào")]
        )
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


def make_canonical_wav(
    tmp_path: Path,
    *,
    frames: int = 16_000,
    channels: int = 1,
    sample_width: int = 2,
    frame_rate: int = 16_000,
) -> Path:
    audio = tmp_path / "canonical.wav"
    with wave.open(str(audio), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(sample_width)
        writer.setframerate(frame_rate)
        writer.writeframes(b"\x00" * frames * channels * sample_width)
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


def test_policy_defaults_and_transcription_result_outcome_are_backward_compatible() -> None:
    service = make_service(FakeModel())

    assert service.vad_policy == VadPolicy(enabled=False)
    assert service.chunk_policy == ChunkPolicy(enabled=False)
    positional = TranscriptionResult("vi", 0.9, 1.0, [], 0.2)
    keyword = TranscriptionResult(
        language="vi",
        language_probability=None,
        duration_seconds=1.0,
        segments=[],
        inference_seconds=0.2,
    )
    assert positional.outcome is TranscriptionOutcome.TRANSCRIBED
    assert keyword.outcome is TranscriptionOutcome.TRANSCRIBED


def test_transcription_diagnostics_are_additive_immutable_and_output_neutral(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeModel(
        [SimpleNamespace(start=0.1, end=0.8, text=" xin chao ")],
        info=SimpleNamespace(language="vi", language_probability=0.875),
    )
    service = make_service(model, vad_policy=VadPolicy(enabled=True))
    clock = iter([10.0, 10.25, 20.0, 20.25])
    monkeypatch.setattr("vietmeet.stt.whisper_service.time.monotonic", lambda: next(clock))
    audio = make_audio(tmp_path)

    inspected = service.transcribe(audio, 1.0)
    diagnostics = service.last_transcription_diagnostics
    ignored = service.transcribe(audio, 1.0)

    assert (
        json.dumps(asdict(inspected), sort_keys=True).encode()
        == json.dumps(asdict(ignored), sort_keys=True).encode()
    )
    assert (
        inspected.outcome,
        inspected.language,
        inspected.language_probability,
        inspected.inference_seconds,
    ) == (
        ignored.outcome,
        ignored.language,
        ignored.language_probability,
        ignored.inference_seconds,
    )
    assert diagnostics == TranscriptionDiagnostics(
        primary_vad_intervals=None,
        primary_vad_provenance="backend_does_not_expose_primary_vad_intervals",
        chunk_windows=(),
        model_call_seconds=(0.25,),
        seam_reconciliation=None,
    )
    assert tuple(field.name for field in fields(diagnostics)) == (
        "primary_vad_intervals",
        "primary_vad_provenance",
        "chunk_windows",
        "model_call_seconds",
        "seam_reconciliation",
    )
    with pytest.raises(FrozenInstanceError):
        diagnostics.model_call_seconds = ()  # type: ignore[misc]


def test_no_speech_publishes_direct_model_timing_without_primary_vad_recomputation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeModel(
        [],
        info=SimpleNamespace(
            language="vi",
            language_probability=0.5,
            duration_after_vad=0.0,
        ),
    )
    service = make_service(model, vad_policy=VadPolicy(enabled=True))
    clock = iter([30.0, 30.4])
    monkeypatch.setattr("vietmeet.stt.whisper_service.time.monotonic", lambda: next(clock))

    result = service.transcribe(make_audio(tmp_path), 1.0)

    assert result.outcome is TranscriptionOutcome.NO_SPEECH
    assert service.last_transcription_diagnostics == TranscriptionDiagnostics(
        primary_vad_intervals=None,
        primary_vad_provenance="backend_does_not_expose_primary_vad_intervals",
        chunk_windows=(),
        model_call_seconds=(pytest.approx(0.4),),
        seam_reconciliation=None,
    )


def test_failed_transcription_replaces_success_diagnostics_without_stale_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeModel()
    service = make_service(model)
    clock = iter([1.0, 1.1, 2.0, 2.3])
    monkeypatch.setattr("vietmeet.stt.whisper_service.time.monotonic", lambda: next(clock))
    audio = make_audio(tmp_path)
    service.transcribe(audio, 1.0)
    assert service.last_transcription_diagnostics is not None

    with pytest.raises(ProcessedAudioMissingError):
        service.transcribe(tmp_path / "missing.wav", 1.0)

    assert service.last_transcription_diagnostics == TranscriptionDiagnostics(
        primary_vad_intervals=None,
        primary_vad_provenance="backend_does_not_expose_primary_vad_intervals",
        chunk_windows=(),
        model_call_seconds=(),
        seam_reconciliation=None,
    )

    model.segments = [SimpleNamespace(start=-0.1, end=0.5, text="invalid")]
    with pytest.raises(InvalidTranscriptionResultError):
        service.transcribe(audio, 1.0)

    failed_diagnostics = service.last_transcription_diagnostics
    assert failed_diagnostics is not None
    assert failed_diagnostics.model_call_seconds == pytest.approx((0.3,))


def test_concurrent_transcriptions_keep_call_local_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_entered_model = Event()
    second_completed_transcription = Event()
    thread_clock = local()
    first_observed_diagnostics: list[TranscriptionDiagnostics | None] = []

    def monotonic() -> float:
        call_number = getattr(thread_clock, "call_number", 0)
        thread_clock.call_number = call_number + 1
        if call_number == 0:
            return 0.0
        return thread_clock.inference_seconds

    class CoordinatedModel:
        def transcribe(self, audio: str, **_kwargs: object) -> tuple[Iterator[Any], Any]:
            if Path(audio).name == "first.wav":
                thread_clock.inference_seconds = 0.125
                first_entered_model.set()
                assert second_completed_transcription.wait(timeout=2)
                first_observed_diagnostics.append(service.last_transcription_diagnostics)
            else:
                thread_clock.inference_seconds = 0.25
                assert first_entered_model.wait(timeout=2)
            return iter([SimpleNamespace(start=0.0, end=0.5, text=Path(audio).stem)]), (
                SimpleNamespace(language="vi", language_probability=0.9)
            )

    service = make_service(CoordinatedModel())  # type: ignore[arg-type]
    monkeypatch.setattr("vietmeet.stt.whisper_service.time.monotonic", monotonic)
    first_audio = tmp_path / "first.wav"
    second_audio = tmp_path / "second.wav"
    first_audio.write_bytes(b"synthetic first audio")
    second_audio.write_bytes(b"synthetic second audio")

    def transcribe_first() -> TranscriptionDiagnostics | None:
        service.transcribe(first_audio, 1.0)
        return service.last_transcription_diagnostics

    def transcribe_second() -> TranscriptionDiagnostics | None:
        service.transcribe(second_audio, 1.0)
        diagnostics = service.last_transcription_diagnostics
        second_completed_transcription.set()
        return diagnostics

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(transcribe_first)
        assert first_entered_model.wait(timeout=2)
        second_diagnostics = executor.submit(transcribe_second).result(timeout=2)
        first_diagnostics = first_future.result(timeout=2)

    assert first_diagnostics is not None
    assert second_diagnostics is not None
    assert first_observed_diagnostics == [None]
    assert first_diagnostics.model_call_seconds == (0.125,)
    assert second_diagnostics.model_call_seconds == (0.25,)


def test_reentrant_transcription_restores_outer_evidence_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nested_diagnostics: list[TranscriptionDiagnostics | None] = []
    outer_audio = tmp_path / "outer.wav"
    inner_audio = tmp_path / "inner.wav"
    outer_audio.write_bytes(b"synthetic outer audio")
    inner_audio.write_bytes(b"synthetic inner audio")

    class ReentrantModel:
        def transcribe(self, audio: str, **_kwargs: object) -> tuple[Iterator[Any], Any]:
            if Path(audio).name == "outer.wav":
                service.transcribe(inner_audio, 1.0)
                nested_diagnostics.append(service.last_transcription_diagnostics)
            return iter([SimpleNamespace(start=0.0, end=0.5, text=Path(audio).stem)]), (
                SimpleNamespace(language="vi", language_probability=0.9)
            )

    service = make_service(ReentrantModel())  # type: ignore[arg-type]
    clock = iter([1.0, 2.0, 2.25, 3.0])
    monkeypatch.setattr("vietmeet.stt.whisper_service.time.monotonic", lambda: next(clock))

    result = service.transcribe(outer_audio, 1.0)

    assert [segment.text for segment in result.segments] == ["outer"]
    assert nested_diagnostics[0] is not None
    assert nested_diagnostics[0].model_call_seconds == (0.25,)
    outer_diagnostics = service.last_transcription_diagnostics
    assert outer_diagnostics is not None
    assert outer_diagnostics.model_call_seconds == (2.0,)


def test_legacy_transcription_reports_progress_only_after_success(tmp_path: Path) -> None:
    model = FakeModel()
    progress: list[tuple[int, int]] = []

    result = make_service(model).transcribe(
        make_audio(tmp_path),
        1.0,
        on_progress=lambda completed, total: progress.append((completed, total)),
    )

    assert result.outcome is TranscriptionOutcome.TRANSCRIBED
    assert progress == [(1, 1)]
    assert model.calls[0][1] == {
        "language": "vi",
        "beam_size": 5,
        "vad_filter": False,
        "word_timestamps": False,
    }


def test_vad_transcription_uses_exact_options_and_reports_progress(tmp_path: Path) -> None:
    model = FakeModel(
        [SimpleNamespace(start=0.0, end=1.0, text=" transcript ")],
        info=SimpleNamespace(language="vi", language_probability=0.8),
    )
    progress: list[tuple[int, int]] = []
    policy = VadPolicy(
        enabled=True,
        threshold=0.61,
        min_speech_duration_ms=125,
        min_silence_duration_ms=825,
        speech_pad_ms=225,
    )
    audio = make_audio(tmp_path)

    result = make_service(model, vad_policy=policy).transcribe(
        audio,
        1.0,
        on_progress=lambda completed, total: progress.append((completed, total)),
    )

    assert result.outcome is TranscriptionOutcome.TRANSCRIBED
    assert [segment.text for segment in result.segments] == ["transcript"]
    assert progress == [(1, 1)]
    assert model.calls == [
        (
            str(audio),
            {
                "language": "vi",
                "beam_size": 5,
                "vad_filter": True,
                "word_timestamps": False,
                "vad_parameters": {
                    "threshold": 0.61,
                    "min_speech_duration_ms": 125,
                    "min_silence_duration_ms": 825,
                    "speech_pad_ms": 225,
                },
            },
        )
    ]
    assert model.generator_consumed


class RaisingInfo:
    def __init__(self, raising_attribute: str) -> None:
        self.raising_attribute = raising_attribute

    def __getattribute__(self, name: str) -> object:
        if name not in {"raising_attribute", "__class__"}:
            raising_attribute = object.__getattribute__(self, "raising_attribute")
            if name == raising_attribute:
                raise RuntimeError(f"private model metadata from {name}")
        defaults: dict[str, object] = {
            "language": "vi",
            "language_probability": 0.9,
            "duration_after_vad": 0.0,
        }
        if name in defaults:
            return defaults[name]
        return object.__getattribute__(self, name)


@pytest.mark.parametrize(
    ("segments", "raising_attribute"),
    [
        ([SimpleNamespace(start=0.0, end=1.0, text="speech")], "language"),
        (
            [SimpleNamespace(start=0.0, end=1.0, text="speech")],
            "language_probability",
        ),
        ([], "duration_after_vad"),
    ],
)
def test_vad_model_info_accessor_errors_are_sanitized_and_do_not_report_progress(
    tmp_path: Path,
    segments: list[Any],
    raising_attribute: str,
) -> None:
    model = FakeModel(segments, info=RaisingInfo(raising_attribute))
    progress: list[tuple[int, int]] = []

    with pytest.raises(TranscriptionInferenceError) as caught:
        make_service(model, vad_policy=VadPolicy(enabled=True)).transcribe(
            make_audio(tmp_path),
            1.0,
            on_progress=lambda completed, total: progress.append((completed, total)),
        )

    assert "private" not in str(caught.value)
    assert raising_attribute not in str(caught.value)
    assert progress == []


def test_vad_does_not_read_duration_after_vad_for_transcript(tmp_path: Path) -> None:
    model = FakeModel(
        [SimpleNamespace(start=0.0, end=1.0, text="speech")],
        info=RaisingInfo("duration_after_vad"),
    )

    result = make_service(model, vad_policy=VadPolicy(enabled=True)).transcribe(
        make_audio(tmp_path),
        1.0,
    )

    assert result.outcome is TranscriptionOutcome.TRANSCRIBED


def test_vad_verified_silence_returns_no_speech(tmp_path: Path) -> None:
    model = FakeModel(
        [SimpleNamespace(start=0.0, end=1.0, text=" \n ")],
        info=SimpleNamespace(
            language="en",
            language_probability=np.float32(0.75),
            duration_after_vad=0.0,
        ),
    )
    progress: list[tuple[int, int]] = []

    result = make_service(model, vad_policy=VadPolicy(enabled=True)).transcribe(
        make_audio(tmp_path),
        1.0,
        on_progress=lambda completed, total: progress.append((completed, total)),
    )

    assert result == TranscriptionResult(
        language="vi",
        language_probability=pytest.approx(0.75),
        duration_seconds=1.0,
        segments=[],
        inference_seconds=pytest.approx(result.inference_seconds),
        outcome=TranscriptionOutcome.NO_SPEECH,
    )
    assert progress == [(1, 1)]


def test_vad_speech_but_empty_transcript_remains_an_error(tmp_path: Path) -> None:
    model = FakeModel(
        [SimpleNamespace(start=0.0, end=1.0, text="  ")],
        info=SimpleNamespace(
            language="vi",
            language_probability=0.9,
            duration_after_vad=0.25,
        ),
    )
    progress: list[tuple[int, int]] = []

    with pytest.raises(EmptyTranscriptionError):
        make_service(model, vad_policy=VadPolicy(enabled=True)).transcribe(
            make_audio(tmp_path),
            1.0,
            on_progress=lambda completed, total: progress.append((completed, total)),
        )

    assert progress == []


@pytest.mark.parametrize(
    ("info", "rule"),
    [
        (SimpleNamespace(language="vi", language_probability=0.9), "duration_after_vad_missing"),
        (
            SimpleNamespace(language="vi", language_probability=0.9, duration_after_vad="0"),
            "duration_after_vad_unsupported_type",
        ),
        (
            SimpleNamespace(
                language="vi", language_probability=0.9, duration_after_vad=float("nan")
            ),
            "duration_after_vad_not_finite",
        ),
        (
            SimpleNamespace(language="vi", language_probability=0.9, duration_after_vad=-0.1),
            "duration_after_vad_negative",
        ),
        (
            SimpleNamespace(language="vi", language_probability=0.9, duration_after_vad=True),
            "duration_after_vad_unsupported_type",
        ),
        (
            SimpleNamespace(
                language="vi", language_probability=0.9, duration_after_vad=float("inf")
            ),
            "duration_after_vad_not_finite",
        ),
    ],
)
def test_vad_empty_transcript_requires_valid_duration_after_vad(
    tmp_path: Path,
    info: Any,
    rule: str,
) -> None:
    model = FakeModel([SimpleNamespace(start=0.0, end=1.0, text="")], info=info)
    progress: list[tuple[int, int]] = []

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model, vad_policy=VadPolicy(enabled=True)).transcribe(
            make_audio(tmp_path),
            1.0,
            on_progress=lambda completed, total: progress.append((completed, total)),
        )

    assert caught.value.validation_rule == rule
    assert str(caught.value) == "The speech-to-text model returned an invalid result."
    assert progress == []


def test_vad_empty_generator_can_be_verified_as_silence(tmp_path: Path) -> None:
    model = FakeModel(
        [],
        info=SimpleNamespace(
            language="vi",
            language_probability=0.9,
            duration_after_vad=0.0,
        ),
    )

    result = make_service(model, vad_policy=VadPolicy(enabled=True)).transcribe(
        make_audio(tmp_path),
        1.0,
    )

    assert result.outcome is TranscriptionOutcome.NO_SPEECH
    assert result.segments == []


@pytest.mark.parametrize(
    ("duration_after_vad", "expected_outcome"),
    [
        (1e-6, TranscriptionOutcome.NO_SPEECH),
        (1.000001e-6, None),
    ],
)
def test_vad_no_speech_tolerance_boundary(
    tmp_path: Path,
    duration_after_vad: float,
    expected_outcome: TranscriptionOutcome | None,
) -> None:
    model = FakeModel(
        [],
        info=SimpleNamespace(
            language="vi",
            language_probability=0.9,
            duration_after_vad=duration_after_vad,
        ),
    )
    service = make_service(model, vad_policy=VadPolicy(enabled=True))
    audio = make_audio(tmp_path)

    if expected_outcome is None:
        with pytest.raises(EmptyTranscriptionError):
            service.transcribe(audio, 1.0)
    else:
        assert service.transcribe(audio, 1.0).outcome is expected_outcome


def test_callback_exception_propagates_after_successful_model_result(tmp_path: Path) -> None:
    model = FakeModel()

    def fail_progress(_completed: int, _total: int) -> None:
        raise RuntimeError("database progress write failed")

    with pytest.raises(RuntimeError, match="database progress write failed"):
        make_service(model).transcribe(
            make_audio(tmp_path),
            1.0,
            on_progress=fail_progress,
        )

    assert model.generator_consumed


@pytest.mark.parametrize(
    ("wav_kwargs", "rule"),
    [
        ({"channels": 2}, "wav_channels_not_mono"),
        ({"sample_width": 1}, "wav_sample_width_not_16_bit"),
        ({"frame_rate": 8_000}, "wav_sample_rate_not_16000"),
        ({"frames": 0}, "wav_has_no_frames"),
    ],
)
def test_chunking_rejects_noncanonical_wav_before_model_call(
    tmp_path: Path,
    wav_kwargs: dict[str, int],
    rule: str,
) -> None:
    model = FakeModel()
    audio = make_canonical_wav(tmp_path, **wav_kwargs)

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model, chunk_policy=ChunkPolicy(enabled=True)).transcribe(audio, 1.0)

    assert caught.value.validation_rule == rule
    assert str(caught.value) == "The speech-to-text model returned an invalid result."
    assert model.calls == []


def test_chunking_rejects_compressed_or_unsupported_wav_before_model_call(
    tmp_path: Path,
) -> None:
    model = FakeModel()
    audio = make_canonical_wav(tmp_path)
    contents = bytearray(audio.read_bytes())
    contents[20:22] = struct.pack("<H", 3)
    audio.write_bytes(contents)

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model, chunk_policy=ChunkPolicy(enabled=True)).transcribe(audio, 1.0)

    assert caught.value.validation_rule == "wav_invalid_or_unsupported"
    assert model.calls == []


def test_chunking_rejects_truncated_wav_before_model_call(tmp_path: Path) -> None:
    model = FakeModel()
    audio = make_canonical_wav(tmp_path)
    audio.write_bytes(audio.read_bytes()[:-2])

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model, chunk_policy=ChunkPolicy(enabled=True)).transcribe(audio, 1.0)

    assert caught.value.validation_rule == "wav_truncated"
    assert model.calls == []


@pytest.mark.parametrize(
    ("duration_seconds", "rule"),
    [
        (float("nan"), "audio_duration_not_finite"),
        (0.0, "audio_duration_not_positive"),
        (1.01, "wav_duration_mismatch"),
    ],
)
def test_chunking_rejects_invalid_or_mismatched_duration_before_model_call(
    tmp_path: Path,
    duration_seconds: float,
    rule: str,
) -> None:
    model = FakeModel()

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model, chunk_policy=ChunkPolicy(enabled=True)).transcribe(
            make_canonical_wav(tmp_path),
            duration_seconds,
        )

    assert caught.value.validation_rule == rule
    assert model.calls == []


def test_chunking_allows_one_frame_duration_rounding(tmp_path: Path) -> None:
    model = FakeModel()
    service = make_service(
        model,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
    )

    result = service.transcribe(make_canonical_wav(tmp_path), 1.0 + (1 / 16_000))

    assert result.outcome is TranscriptionOutcome.TRANSCRIBED
    assert len(model.calls) == 1


def test_chunking_never_processes_replacement_path_after_wav_reader_is_open(
    tmp_path: Path,
) -> None:
    audio = make_canonical_wav(tmp_path)
    with wave.open(str(audio), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16_000)
        writer.writeframes(b"\x01\x00" * 16_000)

    observed_samples: list[bytes] = []

    class InspectingModel(FakeModel):
        def transcribe(self, chunk: str, **kwargs: object) -> tuple[Iterator[Any], Any]:
            with wave.open(chunk, "rb") as reader:
                observed_samples.append(reader.readframes(reader.getnframes()))
            return super().transcribe(chunk, **kwargs)

    model = InspectingModel()

    def replace_source_during_model_construction(
        *_args: object,
        **_kwargs: object,
    ) -> FakeModel:
        replacement = tmp_path / "replacement.wav"
        with wave.open(str(replacement), "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(16_000)
            writer.writeframes(b"\x02\x00" * 16_000)
        try:
            replacement.replace(audio)
        except OSError as exc:
            raise RuntimeError("source replacement rejected") from exc
        return model

    service = make_service(
        model,
        model_factory=replace_source_during_model_construction,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
    )

    try:
        service.transcribe(audio, 1.0)
    except SpeechToTextError as exc:
        assert str(tmp_path) not in str(exc)

    assert observed_samples in ([], [b"\x01\x00" * 16_000])


@pytest.mark.parametrize(
    ("raw_end", "expected_clamp_log"),
    [
        pytest.param(1.0, False, id="no-overrun"),
        pytest.param(1.75, True, id="below-one-second"),
        pytest.param(2.7, True, id="production-regression-1.7-second-overrun"),
        pytest.param(3.0, True, id="exactly-two-seconds"),
    ],
)
def test_chunk_timestamp_end_overrun_up_to_two_seconds_is_clamped_with_diagnostics(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    raw_end: float,
    expected_clamp_log: bool,
) -> None:
    model = FakeModel([SimpleNamespace(start=0.8, end=raw_end, text="final")])
    service = make_service(
        model,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
    )

    with caplog.at_level(logging.INFO, logger="vietmeet.stt.whisper_service"):
        result = service.transcribe(make_canonical_wav(tmp_path), 1.0)

    assert result.segments[0].start_time == 0.8
    assert result.segments[0].end_time == 1.0
    boundary_logs = [
        message for message in caplog.messages if "Chunk timestamp boundary" in message
    ]
    assert bool(boundary_logs) is expected_clamp_log
    if expected_clamp_log:
        assert f"raw_end_seconds={raw_end}" in boundary_logs[-1]
        assert "authoritative_boundary_seconds=1.0" in boundary_logs[-1]
        assert f"overrun_seconds={raw_end - 1.0}" in boundary_logs[-1]
        assert "clamped=True" in boundary_logs[-1]


def test_chunk_timestamp_end_overrun_above_two_seconds_is_rejected_with_diagnostics(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel([SimpleNamespace(start=0.8, end=3.0001, text="final")])
    service = make_service(
        model,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
    )

    with (
        caplog.at_level(logging.INFO, logger="vietmeet.stt.whisper_service"),
        pytest.raises(InvalidTranscriptionResultError) as caught,
    ):
        service.transcribe(make_canonical_wav(tmp_path), 1.0)

    assert caught.value.validation_rule == "end_beyond_duration_tolerance"
    boundary_log = next(
        message for message in caplog.messages if "Chunk timestamp boundary" in message
    )
    assert "raw_end_seconds=3.0001" in boundary_log
    assert "authoritative_boundary_seconds=1.0" in boundary_log
    assert "overrun_seconds=2.0001" in boundary_log
    assert "clamped=False" in boundary_log
    invalid_result_log = next(
        message for message in caplog.messages if "Invalid transcription result" in message
    )
    assert "duration_tolerance_seconds=2.0" in invalid_result_log


def test_chunk_exact_two_second_overrun_accepts_frame_derived_float_boundary(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    frame_count = 55_490
    authoritative_duration = frame_count / 16_000
    raw_end = authoritative_duration + 2.0
    assert raw_end - authoritative_duration > 2.0
    model = FakeModel(
        [
            SimpleNamespace(
                start=authoritative_duration - 0.2,
                end=raw_end,
                text="final",
            )
        ]
    )
    service = make_service(
        model,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=4, overlap_seconds=0),
    )

    with caplog.at_level(logging.INFO, logger="vietmeet.stt.whisper_service"):
        result = service.transcribe(
            make_canonical_wav(tmp_path, frames=frame_count),
            authoritative_duration,
        )

    assert result.segments[0].end_time == authoritative_duration
    boundary_log = next(
        message for message in caplog.messages if "Chunk timestamp boundary" in message
    )
    assert f"raw_end_seconds={raw_end}" in boundary_log
    assert f"authoritative_boundary_seconds={authoritative_duration}" in boundary_log
    assert f"overrun_seconds={raw_end - authoritative_duration}" in boundary_log
    assert "clamped=True" in boundary_log


def test_chunk_end_one_ulp_above_computed_upper_boundary_is_rejected(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    frame_count = 55_490
    authoritative_duration = frame_count / 16_000
    allowed_end = authoritative_duration + 2.0
    raw_end = math.nextafter(allowed_end, math.inf)
    model = FakeModel(
        [
            SimpleNamespace(
                start=authoritative_duration - 0.2,
                end=raw_end,
                text="final",
            )
        ]
    )
    service = make_service(
        model,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=4, overlap_seconds=0),
    )

    with (
        caplog.at_level(logging.INFO, logger="vietmeet.stt.whisper_service"),
        pytest.raises(InvalidTranscriptionResultError) as caught,
    ):
        service.transcribe(
            make_canonical_wav(tmp_path, frames=frame_count),
            authoritative_duration,
        )

    assert caught.value.validation_rule == "end_beyond_duration_tolerance"
    boundary_log = next(
        message for message in caplog.messages if "Chunk timestamp boundary" in message
    )
    assert f"raw_end_seconds={raw_end}" in boundary_log
    assert f"overrun_seconds={raw_end - authoritative_duration}" in boundary_log
    assert "clamped=False" in boundary_log


def test_chunk_timestamp_clamp_preserves_monotonic_validation(
    tmp_path: Path,
) -> None:
    model = FakeModel(
        [
            SimpleNamespace(start=0.8, end=0.9, text="first"),
            SimpleNamespace(start=0.95, end=1.2, text="second"),
        ]
    )
    service = make_service(
        model,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
    )

    result = service.transcribe(make_canonical_wav(tmp_path), 1.0)

    assert [(segment.start_time, segment.end_time) for segment in result.segments] == [
        (0.8, 0.9),
        (0.95, 1.0),
    ]


def test_chunk_final_end_clamp_rejects_duplicate_interval_below_overlap_tolerance(
    tmp_path: Path,
) -> None:
    model = FakeModel(
        [
            SimpleNamespace(start=0.95, end=1.0, text="first"),
            SimpleNamespace(start=0.95, end=1.2, text="final"),
        ]
    )
    service = make_service(
        model,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
    )

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        service.transcribe(make_canonical_wav(tmp_path), 1.0)

    assert caught.value.validation_rule == "chunk_clamp_duplicate_interval"


def test_chunk_timestamp_nonfinal_overrun_is_rejected(
    tmp_path: Path,
) -> None:
    model = FakeModel(
        [
            SimpleNamespace(start=0.8, end=1.2, text="not final"),
            SimpleNamespace(start=0.9, end=1.0, text="final"),
        ]
    )
    service = make_service(
        model,
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
    )

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        service.transcribe(make_canonical_wav(tmp_path), 1.0)

    assert caught.value.validation_rule == "end_beyond_duration_tolerance"


@pytest.mark.parametrize(
    ("segments", "rule"),
    [
        pytest.param(
            [SimpleNamespace(start=0.8, end=float("inf"), text="final")],
            "end_not_finite",
            id="nonfinite-end",
        ),
        pytest.param(
            [SimpleNamespace(start=-0.1, end=1.2, text="final")],
            "start_negative",
            id="negative-start",
        ),
        pytest.param(
            [
                SimpleNamespace(start=0.6, end=0.7, text="first"),
                SimpleNamespace(start=0.5, end=1.2, text="final"),
            ],
            "start_before_previous_start",
            id="decreasing-start",
        ),
        pytest.param(
            [
                SimpleNamespace(start=0.8, end=1.0, text="first"),
                SimpleNamespace(start=0.8, end=1.2, text="final"),
            ],
            "chunk_clamp_duplicate_interval",
            id="duplicate-timestamp",
        ),
    ],
)
def test_chunk_final_end_clamp_does_not_mask_hostile_timestamps(
    tmp_path: Path,
    segments: list[Any],
    rule: str,
) -> None:
    service = make_service(
        FakeModel(segments),
        chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
    )

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        service.transcribe(make_canonical_wav(tmp_path), 1.0)

    assert caught.value.validation_rule == rule


def test_evaluation_entry_point_preserves_raw_segments_without_clamping(
    tmp_path: Path,
) -> None:
    model = FakeModel([SimpleNamespace(id=7, start=0.0, end=1.4, text="  raw text  ")])

    result = make_service(model).transcribe_for_evaluation(make_audio(tmp_path), 1.0)

    assert result.segments[0].sequence_number == 7
    assert result.segments[0].end == 1.4
    assert result.segments[0].text == "  raw text  "


def test_evaluation_inference_timing_stops_before_model_info_access(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    clock_values = iter([10.0, 12.5])

    def monotonic() -> float:
        events.append("clock")
        return next(clock_values)

    class ObservedInfo:
        @property
        def language(self) -> str:
            events.append("language")
            return "vi"

        @property
        def language_probability(self) -> float:
            events.append("language_probability")
            return 0.9

    monkeypatch.setattr("vietmeet.stt.whisper_service.time.monotonic", monotonic)
    model = FakeModel(info=ObservedInfo())

    result = make_service(model).transcribe_for_evaluation(make_audio(tmp_path), 1.0)

    assert result.inference_seconds == 2.5
    assert events == ["clock", "clock", "language", "language_probability"]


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


def test_legacy_exact_half_second_overrun_accepts_nonbinary_duration_boundary(
    tmp_path: Path,
) -> None:
    duration_seconds = 8_002 / 16_000
    raw_end = duration_seconds + 0.5
    assert raw_end - duration_seconds > 0.5
    model = FakeModel(
        [
            SimpleNamespace(
                start=duration_seconds - 0.1,
                end=raw_end,
                text="final",
            )
        ]
    )

    result = make_service(model).transcribe(make_audio(tmp_path), duration_seconds)

    assert result.segments[0].start_time == duration_seconds - 0.1
    assert result.segments[0].end_time == duration_seconds


def test_legacy_timestamp_overrun_above_half_second_remains_rejected(
    tmp_path: Path,
) -> None:
    model = FakeModel([SimpleNamespace(start=9.0, end=10.5001, text="final")])

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model).transcribe(make_audio(tmp_path), 10.0)

    assert caught.value.validation_rule == "end_beyond_duration_tolerance"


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
    ("field", "rule"),
    [
        ("start", "start_unsupported_type"),
        ("end", "end_unsupported_type"),
        ("probability", "language_probability_unsupported_type"),
        ("vad_duration", "duration_after_vad_unsupported_type"),
        ("chunk_vad_duration", "duration_after_vad_unsupported_type"),
    ],
)
def test_arbitrary_model_float_conversion_errors_are_sanitized_before_progress(
    tmp_path: Path,
    field: str,
    rule: str,
) -> None:
    class ExplodingFloat:
        def __float__(self) -> float:
            raise RuntimeError("private conversion secret")

    exploding = ExplodingFloat()
    segments: list[Any] = [SimpleNamespace(start=0.0, end=1.0, text="speech")]
    info = SimpleNamespace(language="vi", language_probability=0.9)
    overrides: dict[str, object] = {}
    audio = make_audio(tmp_path)
    if field == "start":
        segments[0].start = exploding
    elif field == "end":
        segments[0].end = exploding
    elif field == "probability":
        info.language_probability = exploding
    else:
        segments = []
        info.duration_after_vad = exploding
        overrides["vad_policy"] = VadPolicy(enabled=True)
        if field == "chunk_vad_duration":
            overrides["chunk_policy"] = ChunkPolicy(
                enabled=True,
                max_chunk_seconds=2,
                overlap_seconds=0,
            )
            audio = make_canonical_wav(tmp_path)

    progress: list[tuple[int, int]] = []
    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(FakeModel(segments, info=info), **overrides).transcribe(
            audio,
            1.0,
            on_progress=lambda completed, total: progress.append((completed, total)),
        )

    assert caught.value.validation_rule == rule
    assert str(caught.value) == "The speech-to-text model returned an invalid result."
    assert "private" not in str(caught.value)
    assert progress == []


def test_untrusted_language_is_type_checked_without_truthiness_or_equality(
    tmp_path: Path,
) -> None:
    class HostileLanguage:
        def __bool__(self) -> bool:
            raise RuntimeError("private language truthiness")

        def __eq__(self, _other: object) -> bool:
            raise RuntimeError("private language equality")

    progress: list[tuple[int, int]] = []
    model = FakeModel(info=SimpleNamespace(language=HostileLanguage(), language_probability=0.9))

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(model).transcribe(
            make_audio(tmp_path),
            1.0,
            on_progress=lambda completed, total: progress.append((completed, total)),
        )

    assert caught.value.validation_rule == "language_unsupported_type"
    assert str(caught.value) == "The speech-to-text model returned an invalid result."
    assert "private" not in str(caught.value)
    assert progress == []


@pytest.mark.parametrize(
    ("field", "rule"),
    [
        ("language", "language_unsupported_type"),
        ("text", "text_unsupported_type"),
    ],
)
def test_model_str_subclasses_are_rejected_before_overridden_string_operations(
    tmp_path: Path,
    field: str,
    rule: str,
) -> None:
    class HostileString(str):
        def __len__(self) -> int:
            raise RuntimeError("private string length")

        def strip(self, _chars: str | None = None) -> str:
            raise RuntimeError("private string strip")

    segments: list[Any] = [SimpleNamespace(start=0.0, end=1.0, text="speech")]
    info = SimpleNamespace(language="vi", language_probability=0.9)
    if field == "language":
        info.language = HostileString("vi")
    else:
        segments[0].text = HostileString("speech")
    progress: list[tuple[int, int]] = []

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        make_service(
            FakeModel(segments, info=info),
            chunk_policy=ChunkPolicy(enabled=True, max_chunk_seconds=2, overlap_seconds=0),
        ).transcribe(
            make_canonical_wav(tmp_path),
            1.0,
            on_progress=lambda completed, total: progress.append((completed, total)),
        )

    assert caught.value.validation_rule == rule
    assert str(caught.value) == "The speech-to-text model returned an invalid result."
    assert "private" not in str(caught.value)
    assert progress == []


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
        caplog.at_level(logging.WARNING, logger="vietmeet.stt.whisper_service"),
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
