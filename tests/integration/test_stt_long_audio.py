from __future__ import annotations

import os
import tempfile
import wave
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import vietmeet.stt.whisper_service as whisper_service_module
from vietmeet.stt.chunking import MAX_PLANNED_WINDOWS, plan_wav_chunks
from vietmeet.stt.contracts import ChunkPolicy, TranscriptionOutcome, VadPolicy
from vietmeet.stt.whisper_service import (
    EmptyTranscriptionError,
    InvalidTranscriptionResultError,
    SpeechToTextError,
    SpeechToTextService,
    TranscriptionInferenceError,
)

SAMPLE_RATE = 16_000


def write_wav(path: Path, duration_seconds: float) -> Path:
    frame_count = round(duration_seconds * SAMPLE_RATE)
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SAMPLE_RATE)
        writer.writeframes(b"\x00\x00" * frame_count)
    return path


def write_numbered_frames(path: Path, frame_count: int) -> Path:
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SAMPLE_RATE)
        writer.writeframes(
            b"".join(frame.to_bytes(2, "little", signed=True) for frame in range(frame_count))
        )
    return path


class WindowModel:
    def __init__(
        self,
        outputs: list[tuple[list[Any], Any]] | None = None,
        *,
        inspect: Callable[[Path, int], None] | None = None,
        fail_on_call: int | None = None,
    ) -> None:
        self.outputs = outputs or []
        self.inspect = inspect
        self.fail_on_call = fail_on_call
        self.calls: list[tuple[Path, dict[str, object]]] = []
        self.active = False

    def transcribe(self, audio: str, **kwargs: object) -> tuple[Iterator[Any], Any]:
        assert not self.active, "chunk calls must be sequential and fully consumed"
        call_number = len(self.calls)
        path = Path(audio)
        assert path.is_file()
        if self.inspect is not None:
            self.inspect(path, call_number)
        self.calls.append((path, kwargs))
        if self.fail_on_call == call_number:
            raise RuntimeError(f"private model failure for {audio}")
        segments, info = (
            self.outputs[call_number]
            if self.outputs
            else (
                [SimpleNamespace(start=0.05, end=0.1, text=f"chunk {call_number}")],
                SimpleNamespace(language="vi", language_probability=0.8),
            )
        )
        self.active = True

        def generate() -> Iterator[Any]:
            try:
                yield from segments
            finally:
                self.active = False

        return generate(), info


def service(
    model: WindowModel,
    *,
    vad_policy: VadPolicy | None = None,
    max_chunk_seconds: float = 0.4,
    overlap_seconds: float = 0.1,
    seam_reconciliation_enabled: bool = True,
    seam_reconciliation_vad_merge_gap_ms: int = 0,
    seam_reconciliation_vad_speech_pad_ms: int | None = None,
) -> SpeechToTextService:
    return SpeechToTextService(
        model_size="small",
        device="cpu",
        compute_type="int8",
        language="vi",
        beam_size=5,
        model_factory=lambda *_args, **_kwargs: model,
        cuda_detector=lambda: False,
        vad_policy=vad_policy,
        chunk_policy=ChunkPolicy(
            enabled=True,
            max_chunk_seconds=max_chunk_seconds,
            overlap_seconds=overlap_seconds,
        ),
        seam_reconciliation_enabled=seam_reconciliation_enabled,
        seam_reconciliation_vad_merge_gap_ms=seam_reconciliation_vad_merge_gap_ms,
        seam_reconciliation_vad_speech_pad_ms=seam_reconciliation_vad_speech_pad_ms,
    )


