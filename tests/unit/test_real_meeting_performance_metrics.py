from __future__ import annotations

import math
import threading
from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from vietmeet.evaluation.real_meeting.performance_metrics import (
    CanonicalPrediction,
    CanonicalPredictionSegment,
    PerformanceObservation,
    PredictionDigest,
    ResourceSampler,
    ResourceSamplingError,
    calculate_rtf,
    compare_prediction_hashes,
    summarize_performance,
)
from vietmeet.stt.contracts import (
    FinalTranscriptionResult,
    TranscriptionOutcome,
    TranscriptSegment,
)


class _MemoryInfo:
    def __init__(self, rss: int) -> None:
        self.rss = rss


class _FakeProcess:
    def __init__(self, pid: int, rss: int, children: tuple[_FakeProcess, ...] = ()) -> None:
        self.pid = pid
        self.rss = rss
        self._children = children

    def memory_info(self) -> _MemoryInfo:
        return _MemoryInfo(self.rss)

    def children(self, *, recursive: bool) -> tuple[_FakeProcess, ...]:
        assert recursive is True
        return self._children


class _NanosecondClock:
    def __init__(self, *values: int) -> None:
        self._values = iter(values)

    def __call__(self) -> int:
        return next(self._values)


def _nvml_unavailable() -> Any:
    raise ModuleNotFoundError("synthetic missing pynvml")


class _ClosingVramCollector:
    def __init__(self, *values: int | Exception) -> None:
        self._values = iter(values)
        self.closed = False

    def __call__(self, _pids: tuple[int, ...]) -> int:
        value = next(self._values)
        if isinstance(value, Exception):
            raise value
        return value

    def close(self) -> None:
        self.closed = True


def test_calculate_rtf_rejects_zero_duration_and_invalid_numeric_inputs() -> None:
    assert calculate_rtf(2.5, 10.0) == pytest.approx(0.25)

    for wall_seconds, audio_seconds in (
        (1.0, 0.0),
        (0.0, 1.0),
        (True, 1.0),
        (1.0, False),
        (math.inf, 1.0),
        (1.0, math.nan),
    ):
        with pytest.raises(ValueError):
            calculate_rtf(wall_seconds, audio_seconds)


def test_sampler_snapshots_process_tree_rss_with_monotonic_nanoseconds() -> None:
    grandchild = _FakeProcess(13, 300)
    child = _FakeProcess(12, 200, (grandchild,))
    root = _FakeProcess(11, 100, (child, grandchild))
    sampler = ResourceSampler(
        11,
        process_collector=lambda pid: root if pid == 11 else None,
        clock_ns=_NanosecondClock(1_000, 2_000),
        nvml_loader=_nvml_unavailable,
    )

    first = sampler.snapshot()
    root.rss = 400
    child.rss = 500
    grandchild.rss = 600
    second = sampler.snapshot()

    assert first.monotonic_ns == 1_000
    assert first.rss_bytes == 600
    assert second.monotonic_ns == 2_000
    assert second.rss_bytes == 1_500
    assert sampler.summary.sample_count == 2
    assert sampler.summary.peak_rss_bytes == 1_500


def test_sampler_reports_unavailable_vram_as_none_with_optional_extra_metadata() -> None:
    root = _FakeProcess(21, 100)
    sampler = ResourceSampler(
        21,
        process_collector=lambda _pid: root,
        clock_ns=_NanosecondClock(1),
        nvml_loader=_nvml_unavailable,
    )

    snapshot = sampler.snapshot()

    assert snapshot.vram_bytes is None
    assert snapshot.vram_unavailable is not None
    assert snapshot.vram_unavailable.code == "optional_dependency_unavailable"
    assert snapshot.vram_unavailable.optional_extra == "benchmark-gpu"
    assert sampler.summary.peak_vram_bytes is None
    assert sampler.summary.vram_unavailable == snapshot.vram_unavailable


def test_sampler_discards_partial_vram_peak_after_collector_failure() -> None:
    root = _FakeProcess(22, 100)
    vram = _ClosingVramCollector(500, RuntimeError("synthetic NVML failure"))
    sampler = ResourceSampler(
        22,
        process_collector=lambda _pid: root,
        clock_ns=_NanosecondClock(1, 2),
        nvml_loader=lambda: vram,
    )

    assert sampler.snapshot().vram_bytes == 500
    failed_snapshot = sampler.snapshot()

    assert failed_snapshot.vram_bytes is None
    assert sampler.summary.peak_vram_bytes is None
    assert sampler.summary.vram_unavailable is not None
    assert sampler.summary.vram_unavailable.code == "collector_sampling_failed"
    assert vram.closed


