import json
from pathlib import Path

import pytest

import vietmeet.evaluation.runner as runner_module
from vietmeet.evaluation.runner import EvaluationConfig, evaluate_stt
from vietmeet.stt.contracts import TranscriptionOutcome
from vietmeet.stt.whisper_service import (
    RawTranscriptionResult,
    RawTranscriptSegmentResult,
    TranscriptionResult,
    TranscriptSegmentResult,
)


class FakeEvaluationTranscriber:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def transcribe_for_evaluation(
        self,
        audio_path: Path,
        duration_seconds: float,
    ) -> RawTranscriptionResult:
        self.calls.append(audio_path.name)
        if audio_path.name == "failed.wav":
            raise RuntimeError(f"private failure at {audio_path}")
        if audio_path.name == "timestamps.wav":
            segments = [RawTranscriptSegmentResult(1, 0.0, 4.0, "API chạy")]
            inference_seconds = 0.4
        else:
            segments = [RawTranscriptSegmentResult(1, 0.0, 1.5, "Xin chào.")]
            inference_seconds = 0.2
        return RawTranscriptionResult(
            language="vi",
            language_probability=0.99,
            duration_seconds=duration_seconds,
            segments=segments,
            inference_seconds=inference_seconds,
        )


def test_fake_transcriber_runs_full_evaluation_and_writes_required_artifacts(
    tmp_path: Path,
) -> None:
    dataset = tmp_path / "dataset"
    audio_directory = dataset / "audio"
    audio_directory.mkdir(parents=True)
    for filename in ("exact.wav", "timestamps.wav", "failed.wav"):
        (audio_directory / filename).write_bytes(b"canonical audio placeholder")
    records = [
        {
            "sample_id": "exact",
            "audio_path": "audio/exact.wav",
            "reference_text": "Xin chào.",
            "category": "clean",
            "duration_seconds": 2.0,
        },
        {
            "sample_id": "bad-timestamps",
            "audio_path": "audio/timestamps.wav",
            "reference_text": "API chạy tốt",
            "category": "technical",
            "duration_seconds": 2.0,
            "contains_technical_terms": True,
        },
        {
            "sample_id": "failed",
            "audio_path": "audio/failed.wav",
            "reference_text": "Nội dung tham chiếu",
            "category": "clean",
            "duration_seconds": 2.0,
        },
    ]
    manifest = dataset / "manifest.jsonl"
    manifest.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records),
        encoding="utf-8",
    )
    fake = FakeEvaluationTranscriber()
    result = evaluate_stt(
        EvaluationConfig(
            manifest=manifest,
            model_size="base",
            device="cuda",
            compute_type="float16",
            language="vi",
            beam_size=5,
            dataset_version="test-v1",
            output_directory=tmp_path / "artifacts" / "evaluation",
            fail_on_invalid_timestamps=True,
        ),
        transcriber=fake,
    )

    assert fake.calls == ["exact.wav", "timestamps.wav", "failed.wav"]
    assert result.exit_code == 4
    required = {
        "config.json",
        "summary.json",
        "samples.jsonl",
        "report.md",
        "errors/worst_cer.json",
        "errors/timestamp_failures.json",
        "errors/failed_samples.json",
    }
    assert {
        path.relative_to(result.run_directory).as_posix()
        for path in result.run_directory.rglob("*")
        if path.is_file()
    } == required

    summary = json.loads((result.run_directory / "summary.json").read_text(encoding="utf-8"))
    aggregate = summary["aggregate_metrics"]
    assert aggregate["sample_count"] == 3
    assert aggregate["successful_sample_count"] == 2
    assert aggregate["failed_sample_count"] == 1
    assert aggregate["invalid_timestamp_sample_count"] == 1
    assert aggregate["total_audio_duration_seconds"] == 6.0
    assert aggregate["total_inference_duration_seconds"] == pytest.approx(0.6)
    assert aggregate["real_time_factor"] == pytest.approx(0.15)
    assert summary["category_metrics"]["clean"]["failed_sample_count"] == 1

    config = json.loads((result.run_directory / "config.json").read_text(encoding="utf-8"))
    assert config["inference_parameters"]["vad_filter"] is False
    assert config["model"]["model_size"] == "base"
    assert config["dataset"]["version"] == "test-v1"

    timestamp_failures = json.loads(
        (result.run_directory / "errors" / "timestamp_failures.json").read_text(encoding="utf-8")
    )
    assert timestamp_failures[0]["sample_id"] == "bad-timestamps"
    assert {issue["code"] for issue in timestamp_failures[0]["errors"]} == {"end_after_audio"}
    failed_samples = json.loads(
        (result.run_directory / "errors" / "failed_samples.json").read_text(encoding="utf-8")
    )
    assert failed_samples[0]["error_code"] == "unexpected_inference_error"
    assert "private" not in failed_samples[0]["error_message"]

    report = (result.run_directory / "report.md").read_text(encoding="utf-8")
    samples_jsonl = (result.run_directory / "samples.jsonl").read_text(encoding="utf-8")
    sample_records = [json.loads(line) for line in samples_jsonl.splitlines()]
    exact_sample = next(sample for sample in sample_records if sample["sample_id"] == "exact")
    assert "## Environment" in report
    assert "## Error analysis" in report
    assert "## Conclusion" in report
    assert "| Semantic-normalized WER |" in report
    assert "Semantic-normalized CER" in report
    assert "semantic_normalized_wer" in aggregate
    assert "semantic_normalized_cer" in aggregate
    assert "semantic_normalized_wer" in summary["category_metrics"]["clean"]
    assert "semantic_normalized_cer" in summary["category_metrics"]["clean"]
    assert exact_sample["semantic_normalized_reference"] == "xin chào"
    assert exact_sample["semantic_normalized_hypothesis"] == "xin chào"
    assert str(tmp_path) not in report
    assert str(tmp_path) not in samples_jsonl