def stub_seam_vad(
    monkeypatch: pytest.MonkeyPatch,
    *intervals_seconds: tuple[float, float],
) -> list[tuple[int, object, int]]:
    """Return deterministic unpadded Silero intervals in canonical PCM frames."""

    observed: list[tuple[int, object, int]] = []

    def fake_get_speech_timestamps(
        pcm_frames: bytes,
        vad_policy: object,
    ) -> list[dict[str, int]]:
        observed.append((len(pcm_frames) // 2, vad_policy, SAMPLE_RATE))
        return [
            {
                "start": round(start_seconds * SAMPLE_RATE),
                "end": round(end_seconds * SAMPLE_RATE),
            }
            for start_seconds, end_seconds in intervals_seconds
        ]

    monkeypatch.setattr(
        whisper_service_module,
        "_bundled_silero_speech_timestamps",
        fake_get_speech_timestamps,
        raising=False,
    )
    return observed


def test_chunk_files_are_bounded_canonical_and_removed_after_each_call(tmp_path: Path) -> None:
    observed_frames: list[int] = []
    observed_paths: list[Path] = []

    def inspect(path: Path, _index: int) -> None:
        assert all(not previous_path.exists() for previous_path in observed_paths)
        observed_paths.append(path)
        with wave.open(str(path), "rb") as reader:
            assert reader.getparams()[:4] == (1, 2, SAMPLE_RATE, 6_400)
            observed_frames.append(reader.getnframes())

    model = WindowModel(inspect=inspect)

    result = service(model).transcribe(write_wav(tmp_path / "long.wav", 1.0), 1.0)

    assert observed_frames == [6_400, 6_400, 6_400]
    assert all(not path.exists() for path in observed_paths)
    assert result.duration_seconds == 1.0


@pytest.mark.parametrize(
    ("caller_duration", "max_chunk_seconds"),
    [
        (1.0 - (1 / SAMPLE_RATE), 2.0),
        (1.0 + (1 / SAMPLE_RATE), 1.0),
    ],
)
def test_source_frame_count_is_authoritative_for_chunk_planning_and_result_duration(
    tmp_path: Path,
    caller_duration: float,
    max_chunk_seconds: float,
) -> None:
    observed_frames: list[int] = []

    def inspect(path: Path, _index: int) -> None:
        with wave.open(str(path), "rb") as reader:
            observed_frames.append(reader.getnframes())

    model = WindowModel(inspect=inspect)

    result = service(
        model,
        max_chunk_seconds=max_chunk_seconds,
        overlap_seconds=0,
    ).transcribe(
        write_wav(tmp_path / "exact.wav", 1.0),
        caller_duration,
    )

    assert observed_frames == [SAMPLE_RATE]
    assert len(model.calls) == 1
    assert result.duration_seconds == 1.0


@pytest.mark.parametrize(
    ("frame_count", "max_chunk_seconds", "overlap_seconds"),
    [
        (7, 3 / SAMPLE_RATE, 1 / SAMPLE_RATE),
        (17, 4.2 / SAMPLE_RATE, 1.2 / SAMPLE_RATE),
        (80, 6.451847413346684e-05, 7.315925739872916e-07),
    ],
)
def test_service_uses_exact_frame_plans_without_phantom_windows(
    tmp_path: Path,
    frame_count: int,
    max_chunk_seconds: float,
    overlap_seconds: float,
) -> None:
    policy = ChunkPolicy(
        enabled=True,
        max_chunk_seconds=max_chunk_seconds,
        overlap_seconds=overlap_seconds,
    )
    plans = plan_wav_chunks(frame_count, SAMPLE_RATE, policy)
    outputs = [
        (
            [],
            SimpleNamespace(
                language="vi",
                language_probability=0.8,
                duration_after_vad=0.0,
            ),
        )
        for _plan in plans
    ]
    observed_ranges: list[tuple[int, int]] = []

    def inspect(path: Path, _index: int) -> None:
        with wave.open(str(path), "rb") as reader:
            payload = reader.readframes(reader.getnframes())
        samples = [
            int.from_bytes(payload[offset : offset + 2], "little", signed=True)
            for offset in range(0, len(payload), 2)
        ]
        observed_ranges.append((samples[0], samples[-1] + 1))

    model = WindowModel(outputs, inspect=inspect)
    progress: list[tuple[int, int]] = []

    result = service(
        model,
        vad_policy=VadPolicy(enabled=True),
        max_chunk_seconds=max_chunk_seconds,
        overlap_seconds=overlap_seconds,
    ).transcribe(
        write_numbered_frames(tmp_path / "grid.wav", frame_count),
        frame_count / SAMPLE_RATE,
        on_progress=lambda done, total: progress.append((done, total)),
    )

    expected_ranges = [(plan.start_frame, plan.end_frame) for plan in plans]
    assert observed_ranges == expected_ranges
    assert observed_ranges[-1][1] == frame_count
    assert len(model.calls) == len(plans)
    assert progress == [(index, len(plans)) for index in range(1, len(plans) + 1)]
    assert result.duration_seconds == frame_count / SAMPLE_RATE
    assert result.outcome is TranscriptionOutcome.NO_SPEECH


def test_service_sanitizes_frame_plan_above_window_cap_before_model_or_progress(
    tmp_path: Path,
) -> None:
    model = WindowModel()
    progress: list[tuple[int, int]] = []

    with pytest.raises(SpeechToTextError) as caught:
        service(
            model,
            max_chunk_seconds=1 / SAMPLE_RATE,
            overlap_seconds=0,
        ).transcribe(
            write_wav(
                tmp_path / "above-cap.wav",
                (MAX_PLANNED_WINDOWS + 1) / SAMPLE_RATE,
            ),
            (MAX_PLANNED_WINDOWS + 1) / SAMPLE_RATE,
            on_progress=lambda done, total: progress.append((done, total)),
        )

    assert isinstance(caught.value, InvalidTranscriptionResultError)
    assert caught.value.validation_rule == "chunk_plan_invalid"
    assert str(caught.value) == "The speech-to-text model returned an invalid result."
    assert "too many" not in str(caught.value)
    assert model.calls == []
    assert progress == []


def test_chunk_model_failure_cleans_temporary_file_and_keeps_truthful_progress(
    tmp_path: Path,
) -> None:
    model = WindowModel(fail_on_call=1)
    progress: list[tuple[int, int]] = []
    merge_started: list[bool] = []

    with pytest.raises(TranscriptionInferenceError) as caught:
        service(model).transcribe(
            write_wav(tmp_path / "long.wav", 1.0),
            1.0,
            on_progress=lambda done, total: progress.append((done, total)),
            on_merge_start=lambda: merge_started.append(True),
        )

    assert "private" not in str(caught.value)
    assert progress == [(1, 3)]
    assert merge_started == []
    assert all(not path.exists() for path, _kwargs in model.calls)


def test_callback_failure_stops_chunking_and_cleans_temporary_file(tmp_path: Path) -> None:
    model = WindowModel()

    def fail_progress(_done: int, _total: int) -> None:
        raise RuntimeError("progress store unavailable")

    with pytest.raises(RuntimeError, match="progress store unavailable"):
        service(model).transcribe(
            write_wav(tmp_path / "long.wav", 1.0),
            1.0,
            on_progress=fail_progress,
        )

    assert len(model.calls) == 1
    assert all(not path.exists() for path, _kwargs in model.calls)


def test_temporary_directory_creation_error_is_sanitized_before_model_or_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_mkdtemp(*_args: object, **_kwargs: object) -> str:
        raise OSError("private temp root and path")

    monkeypatch.setattr("vietmeet.stt.whisper_service.tempfile.mkdtemp", fail_mkdtemp)
    model = WindowModel()
    progress: list[tuple[int, int]] = []

    with pytest.raises(SpeechToTextError) as caught:
        service(model, max_chunk_seconds=2, overlap_seconds=0).transcribe(
            write_wav(tmp_path / "mkdtemp.wav", 1.0),
            1.0,
            on_progress=lambda done, total: progress.append((done, total)),
        )

    assert type(caught.value).__name__ == "TemporaryAudioStorageError"
    assert str(caught.value) == "Temporary speech-to-text audio storage failed."
    assert "private" not in str(caught.value)
    assert str(tmp_path) not in str(caught.value)
    assert model.calls == []
    assert progress == []


@pytest.mark.parametrize("failure_stage", ["open", "writeframes"])
def test_chunk_wav_storage_error_is_sanitized_and_created_directory_is_removed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_stage: str,
) -> None:
    audio = write_wav(tmp_path / "storage.wav", 1.0)
    created_directories: list[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def observed_mkdtemp(*args: object, **kwargs: object) -> str:
        directory = real_mkdtemp(*args, **kwargs)  # type: ignore[arg-type]
        created_directories.append(Path(directory))
        return directory

    monkeypatch.setattr("vietmeet.stt.whisper_service.tempfile.mkdtemp", observed_mkdtemp)
    if failure_stage == "open":
        real_wave_open = wave.open

        def fail_chunk_writer_open(file: Any, mode: str | None = None) -> Any:
            if mode == "wb":
                raise OSError("private chunk writer path")
            return real_wave_open(file, mode)

        monkeypatch.setattr("vietmeet.stt.whisper_service.wave.open", fail_chunk_writer_open)
    else:

        def fail_writeframes(_writer: wave.Wave_write, _frames: bytes) -> None:
            raise OSError("private chunk payload path")

        monkeypatch.setattr(wave.Wave_write, "writeframes", fail_writeframes)

    model = WindowModel()
    progress: list[tuple[int, int]] = []

    with pytest.raises(SpeechToTextError) as caught:
        service(model, max_chunk_seconds=2, overlap_seconds=0).transcribe(
            audio,
            1.0,
            on_progress=lambda done, total: progress.append((done, total)),
        )

    assert type(caught.value).__name__ == "TemporaryAudioStorageError"
    assert str(caught.value) == "Temporary speech-to-text audio storage failed."
    assert "private" not in str(caught.value)
    assert str(tmp_path) not in str(caught.value)
    assert model.calls == []
    assert progress == []
    assert len(created_directories) == 1
    assert not created_directories[0].exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows locks open chunk files")
@pytest.mark.parametrize("fail_on_call", [None, 0])
def test_windows_cleanup_failure_is_safe_and_retried_before_a_later_chunk_run(
    tmp_path: Path,
    fail_on_call: int | None,
) -> None:
    held_handles: list[Any] = []
    temporary_directories: list[Path] = []

    def hold_chunk_open(path: Path, _index: int) -> None:
        temporary_directories.append(path.parent)
        held_handles.append(path.open("rb"))

    progress: list[tuple[int, int]] = []
    model = WindowModel(inspect=hold_chunk_open, fail_on_call=fail_on_call)

    with pytest.raises(SpeechToTextError) as caught:
        service(model, max_chunk_seconds=2, overlap_seconds=0).transcribe(
            write_wav(tmp_path / "locked.wav", 1.0),
            1.0,
            on_progress=lambda done, total: progress.append((done, total)),
        )

    assert type(caught.value).__name__ == "TemporaryAudioCleanupError"
    assert str(caught.value) == "Temporary speech-to-text audio cleanup failed."
    assert str(tmp_path) not in str(caught.value)
    assert progress == []
    assert temporary_directories[0].exists()

    for handle in held_handles:
        handle.close()

    service(WindowModel(), max_chunk_seconds=2, overlap_seconds=0).transcribe(
        write_wav(tmp_path / "retry.wav", 1.0),
        1.0,
    )

    assert not temporary_directories[0].exists()


def test_chunk_calls_use_exact_non_vad_kwargs_and_ordered_progress(tmp_path: Path) -> None:
    model = WindowModel()
    progress: list[tuple[int, int]] = []

    service(model).transcribe(
        write_wav(tmp_path / "long.wav", 1.0),
        1.0,
        on_progress=lambda done, total: progress.append((done, total)),
    )

    assert progress == [(1, 3), (2, 3), (3, 3)]
    assert [kwargs for _path, kwargs in model.calls] == [
        {
            "language": "vi",
            "beam_size": 5,
            "vad_filter": False,
            "word_timestamps": False,
        }
    ] * 3


def test_chunk_calls_use_exact_vad_kwargs(tmp_path: Path) -> None:
    policy = VadPolicy(
        enabled=True,
        threshold=0.61,
        min_speech_duration_ms=125,
        min_silence_duration_ms=825,
        speech_pad_ms=275,
    )
    model = WindowModel()

    service(model, vad_policy=policy).transcribe(write_wav(tmp_path / "long.wav", 1.0), 1.0)

    assert [kwargs for _path, kwargs in model.calls] == [
        {
            "language": "vi",
            "beam_size": 5,
            "vad_filter": True,
            "word_timestamps": False,
            "vad_parameters": {
                "threshold": 0.61,
                "min_speech_duration_ms": 125,
                "min_silence_duration_ms": 825,
                "speech_pad_ms": 275,
            },
        }
    ] * 3


def test_chunk_diagnostics_reuse_canonical_plan_and_direct_model_timings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = WindowModel()
    clock = iter([1.0, 1.1, 2.0, 2.2, 3.0, 3.3])
    monkeypatch.setattr(whisper_service_module.time, "monotonic", lambda: next(clock))
    stt = service(model)

    result = stt.transcribe(write_wav(tmp_path / "diagnostics.wav", 1.0), 1.0)

    diagnostics = stt.last_transcription_diagnostics
    assert diagnostics is not None
    assert tuple(
        (window.sequence_number, window.start_seconds, window.end_seconds)
        for window in diagnostics.chunk_windows
    ) == ((0, 0.0, 0.4), (1, 0.3, 0.7), (2, 0.6, 1.0))
    assert diagnostics.model_call_seconds == pytest.approx((0.1, 0.2, 0.3))
    assert diagnostics.primary_vad_intervals is None
    assert diagnostics.primary_vad_provenance == "backend_does_not_expose_primary_vad_intervals"
    assert diagnostics.seam_reconciliation is None
    assert result.inference_seconds == pytest.approx(sum(diagnostics.model_call_seconds))


def test_offsets_are_restored_and_final_segment_is_clamped(tmp_path: Path) -> None:
    outputs = [
        (
            [SimpleNamespace(start=0.1, end=0.2, text="first")],
            SimpleNamespace(language="vi", language_probability=0.5),
        ),
        (
            [SimpleNamespace(start=0.4, end=0.5, text="middle")],
            SimpleNamespace(language="vi", language_probability=0.6),
        ),
        (
            [SimpleNamespace(start=0.3, end=0.55, text="final")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
    ]

    result = service(WindowModel(outputs), max_chunk_seconds=0.6, overlap_seconds=0.1).transcribe(
        write_wav(tmp_path / "long.wav", 1.5),
        1.5,
    )

    observed_segments = [
        (segment.start_time, segment.end_time, segment.text) for segment in result.segments
    ]
    assert observed_segments == [
        (0.1, 0.2, "first"),
        (0.9, 1.0, "middle"),
        (1.3, 1.5, "final"),
    ]


def test_exact_one_second_chunk_overrun_keeps_absolute_offset_bounded(
    tmp_path: Path,
) -> None:
    outputs = [
        (
            [],
            SimpleNamespace(language="vi", language_probability=0.5),
        ),
        (
            [SimpleNamespace(start=0.5, end=2.0, text="final")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
    ]

    result = service(
        WindowModel(outputs),
        max_chunk_seconds=2.0,
        overlap_seconds=0,
    ).transcribe(
        write_wav(tmp_path / "long.wav", 3.0),
        3.0,
    )

    assert [
        (segment.start_time, segment.end_time, segment.text) for segment in result.segments
    ] == [(2.5, 3.0, "final")]
    assert result.segments[-1].end_time <= result.duration_seconds


def test_seam_duplicate_prefers_farthest_edge_and_nonoverlap_repeat_is_kept(
    tmp_path: Path,
) -> None:
    outputs = [
        (
            [
                SimpleNamespace(start=0.1, end=0.4, text="repeat"),
                SimpleNamespace(start=0.8, end=1.49, text=" seam "),
            ],
            SimpleNamespace(language="en", language_probability=0.5),
        ),
        (
            [
                SimpleNamespace(start=0.35, end=1.49, text="seam"),
                SimpleNamespace(start=1.6, end=1.8, text="repeat"),
            ],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
    ]

    result = service(WindowModel(outputs), max_chunk_seconds=2.0, overlap_seconds=1.0).transcribe(
        write_wav(tmp_path / "long.wav", 3.0),
        3.0,
    )

    observed_segments = [
        (segment.start_time, segment.end_time, segment.text) for segment in result.segments
    ]
    assert observed_segments == [
        (0.1, 0.4, "repeat"),
        (1.35, 2.49, "seam"),
        (2.6, 2.8, "repeat"),
    ]
    assert result.language == "vi"
    assert result.language_probability == 0.9


def test_distinct_ambiguous_overlap_is_sanitized_after_truthful_progress(tmp_path: Path) -> None:
    outputs = [
        (
            [SimpleNamespace(start=0.8, end=1.49, text="alpha")],
            SimpleNamespace(language="vi", language_probability=0.5),
        ),
        (
            [SimpleNamespace(start=0.35, end=1.0, text="beta")],
            SimpleNamespace(language="vi", language_probability=0.6),
        ),
    ]
    progress: list[tuple[int, int]] = []
    merge_started: list[bool] = []

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        service(
            WindowModel(outputs),
            max_chunk_seconds=2.0,
            overlap_seconds=1.0,
            seam_reconciliation_enabled=False,
        ).transcribe(
            write_wav(tmp_path / "long.wav", 3.0),
            3.0,
            on_progress=lambda done, total: progress.append((done, total)),
            on_merge_start=lambda: merge_started.append(True),
        )

    assert caught.value.validation_rule == "chunk_merge_ambiguous_overlap"
    assert str(caught.value) == "The speech-to-text model returned an invalid result."
    assert progress == [(1, 2), (2, 2)]
    assert merge_started == [True]


def test_secondary_decode_anchors_whisper_timestamps_after_leading_silence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = [
        (
            [SimpleNamespace(start=1.1, end=1.8, text="short hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.2, text="expanded hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
        (
            [SimpleNamespace(start=0.0, end=0.4, text="anchored phrase")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
        (
            [SimpleNamespace(start=0.1, end=0.5, text="direct phrase")],
            SimpleNamespace(language="vi", language_probability=0.95),
        ),
    ]
    observed_vad = stub_seam_vad(monkeypatch, (0.8, 1.3))
    model = WindowModel(outputs)
    stt = service(
        model,
        max_chunk_seconds=2.0,
        overlap_seconds=1.0,
        seam_reconciliation_vad_speech_pad_ms=0,
    )

    result = stt.transcribe(write_wav(tmp_path / "leading-silence.wav", 3.0), 3.0)

    assert [segment.text for segment in result.segments] == ["anchored phrase"]
    assert result.segments[0].start_time == pytest.approx(1.3)
    assert result.segments[0].end_time == pytest.approx(1.7)
    assert len(observed_vad) == 1
    assert observed_vad[0][0] == 2 * SAMPLE_RATE
    assert observed_vad[0][2] == SAMPLE_RATE
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    snapshot = stt.last_transcription_diagnostics
    assert snapshot is not None
    assert snapshot.seam_reconciliation is diagnostics
    assert len(observed_vad) == 1
    assert diagnostics.final_validation_succeeded is True
    assert len(diagnostics.speech_intervals) == 1
    interval = diagnostics.speech_intervals[0]
    assert (interval.secondary_window_start, interval.secondary_window_end) == (0.5, 2.5)
    assert (interval.secondary_window_start_frame, interval.secondary_window_end_frame) == (
        8_000,
        40_000,
    )
    assert interval.detected_unpadded_intervals_relative == ((0.8, 1.3),)
    assert (interval.unpadded_start, interval.unpadded_end) == (1.3, 1.8)
    assert (interval.padded_start_relative, interval.padded_end_relative) == (0.8, 1.3)
    assert (interval.padded_start, interval.padded_end) == (1.3, 1.8)
    assert interval.cropped_duration == pytest.approx(0.5)
    assert interval.raw_whisper_timestamps == ((0.0, 0.4),)
    assert interval.final_absolute_timestamps[0] == pytest.approx((1.3, 1.7))

    stt.chunk_policy = ChunkPolicy(enabled=False)
    direct = stt.transcribe(write_wav(tmp_path / "direct.wav", 1.0), 1.0)

    assert [segment.text for segment in direct.segments] == ["direct phrase"]
    assert stt.last_seam_reconciliation_diagnostics is diagnostics
    direct_diagnostics = stt.last_transcription_diagnostics
    assert direct_diagnostics is not None
    assert direct_diagnostics.seam_reconciliation is None


def test_secondary_decode_anchors_raw_zero_to_two_seconds_after_leading_silence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = [
        (
            [SimpleNamespace(start=2.1, end=3.8, text="short hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.8, text="expanded hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
        (
            [SimpleNamespace(start=0.0, end=2.0, text="anchored phrase")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
    ]
    stub_seam_vad(monkeypatch, (1.0, 3.5))
    model = WindowModel(outputs)
    stt = service(
        model,
        max_chunk_seconds=4.0,
        overlap_seconds=2.0,
        seam_reconciliation_vad_speech_pad_ms=0,
    )

    result = stt.transcribe(write_wav(tmp_path / "leading-silence-two-seconds.wav", 6.0), 6.0)

    assert [
        (segment.start_time, segment.end_time, segment.text) for segment in result.segments
    ] == [(2.0, 4.0, "anchored phrase")]
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    interval = diagnostics.speech_intervals[0]
    assert (interval.secondary_window_start, interval.secondary_window_end) == (1.0, 5.0)
    assert interval.detected_unpadded_intervals_relative == ((1.0, 3.5),)
    assert interval.raw_whisper_timestamps == ((0.0, 2.0),)
    assert interval.final_absolute_timestamps == ((2.0, 4.0),)


def test_separated_secondary_speech_intervals_are_decoded_independently_and_ordered(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = [
        (
            [SimpleNamespace(start=1.1, end=1.8, text="short hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.2, text="expanded hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
        (
            [SimpleNamespace(start=0.0, end=0.2, text="before silence")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
        (
            [SimpleNamespace(start=0.0, end=0.25, text="after silence")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
    ]
    stub_seam_vad(monkeypatch, (0.6, 0.9), (1.4, 1.8))
    model = WindowModel(outputs)
    stt = service(
        model,
        max_chunk_seconds=2.0,
        overlap_seconds=1.0,
        seam_reconciliation_vad_speech_pad_ms=0,
    )

    result = stt.transcribe(write_wav(tmp_path / "separated-speech.wav", 3.0), 3.0)

    assert len(model.calls) == 4
    assert [call[1]["vad_filter"] for call in model.calls] == [False, False, False, False]
    assert [
        (segment.start_time, segment.end_time, segment.text) for segment in result.segments
    ] == [
        (1.1, 1.3, "before silence"),
        (1.9, 2.15, "after silence"),
    ]
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    assert [(item.unpadded_start, item.unpadded_end) for item in diagnostics.speech_intervals] == [
        (1.1, 1.4),
        (1.9, 2.3),
    ]


def test_secondary_vad_padding_is_bounded_and_overlapping_padded_crops_merge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = [
        (
            [SimpleNamespace(start=1.1, end=1.8, text="short hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.2, text="expanded hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
        (
            [SimpleNamespace(start=0.1, end=0.5, text="padded crop")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
    ]
    stub_seam_vad(monkeypatch, (0.05, 0.2), (0.4, 0.55))
    model = WindowModel(outputs)
    stt = service(
        model,
        max_chunk_seconds=2.0,
        overlap_seconds=1.0,
        seam_reconciliation_vad_speech_pad_ms=200,
    )

    stt.transcribe(write_wav(tmp_path / "bounded-padding.wav", 3.0), 3.0)

    assert len(model.calls) == 3
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    assert len(diagnostics.speech_intervals) == 1
    interval = diagnostics.speech_intervals[0]
    assert interval.detected_unpadded_intervals == ((0.55, 0.7), (0.9, 1.05))
    assert (interval.padded_start, interval.padded_end) == (0.5, 1.25)
    assert interval.cropped_duration == pytest.approx(0.75)


def test_secondary_vad_no_speech_fails_safely_without_whisper_decode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = [
        (
            [SimpleNamespace(start=1.1, end=1.8, text="short")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.2, text="expanded")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
    ]
    stub_seam_vad(monkeypatch)
    model = WindowModel(outputs)
    stt = service(model, max_chunk_seconds=2.0, overlap_seconds=1.0)

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        stt.transcribe(write_wav(tmp_path / "secondary-silence.wav", 3.0), 3.0)

    assert caught.value.validation_rule == "chunk_seam_reconciliation_no_speech"
    assert len(model.calls) == 2
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    assert diagnostics.failure_reason == "secondary_vad_no_speech"
    assert diagnostics.speech_intervals == ()
    assert diagnostics.final_validation_succeeded is False


def test_ambiguous_seam_is_redecoded_once_without_vad_and_offsets_are_restored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_seam_vad(monkeypatch, (0.0, 2.0))
    outputs = [
        (
            [
                SimpleNamespace(start=0.1, end=0.3, text="unrelated before"),
                SimpleNamespace(start=1.1, end=1.8, text="same utterance short"),
            ],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [
                SimpleNamespace(start=0.4, end=1.2, text="same utterance expanded"),
                SimpleNamespace(start=1.4, end=1.6, text="unrelated after"),
            ],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
        (
            [SimpleNamespace(start=0.8, end=1.2, text="canonical seam utterance")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
    ]
    observed_frames: list[int] = []

    def inspect(path: Path, call_number: int) -> None:
        if call_number == 2:
            with wave.open(str(path), "rb") as reader:
                observed_frames.append(reader.getnframes())

    model = WindowModel(outputs, inspect=inspect)
    clock = iter([0.0, 0.2, 1.0, 1.3, 2.0, 2.4, 3.0, 3.4])
    monkeypatch.setattr("vietmeet.stt.whisper_service.time.monotonic", lambda: next(clock))
    progress: list[tuple[int, int]] = []

    stt = service(
        model,
        vad_policy=VadPolicy(enabled=True),
        max_chunk_seconds=2.0,
        overlap_seconds=1.0,
    )
    result = stt.transcribe(
        write_wav(tmp_path / "seam.wav", 3.0),
        3.0,
        on_progress=lambda done, total: progress.append((done, total)),
    )

    assert progress == [(1, 2), (2, 2)]
    assert len(model.calls) == 3
    assert observed_frames == [2 * SAMPLE_RATE]
    assert model.calls[0][1]["vad_filter"] is True
    assert model.calls[1][1]["vad_filter"] is True
    assert model.calls[2][1] == {
        "language": "vi",
        "beam_size": 5,
        "vad_filter": False,
        "word_timestamps": False,
    }
    assert [
        (segment.start_time, segment.end_time, segment.text) for segment in result.segments
    ] == [
        (0.1, 0.3, "unrelated before"),
        (1.3, 1.7, "canonical seam utterance"),
        (2.4, 2.6, "unrelated after"),
    ]
    assert result.inference_seconds == pytest.approx(1.3)
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    assert diagnostics.implicated_seams == (1.5,)
    assert diagnostics.secondary_window_boundaries == ((0.5, 2.5),)
    assert diagnostics.vad_inference_seconds == pytest.approx(0.4)
    assert diagnostics.whisper_inference_seconds == pytest.approx(0.4)
    assert diagnostics.secondary_inference_seconds == pytest.approx(0.8)
    assert diagnostics.succeeded is True
    assert diagnostics.failure_reason is None
    assert len(diagnostics.removed_primary_candidates) == 2
    assert len(diagnostics.inserted_secondary_candidates) == 1


def test_secondary_decode_failure_is_safe_and_is_not_retried(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_seam_vad(monkeypatch, (0.0, 2.0))
    outputs = [
        (
            [SimpleNamespace(start=1.1, end=1.8, text="short")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.2, text="expanded")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
    ]
    model = WindowModel(outputs, fail_on_call=2)
    stt = service(model, max_chunk_seconds=2.0, overlap_seconds=1.0)

    with pytest.raises(TranscriptionInferenceError):
        stt.transcribe(write_wav(tmp_path / "failure.wav", 3.0), 3.0)

    assert len(model.calls) == 3
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    snapshot = stt.last_transcription_diagnostics
    assert snapshot is not None
    assert snapshot.seam_reconciliation is diagnostics
    assert diagnostics.succeeded is False
    assert diagnostics.failure_reason == "secondary_decode_failed"
    assert len(diagnostics.speech_intervals) == 1
    interval = diagnostics.speech_intervals[0]
    assert (interval.secondary_window_start, interval.secondary_window_end) == (0.5, 2.5)
    assert interval.detected_unpadded_intervals_relative == ((0.0, 2.0),)
    assert interval.detected_unpadded_intervals == ((0.5, 2.5),)
    assert (interval.padded_start_relative, interval.padded_end_relative) == (0.0, 2.0)
    assert (interval.padded_start, interval.padded_end) == (0.5, 2.5)
    assert interval.cropped_duration == pytest.approx(2.0)
    assert interval.raw_whisper_timestamps == ()
    assert interval.final_absolute_timestamps == ()


def test_secondary_validation_failure_retains_raw_and_planned_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_seam_vad(monkeypatch, (0.25, 1.75))
    outputs = [
        (
            [SimpleNamespace(start=1.1, end=1.8, text="short")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.2, text="expanded")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
        (
            [SimpleNamespace(start=-0.1, end=0.4, text="invalid secondary")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
    ]
    model = WindowModel(outputs)
    stt = service(
        model,
        max_chunk_seconds=2.0,
        overlap_seconds=1.0,
        seam_reconciliation_vad_speech_pad_ms=0,
    )

    with pytest.raises(InvalidTranscriptionResultError) as caught:
        stt.transcribe(write_wav(tmp_path / "invalid-secondary.wav", 3.0), 3.0)

    assert caught.value.validation_rule == "start_negative"
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    assert diagnostics.failure_reason == "secondary_decode_failed"
    assert len(diagnostics.speech_intervals) == 1
    interval = diagnostics.speech_intervals[0]
    assert (interval.secondary_window_start, interval.secondary_window_end) == (0.5, 2.5)
    assert interval.detected_unpadded_intervals_relative == ((0.25, 1.75),)
    assert interval.detected_unpadded_intervals == ((0.75, 2.25),)
    assert (interval.padded_start_relative, interval.padded_end_relative) == (0.25, 1.75)
    assert (interval.padded_start, interval.padded_end) == (0.75, 2.25)
    assert interval.cropped_duration == pytest.approx(1.5)
    assert interval.raw_whisper_timestamps == ((-0.1, 0.4),)
    assert interval.final_absolute_timestamps == ()


def test_first_secondary_crop_failure_retains_every_planned_interval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_seam_vad(monkeypatch, (0.2, 0.5), (1.2, 1.6))
    outputs = [
        (
            [SimpleNamespace(start=1.1, end=1.8, text="short")],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.2, text="expanded")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
    ]
    model = WindowModel(outputs, fail_on_call=2)
    stt = service(
        model,
        max_chunk_seconds=2.0,
        overlap_seconds=1.0,
        seam_reconciliation_vad_speech_pad_ms=0,
    )

    with pytest.raises(TranscriptionInferenceError):
        stt.transcribe(write_wav(tmp_path / "first-crop-failure.wav", 3.0), 3.0)

    assert len(model.calls) == 3
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    assert diagnostics.failure_reason == "secondary_decode_failed"
    assert [
        (interval.unpadded_start, interval.unpadded_end)
        for interval in diagnostics.speech_intervals
    ] == [(0.7, 1.0), (1.7, 2.1)]
    assert [
        (interval.padded_start, interval.padded_end) for interval in diagnostics.speech_intervals
    ] == [(0.7, 1.0), (1.7, 2.1)]
    assert [interval.cropped_duration for interval in diagnostics.speech_intervals] == [
        pytest.approx(0.3),
        pytest.approx(0.4),
    ]
    assert all(
        interval.raw_whisper_timestamps == () and interval.final_absolute_timestamps == ()
        for interval in diagnostics.speech_intervals
    )


def test_secondary_reconciliation_replaces_newly_overlapping_primary_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_seam_vad(monkeypatch, (0.0, 2.0))
    outputs = [
        (
            [
                SimpleNamespace(start=0.1, end=1.2, text="unrelated"),
                SimpleNamespace(start=1.15, end=1.75, text="short"),
            ],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.2, text="expanded")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.0, text="secondary")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
    ]
    model = WindowModel(outputs)
    stt = service(model, max_chunk_seconds=2.0, overlap_seconds=1.0)

    result = stt.transcribe(write_wav(tmp_path / "expanded-reconciliation.wav", 3.0), 3.0)

    assert [segment.text for segment in result.segments] == ["secondary"]
    assert len(model.calls) == 3
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    assert diagnostics.succeeded is True
    assert diagnostics.failure_reason is None
    assert {
        (candidate.chunk_sequence_number, candidate.source_sequence_number)
        for candidate in diagnostics.removed_primary_candidates
    } == {(0, 0), (0, 1), (1, 0)}


def test_one_combined_secondary_region_replaces_segment_spanning_two_seams(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_seam_vad(monkeypatch, (0.0, 3.0))
    outputs = [
        (
            [
                SimpleNamespace(start=0.05, end=0.1, text="intro"),
                SimpleNamespace(start=0.2, end=1.9, text="first broad hypothesis"),
            ],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [SimpleNamespace(start=0.4, end=1.8, text="multi seam broad hypothesis")],
            SimpleNamespace(language="vi", language_probability=0.8),
        ),
        (
            [
                SimpleNamespace(start=0.4, end=1.6, text="last broad hypothesis"),
                SimpleNamespace(start=1.8, end=1.9, text="final"),
            ],
            SimpleNamespace(language="vi", language_probability=0.7),
        ),
        (
            [
                SimpleNamespace(start=0.6, end=0.9, text="crossing first seam"),
                SimpleNamespace(start=1.8, end=2.0, text="immediately before"),
                SimpleNamespace(start=2.05, end=2.3, text="immediately after"),
            ],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
    ]
    model = WindowModel(outputs)
    stt = service(model, max_chunk_seconds=2.0, overlap_seconds=1.0)

    result = stt.transcribe(write_wav(tmp_path / "two-seams.wav", 4.0), 4.0)

    assert len(model.calls) == 4
    assert [segment.text for segment in result.segments] == [
        "intro",
        "crossing first seam",
        "immediately before",
        "immediately after",
        "final",
    ]
    assert len({segment.text.casefold() for segment in result.segments}) == len(result.segments)
    assert all(
        left.end_time <= right.start_time
        for left, right in zip(result.segments, result.segments[1:], strict=False)
    )
    assert all(0 <= segment.start_time < segment.end_time <= 4.0 for segment in result.segments)
    diagnostics = stt.last_seam_reconciliation_diagnostics
    assert diagnostics is not None
    assert diagnostics.implicated_seams == (1.5, 2.5)
    assert diagnostics.secondary_window_boundaries == ((0.5, 3.5),)
    assert len(diagnostics.removed_primary_candidates) == 3
    assert len(diagnostics.inserted_secondary_candidates) == 3


def test_non_vad_empty_windows_are_allowed_but_all_empty_remains_legacy_error(
    tmp_path: Path,
) -> None:
    empty = ([], SimpleNamespace(language="vi", language_probability=0.3))
    speech = (
        [SimpleNamespace(start=0.05, end=0.1, text="speech")],
        SimpleNamespace(language="vi", language_probability=0.7),
    )
    mixed = service(WindowModel([empty, speech, empty])).transcribe(
        write_wav(tmp_path / "mixed.wav", 1.0),
        1.0,
    )
    assert [segment.text for segment in mixed.segments] == ["speech"]

    with pytest.raises(EmptyTranscriptionError):
        service(WindowModel([empty, empty, empty])).transcribe(
            write_wav(tmp_path / "empty.wav", 1.0),
            1.0,
        )


def test_vad_verified_silent_windows_are_allowed_and_all_silent_is_no_speech(
    tmp_path: Path,
) -> None:
    silent = (
        [],
        SimpleNamespace(language="en", language_probability=0.4, duration_after_vad=0.0),
    )
    speech = (
        [SimpleNamespace(start=0.05, end=0.1, text="speech")],
        SimpleNamespace(language="vi", language_probability=0.7),
    )
    mixed = service(WindowModel([silent, speech, silent]), vad_policy=VadPolicy(enabled=True))
    assert mixed.transcribe(write_wav(tmp_path / "mixed.wav", 1.0), 1.0).outcome is (
        TranscriptionOutcome.TRANSCRIBED
    )

    all_silent = service(
        WindowModel([silent, silent, silent]),
        vad_policy=VadPolicy(enabled=True),
    ).transcribe(write_wav(tmp_path / "silent.wav", 1.0), 1.0)
    assert all_silent.outcome is TranscriptionOutcome.NO_SPEECH
    assert all_silent.language == "vi"
    assert all_silent.segments == []


@pytest.mark.parametrize(
    ("info", "rule", "exception_type"),
    [
        (
            SimpleNamespace(language="vi", language_probability=0.5),
            "duration_after_vad_missing",
            InvalidTranscriptionResultError,
        ),
        (
            SimpleNamespace(language="vi", language_probability=0.5, duration_after_vad=-0.1),
            "duration_after_vad_negative",
            InvalidTranscriptionResultError,
        ),
        (
            SimpleNamespace(language="vi", language_probability=0.5, duration_after_vad=0.1),
            "all_segments_empty",
            EmptyTranscriptionError,
        ),
    ],
)
def test_vad_empty_window_requires_verified_silence(
    tmp_path: Path,
    info: Any,
    rule: str,
    exception_type: type[Exception],
) -> None:
    model = WindowModel([([], info)])

    with pytest.raises(exception_type) as caught:
        service(model, vad_policy=VadPolicy(enabled=True), max_chunk_seconds=2).transcribe(
            write_wav(tmp_path / "audio.wav", 1.0),
            1.0,
        )

    assert caught.value.validation_rule == rule


def test_inference_is_summed_and_highest_probability_wins_stable_ties(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = [
        (
            [SimpleNamespace(start=0.05, end=0.1, text="one")],
            SimpleNamespace(language="en", language_probability=0.4),
        ),
        (
            [SimpleNamespace(start=0.05, end=0.1, text="two")],
            SimpleNamespace(language="vi", language_probability=0.9),
        ),
        (
            [SimpleNamespace(start=0.05, end=0.1, text="three")],
            SimpleNamespace(language="ja", language_probability=0.9),
        ),
    ]
    clock = iter([10.0, 10.2, 20.0, 20.3, 30.0, 30.4])
    monkeypatch.setattr("vietmeet.stt.whisper_service.time.monotonic", lambda: next(clock))

    result = service(WindowModel(outputs)).transcribe(
        write_wav(tmp_path / "long.wav", 1.0),
        1.0,
    )

    assert result.inference_seconds == pytest.approx(0.9)
    assert result.language == "vi"
    assert result.language_probability == 0.9