def test_sampler_context_stops_and_joins_daemon_when_body_raises() -> None:
    root = _FakeProcess(31, 100)
    sampler = ResourceSampler(
        31,
        interval_seconds=10.0,
        process_collector=lambda _pid: root,
        nvml_loader=_nvml_unavailable,
    )

    with pytest.raises(RuntimeError, match="synthetic body failure"), sampler:
        assert sampler.is_running
        assert sampler.worker_is_daemon
        raise RuntimeError("synthetic body failure")

    assert not sampler.is_running


def test_sampler_surfaces_background_process_collection_failure() -> None:
    class _FailingProcess(_FakeProcess):
        def __init__(self) -> None:
            super().__init__(32, 100)
            self.calls = 0
            self.failed = threading.Event()

        def memory_info(self) -> _MemoryInfo:
            self.calls += 1
            if self.calls > 1:
                self.failed.set()
                raise RuntimeError("synthetic RSS failure")
            return super().memory_info()

    root = _FailingProcess()
    sampler = ResourceSampler(
        32,
        interval_seconds=0.001,
        process_collector=lambda _pid: root,
        nvml_loader=_nvml_unavailable,
    )

    with pytest.raises(ResourceSamplingError, match="process resource sampling failed"), sampler:
        assert root.failed.wait(timeout=1.0)

    with pytest.raises(ResourceSamplingError, match="process resource sampling failed"):
        _ = sampler.summary


def test_sampler_closes_nvml_when_initial_snapshot_fails() -> None:
    class _BrokenProcess(_FakeProcess):
        def memory_info(self) -> _MemoryInfo:
            raise RuntimeError("synthetic initial RSS failure")

    vram = _ClosingVramCollector(100)
    sampler = ResourceSampler(
        33,
        process_collector=lambda _pid: _BrokenProcess(33, 100),
        nvml_loader=lambda: vram,
    )

    with pytest.raises(RuntimeError, match="synthetic initial RSS failure"), sampler:
        pass

    assert vram.closed


def _observation(
    meeting_id: str,
    repetition: int,
    *,
    audio_seconds: float,
    rtf: float,
) -> PerformanceObservation:
    stt_wall_seconds = audio_seconds * rtf
    return PerformanceObservation(
        meeting_id=meeting_id,
        repetition=repetition,
        succeeded=True,
        audio_seconds=audio_seconds,
        model_call_seconds=rtf,
        stt_wall_seconds=stt_wall_seconds,
        job_e2e_seconds=stt_wall_seconds + 1.0,
    )


def test_summary_uses_three_repetition_medians_type7_percentiles_and_weighted_rtf() -> None:
    observations: list[PerformanceObservation] = []
    for meeting_id, duration, median_rtf in (
        ("synthetic-meeting-a", 10.0, 1.0),
        ("synthetic-meeting-b", 20.0, 2.0),
        ("synthetic-meeting-c", 30.0, 3.0),
        ("synthetic-meeting-d", 40.0, 4.0),
    ):
        for repetition, rtf_delta in enumerate((5.0, 0.0, -0.1)):
            observations.append(
                _observation(
                    meeting_id,
                    repetition,
                    audio_seconds=duration,
                    rtf=median_rtf + rtf_delta,
                )
            )
    observations.extend(
        PerformanceObservation(
            meeting_id="synthetic-failure-001",
            repetition=repetition,
            succeeded=False,
            failure_code="synthetic_worker_failure",
        )
        for repetition in range(3)
    )

    summary = summarize_performance(observations)

    assert summary.meeting_count == 5
    assert summary.included_meeting_count == 4
    assert summary.excluded_meeting_count == 1
    assert summary.excluded_meeting_ids == ("synthetic-failure-001",)
    assert summary.corpus_rtf == pytest.approx(3.0)
    assert summary.per_meeting_rtf.p50 == pytest.approx(2.5)
    assert summary.per_meeting_rtf.p90 == pytest.approx(3.7)
    assert summary.per_meeting_rtf.maximum == pytest.approx(4.0)
    assert summary.model_call_seconds.p50 == pytest.approx(2.5)
    assert summary.stt_wall_seconds.p50 == pytest.approx(65.0)
    assert summary.job_e2e_seconds.p50 == pytest.approx(66.0)


