from __future__ import annotations

import math
import threading
from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from evaluation.real_meeting.performance_metrics import (
    PerformanceObservation,
    PredictionDigest,
    ResourceSampler,
    ResourceSamplingError,
    calculate_rtf,
    compare_prediction_hashes,
    summarize_performance,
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


def test_prediction_digests_ignore_only_timing_resource_path_and_creation_metadata() -> None:
    first_payload = {
        "meeting_id": "synthetic-meeting",
        "segments": [{"text": "xin chao", "start_ms": 0, "end_ms": 500}],
        "model_call_seconds": 1.0,
        "resource_samples": [{"rss_bytes": 100}],
        "source_path": "C:/synthetic/first.wav",
        "created_at": "2026-01-01T00:00:00Z",
    }
    second_payload = {
        "created_at": "2026-02-02T00:00:00Z",
        "source_path": "C:/synthetic/second.wav",
        "resource_samples": [{"rss_bytes": 999}],
        "model_call_seconds": 9.0,
        "segments": [{"end_ms": 500, "start_ms": 0, "text": "xin chao"}],
        "meeting_id": "synthetic-meeting",
    }
    changed_payload = {
        **second_payload,
        "segments": [{"text": "xin chao khac", "start_ms": 0, "end_ms": 500}],
    }
    runs = (
        PredictionDigest.from_prediction(0, first_payload),
        PredictionDigest.from_prediction(1, second_payload),
        PredictionDigest.from_prediction(2, second_payload),
    )

    deterministic = compare_prediction_hashes(runs)
    changed = compare_prediction_hashes(
        (runs[0], PredictionDigest.from_prediction(1, changed_payload))
    )

    assert deterministic.deterministic is True
    assert deterministic.canonical_hash == runs[0].canonical_hash
    assert deterministic.mismatched_repetitions == ()
    assert changed.deterministic is False
    assert changed.mismatched_repetitions == (1,)


def test_prediction_digest_preserves_prediction_timestamps_and_sequence_order() -> None:
    baseline = {
        "segments": [
            {"text": "mot", "start_ms": 0, "end_ms": 500},
            {"text": "hai", "start_ms": 500, "end_ms": 1_000},
        ]
    }
    changed_timestamp = {
        "segments": [
            {"text": "mot", "start_ms": 10, "end_ms": 500},
            {"text": "hai", "start_ms": 500, "end_ms": 1_000},
        ]
    }
    changed_order = {"segments": list(reversed(baseline["segments"]))}
    baseline_digest = PredictionDigest.from_prediction(0, baseline)

    timestamp_report = compare_prediction_hashes(
        (baseline_digest, PredictionDigest.from_prediction(1, changed_timestamp))
    )
    order_report = compare_prediction_hashes(
        (baseline_digest, PredictionDigest.from_prediction(1, changed_order))
    )

    assert timestamp_report.deterministic is False
    assert timestamp_report.mismatched_repetitions == (1,)
    assert order_report.deterministic is False
    assert order_report.mismatched_repetitions == (1,)


def test_prediction_digest_uses_nfc_canonical_json() -> None:
    composed = PredictionDigest.from_prediction(
        0, {"text": "caf\N{LATIN SMALL LETTER E WITH ACUTE}"}
    )
    decomposed = PredictionDigest.from_prediction(1, {"text": "cafe\N{COMBINING ACUTE ACCENT}"})

    report = compare_prediction_hashes((composed, decomposed))

    assert report.deterministic is True


def test_public_metric_records_are_immutable_and_validate_digest_inputs() -> None:
    digest = PredictionDigest.from_prediction(0, {"text": "synthetic"})

    with pytest.raises(FrozenInstanceError):
        digest.repetition = 1  # type: ignore[misc]
    with pytest.raises(ValueError, match="repetition"):
        PredictionDigest.from_prediction(True, {"text": "synthetic"})
    with pytest.raises(ValueError, match="at least one"):
        compare_prediction_hashes(())