def test_fail_on_invalid_timestamps_accepts_valid_one_based_model_ids(
    tmp_path: Path,
) -> None:
    dataset = tmp_path / "dataset"
    audio_directory = dataset / "audio"
    audio_directory.mkdir(parents=True)
    (audio_directory / "exact.wav").write_bytes(b"canonical audio placeholder")
    manifest = dataset / "manifest.jsonl"
    manifest.write_text(
        json.dumps(
            {
                "sample_id": "one-based",
                "audio_path": "audio/exact.wav",
                "reference_text": "Xin chào.",
                "category": "clean",
                "duration_seconds": 2.0,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = evaluate_stt(
        EvaluationConfig(
            manifest=manifest,
            model_size="base",
            device="cuda",
            compute_type="float16",
            language="vi",
            beam_size=5,
            dataset_version="test-v1",
            output_directory=tmp_path / "artifacts" / "evaluation",
            fail_on_invalid_timestamps=True,
        ),
        transcriber=FakeEvaluationTranscriber(),
    )

    aggregate = result.summary["aggregate_metrics"]
    assert isinstance(aggregate, dict)
    assert aggregate["invalid_timestamp_sample_count"] == 0
    assert result.exit_code == 0


class FakeEnhancedEvaluationTranscriber:
    def transcribe(self, audio_path: Path, duration_seconds: float) -> TranscriptionResult:
        if audio_path.name == "silence.wav":
            return TranscriptionResult(
                language="vi",
                language_probability=0.99,
                duration_seconds=duration_seconds,
                segments=[],
                inference_seconds=0.1,
                outcome=TranscriptionOutcome.NO_SPEECH,
            )
        return TranscriptionResult(
            language="vi",
            language_probability=0.99,
            duration_seconds=duration_seconds,
            segments=[TranscriptSegmentResult(0, 10.0, 11.0, "Xin chÃ o")],
            inference_seconds=0.2,
        )


def test_enhanced_evaluation_adapts_production_result_and_records_mode_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset = tmp_path / "dataset"
    audio_directory = dataset / "audio"
    audio_directory.mkdir(parents=True)
    for name in ("speech.wav", "silence.wav"):
        (audio_directory / name).write_bytes(b"canonical audio placeholder")
    manifest = dataset / "manifest.jsonl"
    manifest.write_text(
        "\n".join(
            json.dumps(record)
            for record in (
                {
                    "sample_id": "speech",
                    "audio_path": "audio/speech.wav",
                    "reference_text": "Xin chÃ o",
                    "category": "diagnostic",
                    "duration_seconds": 12.0,
                },
                {
                    "sample_id": "silence",
                    "audio_path": "audio/silence.wav",
                    "reference_text": "",
                    "category": "diagnostic",
                    "duration_seconds": 12.0,
                },
            )
        ),
        encoding="utf-8",
    )

    timestamp_validation_segment_counts: list[int] = []
    real_validate_timestamps = runner_module.validate_timestamps

    def observe_timestamp_validation(
        segments: list[object],
        duration_seconds: float,
        **kwargs: object,
    ) -> object:
        timestamp_validation_segment_counts.append(len(segments))
        return real_validate_timestamps(segments, duration_seconds, **kwargs)

    monkeypatch.setattr(runner_module, "validate_timestamps", observe_timestamp_validation)
    result = evaluate_stt(
        EvaluationConfig(
            manifest=manifest,
            model_size="base",
            device="cuda",
            compute_type="float16",
            language="vi",
            beam_size=5,
            dataset_version="diagnostic-v1",
            output_directory=tmp_path / "artifacts",
            vad_enabled=True,
            chunking_enabled=True,
            fail_on_invalid_timestamps=True,
        ),
        transcriber=FakeEnhancedEvaluationTranscriber(),
    )

    samples = [
        json.loads(line)
        for line in (result.run_directory / "samples.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    speech = next(sample for sample in samples if sample["sample_id"] == "speech")
    silence = next(sample for sample in samples if sample["sample_id"] == "silence")
    assert result.exit_code == 0
    assert speech["mode_diagnostics"]["outcome"] == "transcribed"
    assert speech["mode_diagnostics"]["absolute_merged_timestamps"] == [
        {"end_time": 11.0, "sequence_number": 0, "start_time": 10.0}
    ]
    assert silence["status"] == "success"
    assert silence["hypothesis_text"] == ""
    assert silence["mode_diagnostics"]["outcome"] == "no_speech"
    assert silence["timestamp_validation"] == {
        "is_valid": True,
        "errors": [],
        "warnings": [],
    }
    assert timestamp_validation_segment_counts == [1]
    assert result.summary["aggregate_metrics"]["invalid_timestamp_sample_count"] == 0
    config = json.loads((result.run_directory / "config.json").read_text(encoding="utf-8"))
    assert config["enhanced_mode"]["vad"]["enabled"] is True
    assert config["enhanced_mode"]["chunking"]["enabled"] is True
    assert config["inference_parameters"]["vad_filter"] is True
    assert config["timestamp_validation"]["timestamps_are_modified"] is True
    assert "- VAD filter: `true`" in (result.run_directory / "report.md").read_text(
        encoding="utf-8"
    )


def test_legacy_evaluation_records_have_no_enhanced_mode_fields(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset"
    audio_directory = dataset / "audio"
    audio_directory.mkdir(parents=True)
    (audio_directory / "speech.wav").write_bytes(b"canonical audio placeholder")
    manifest = dataset / "manifest.jsonl"
    manifest.write_text(
        json.dumps(
            {
                "sample_id": "speech",
                "audio_path": "audio/speech.wav",
                "reference_text": "Xin chÃ o.",
                "category": "clean",
                "duration_seconds": 2.0,
            }
        ),
        encoding="utf-8",
    )

    result = evaluate_stt(
        EvaluationConfig(
            manifest=manifest,
            model_size="base",
            device="cuda",
            compute_type="float16",
            language="vi",
            beam_size=5,
            dataset_version="test-v1",
            output_directory=tmp_path / "artifacts",
        ),
        transcriber=FakeEvaluationTranscriber(),
    )

    config = json.loads((result.run_directory / "config.json").read_text(encoding="utf-8"))
    sample = json.loads((result.run_directory / "samples.jsonl").read_text(encoding="utf-8"))
    assert set(config) == {
        "run_id",
        "timestamp_utc",
        "environment",
        "dataset",
        "model",
        "inference_parameters",
        "timestamp_validation",
    }
    assert set(sample) == {
        "sample_id",
        "audio_path",
        "reference_text",
        "category",
        "duration_seconds",
        "speaker_count",
        "accent",
        "noise_level",
        "domain",
        "contains_technical_terms",
        "notes",
        "status",
        "inference_seconds",
        "latency_seconds",
        "hypothesis_text",
        "strict_reference",
        "strict_hypothesis",
        "normalized_reference",
        "normalized_hypothesis",
        "semantic_normalized_reference",
        "semantic_normalized_hypothesis",
        "strict_wer",
        "strict_cer",
        "normalized_wer",
        "normalized_cer",
        "semantic_normalized_wer",
        "semantic_normalized_cer",
        "edit_statistics",
        "timestamp_validation",
        "error_code",
        "error_message",
    }
    assert "enhanced_mode" not in config
    assert "mode_diagnostics" not in sample
    assert config["inference_parameters"]["vad_filter"] is False
    assert config["timestamp_validation"]["timestamps_are_modified"] is False
    assert "- VAD filter: `false`" in (result.run_directory / "report.md").read_text(
        encoding="utf-8"
    )


def test_service_construction_passes_policies_only_for_enhanced_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset = tmp_path / "dataset"
    audio_directory = dataset / "audio"
    audio_directory.mkdir(parents=True)
    (audio_directory / "speech.wav").write_bytes(b"canonical audio placeholder")
    manifest = dataset / "manifest.jsonl"
    manifest.write_text(
        json.dumps(
            {
                "sample_id": "speech",
                "audio_path": "audio/speech.wav",
                "reference_text": "Xin chÃ o.",
                "category": "clean",
                "duration_seconds": 2.0,
            }
        ),
        encoding="utf-8",
    )
    constructions: list[dict[str, object]] = []

    class RecordingService:
        runtime = None

        def __init__(self, **kwargs: object) -> None:
            constructions.append(kwargs)

        def transcribe_for_evaluation(
            self, audio_path: Path, duration_seconds: float
        ) -> RawTranscriptionResult:
            return RawTranscriptionResult("vi", None, duration_seconds, [], 0.1)

        def transcribe(self, audio_path: Path, duration_seconds: float) -> TranscriptionResult:
            return TranscriptionResult(
                "vi",
                None,
                duration_seconds,
                [],
                0.1,
                TranscriptionOutcome.NO_SPEECH,
            )

    monkeypatch.setattr(runner_module, "SpeechToTextService", RecordingService)
    common = {
        "manifest": manifest,
        "model_size": "base",
        "device": "cuda",
        "compute_type": "float16",
        "language": "vi",
        "beam_size": 5,
        "dataset_version": "test-v1",
    }
    evaluate_stt(EvaluationConfig(**common, output_directory=tmp_path / "legacy"))
    evaluate_stt(
        EvaluationConfig(
            **common,
            output_directory=tmp_path / "enhanced",
            vad_enabled=True,
        )
    )

    assert set(constructions[0]) == {
        "model_size",
        "device",
        "compute_type",
        "language",
        "beam_size",
    }
    assert constructions[1]["vad_policy"].enabled is True
    assert constructions[1]["chunk_policy"].enabled is False