def test_summary_excludes_every_repetition_of_a_meeting_with_a_failure() -> None:
    observations = [
        _observation("synthetic-ok", repetition, audio_seconds=10.0, rtf=1.0)
        for repetition in range(3)
    ]
    observations.extend(
        (
            _observation("synthetic-partial", 0, audio_seconds=10.0, rtf=100.0),
            PerformanceObservation(
                meeting_id="synthetic-partial",
                repetition=1,
                succeeded=False,
                failure_code="synthetic_failure",
            ),
            _observation("synthetic-partial", 2, audio_seconds=10.0, rtf=100.0),
        )
    )

    summary = summarize_performance(observations)

    assert summary.included_meeting_count == 1
    assert summary.excluded_meeting_ids == ("synthetic-partial",)
    assert summary.corpus_rtf == pytest.approx(1.0)
    assert summary.per_meeting_rtf.maximum == pytest.approx(1.0)


def test_summary_rejects_incomplete_repetitions_and_invalid_observations() -> None:
    with pytest.raises(ValueError, match="exactly three"):
        summarize_performance(
            [_observation("synthetic-incomplete", 0, audio_seconds=10.0, rtf=1.0)]
        )

    with pytest.raises(ValueError, match=r"\{0, 1, 2\}"):
        summarize_performance(
            [
                _observation("synthetic-wrong-ids", repetition, audio_seconds=10.0, rtf=1.0)
                for repetition in (1, 2, 3)
            ]
        )
    with pytest.raises(ValueError, match="exactly three"):
        summarize_performance(
            [
                PerformanceObservation(
                    meeting_id="synthetic-incomplete-failure",
                    repetition=0,
                    succeeded=False,
                    failure_code="synthetic_failure",
                )
            ]
        )

    with pytest.raises(ValueError, match="repetition"):
        PerformanceObservation(
            meeting_id="synthetic-invalid",
            repetition=True,
            succeeded=False,
            failure_code="synthetic_failure",
        )
    with pytest.raises(ValueError, match="audio_seconds"):
        _observation("synthetic-zero", 0, audio_seconds=0.0, rtf=1.0)


def _prediction_payload() -> dict[str, object]:
    return {
        "outcome": "transcribed",
        "language": "vi",
        "language_probability": 0.9,
        "segments": [
            {
                "sequence_number": 0,
                "text": "xin chao",
                "start_time": 0.0,
                "end_time": 0.5,
                "confidence": 0.8,
            },
            {
                "sequence_number": 1,
                "text": "viet nam",
                "start_time": 0.5,
                "end_time": 1.0,
                "confidence": 0.7,
            },
        ],
    }


def _production_result(
    *,
    inference_seconds: float = 1.0,
    segments: tuple[TranscriptSegment, ...] | None = None,
) -> FinalTranscriptionResult:
    if segments is None:
        segments = (
            TranscriptSegment(
                sequence_number=0,
                start_time=0.0,
                end_time=0.5,
                text="xin chao",
                confidence=0.8,
            ),
            TranscriptSegment(
                sequence_number=1,
                start_time=0.5,
                end_time=1.0,
                text="viet nam",
                confidence=0.7,
            ),
        )
    return FinalTranscriptionResult(
        outcome=TranscriptionOutcome.TRANSCRIBED,
        language="vi",
        language_probability=0.9,
        duration_seconds=10.0,
        segments=segments,
        inference_seconds=inference_seconds,
    )


def test_prediction_digest_accepts_real_production_result_and_ignores_inference_time() -> None:
    runs = tuple(
        PredictionDigest.from_prediction(
            repetition,
            _production_result(inference_seconds=inference_seconds),
        )
        for repetition, inference_seconds in enumerate((1.0, 99.0, 0.0))
    )

    report = compare_prediction_hashes(runs)

    assert report.deterministic is True
    assert report.mismatched_repetitions == ()


@pytest.mark.parametrize(
    "segments",
    (
        (
            TranscriptSegment(0, 0.0, 0.5, "noi dung khac", 0.8),
            TranscriptSegment(1, 0.5, 1.0, "viet nam", 0.7),
        ),
        (
            TranscriptSegment(0, 0.1, 0.5, "xin chao", 0.8),
            TranscriptSegment(1, 0.5, 1.0, "viet nam", 0.7),
        ),
        (
            TranscriptSegment(1, 0.5, 1.0, "viet nam", 0.7),
            TranscriptSegment(0, 0.0, 0.5, "xin chao", 0.8),
        ),
    ),
)
def test_production_result_digest_preserves_text_timestamps_and_order(
    segments: tuple[TranscriptSegment, ...],
) -> None:
    runs = (
        PredictionDigest.from_prediction(0, _production_result()),
        PredictionDigest.from_prediction(1, _production_result(segments=segments)),
        PredictionDigest.from_prediction(2, _production_result()),
    )

    assert compare_prediction_hashes(runs).mismatched_repetitions == (1,)


def test_prediction_digest_accepts_real_no_speech_result_and_rejects_duck_types() -> None:
    no_speech = FinalTranscriptionResult(
        outcome=TranscriptionOutcome.NO_SPEECH,
        language=None,
        language_probability=None,
        duration_seconds=10.0,
        segments=(),
        inference_seconds=1.0,
    )

    digest = PredictionDigest.from_prediction(0, no_speech)

    assert len(digest.canonical_hash) == 64
    with pytest.raises(ValueError):
        PredictionDigest.from_prediction(0, object())  # type: ignore[arg-type]


def test_prediction_digest_uses_strict_allowlist_and_ignores_unknown_execution_metadata() -> None:
    first_payload = _prediction_payload()
    first_payload.update(
        {
            "meeting_id": "synthetic-private-a",
            "worker_pid": 100,
            "gpu_device": "synthetic-gpu-0",
            "created_ns": 1,
            "source": "file:///synthetic/first.wav",
            "model_call_seconds": 1.0,
        }
    )
    first_payload["segments"][0]["private_uri"] = "s3://synthetic/first"  # type: ignore[index]
    first_payload = {
        **first_payload,
        "resource_samples": [{"rss_bytes": 100}],
    }
    second_payload = _prediction_payload()
    second_payload.update(
        {
            "meeting_id": "synthetic-private-b",
            "worker_pid": 999,
            "gpu_device": "synthetic-gpu-9",
            "created_ns": 999,
            "source": "https://synthetic.invalid/second.wav",
            "unknown_future_metadata": {"anything": True},
        }
    )
    second_payload["segments"][0]["private_uri"] = "s3://synthetic/second"  # type: ignore[index]
    runs = (
        PredictionDigest.from_prediction(0, first_payload),
        PredictionDigest.from_prediction(1, second_payload),
        PredictionDigest.from_prediction(2, second_payload),
    )

    report = compare_prediction_hashes(runs)

    assert report.deterministic is True
    assert report.canonical_hash == runs[0].canonical_hash
    assert report.mismatched_repetitions == ()


@pytest.mark.parametrize(
    "mutated_payload",
    (
        {
            **_prediction_payload(),
            "segments": [
                {
                    **_prediction_payload()["segments"][0],  # type: ignore[index]
                    "text": "noi dung khac",
                },
                _prediction_payload()["segments"][1],  # type: ignore[index]
            ],
        },
        {
            **_prediction_payload(),
            "segments": [
                {
                    **_prediction_payload()["segments"][0],  # type: ignore[index]
                    "start_time": 0.1,
                },
                _prediction_payload()["segments"][1],  # type: ignore[index]
            ],
        },
        {
            **_prediction_payload(),
            "segments": list(reversed(_prediction_payload()["segments"])),  # type: ignore[arg-type]
        },
        {
            **_prediction_payload(),
            "segments": [
                {
                    **_prediction_payload()["segments"][0],  # type: ignore[index]
                    "confidence": 0.2,
                },
                _prediction_payload()["segments"][1],  # type: ignore[index]
            ],
        },
        {**_prediction_payload(), "language": "en"},
        {**_prediction_payload(), "language_probability": 0.1},
        {
            **_prediction_payload(),
            "outcome": "no_speech",
            "segments": [],
        },
    ),
)
def test_prediction_digest_preserves_allowlisted_prediction_content(
    mutated_payload: dict[str, object],
) -> None:
    baseline = PredictionDigest.from_prediction(0, _prediction_payload())
    mutated = PredictionDigest.from_prediction(1, mutated_payload)
    baseline_repeat = PredictionDigest.from_prediction(2, _prediction_payload())

    report = compare_prediction_hashes((baseline, mutated, baseline_repeat))

    assert report.deterministic is False
    assert report.mismatched_repetitions == (1,)


def test_prediction_digest_preserves_second_based_timestamps() -> None:
    first = {
        "outcome": "transcribed",
        "language": None,
        "language_probability": None,
        "segments": [{"sequence_number": 0, "text": "mot", "start": 0.0, "end": 0.5}],
    }
    changed = {
        **first,
        "segments": [{"sequence_number": 0, "text": "mot", "start": 0.1, "end": 0.5}],
    }
    runs = (
        PredictionDigest.from_prediction(0, first),
        PredictionDigest.from_prediction(1, changed),
        PredictionDigest.from_prediction(2, first),
    )

    assert compare_prediction_hashes(runs).mismatched_repetitions == (1,)


def test_prediction_projection_canonicalizes_millisecond_timestamp_aliases() -> None:
    millisecond_payload = _prediction_payload()
    millisecond_payload["segments"] = [
        {
            "sequence_number": 0,
            "text": "xin chao",
            "start_ms": 0,
            "end_ms": 500,
            "confidence": 0.8,
        },
        {
            "sequence_number": 1,
            "text": "viet nam",
            "start_ms": 500,
            "end_ms": 1_000,
            "confidence": 0.7,
        },
    ]
    runs = (
        PredictionDigest.from_prediction(0, _prediction_payload()),
        PredictionDigest.from_prediction(1, millisecond_payload),
        PredictionDigest.from_prediction(2, _prediction_payload()),
    )

    assert compare_prediction_hashes(runs).deterministic is True


def test_prediction_digest_uses_nfc_canonical_json() -> None:
    composed_payload = _prediction_payload()
    composed_payload["segments"][0]["text"] = "caf\N{LATIN SMALL LETTER E WITH ACUTE}"  # type: ignore[index]
    decomposed_payload = _prediction_payload()
    decomposed_payload["segments"][0]["text"] = "cafe\N{COMBINING ACUTE ACCENT}"  # type: ignore[index]
    composed = PredictionDigest.from_prediction(0, composed_payload)
    decomposed = PredictionDigest.from_prediction(1, decomposed_payload)
    repeat = PredictionDigest.from_prediction(2, decomposed_payload)

    report = compare_prediction_hashes((composed, decomposed, repeat))

    assert report.deterministic is True


@pytest.mark.parametrize(
    "payload",
    (
        {},
        {"outcome": "transcribed"},
        {"outcome": "transcribed", "segments": "invalid"},
        {
            "outcome": "transcribed",
            "segments": [{"sequence_number": 0, "text": "missing timestamps"}],
        },
        {
            "outcome": "transcribed",
            "segments": [
                {
                    "sequence_number": 0,
                    "text": "ambiguous timestamps",
                    "start_ms": 0,
                    "end_ms": 100,
                    "start": 0.0,
                    "end": 0.1,
                }
            ],
        },
    ),
)
def test_prediction_digest_rejects_missing_or_ambiguous_prediction_structure(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        PredictionDigest.from_prediction(0, payload)


@pytest.mark.parametrize(
    "runs",
    (
        (),
        (PredictionDigest.from_prediction(0, _prediction_payload()),),
        tuple(
            PredictionDigest.from_prediction(repetition, _prediction_payload())
            for repetition in (0, 1)
        ),
        tuple(
            PredictionDigest.from_prediction(repetition, _prediction_payload())
            for repetition in (0, 1, 3)
        ),
        tuple(
            PredictionDigest.from_prediction(repetition, _prediction_payload())
            for repetition in (0, 1, 2, 3)
        ),
    ),
)
def test_compare_prediction_hashes_requires_exact_repetitions_zero_one_two(
    runs: tuple[PredictionDigest, ...],
) -> None:
    with pytest.raises(ValueError, match=r"three|\{0, 1, 2\}"):
        compare_prediction_hashes(runs)


def test_compare_prediction_hashes_rejects_duplicate_repetitions() -> None:
    duplicate = PredictionDigest.from_prediction(0, _prediction_payload())

    with pytest.raises(ValueError, match="unique"):
        compare_prediction_hashes((duplicate, duplicate, duplicate))


def test_public_metric_records_are_immutable_and_typed_projection_is_task10_usable() -> None:
    prediction = CanonicalPrediction(
        outcome="transcribed",
        language="vi",
        language_probability=0.9,
        segments=(
            CanonicalPredictionSegment(
                sequence_number=0,
                text="synthetic",
                start_time=0.0,
                end_time=0.1,
            ),
        ),
    )
    digest = PredictionDigest.from_prediction(0, prediction)

    with pytest.raises(FrozenInstanceError):
        digest.repetition = 1  # type: ignore[misc]
    with pytest.raises(ValueError, match="repetition"):
        PredictionDigest.from_prediction(True, _prediction_payload())
