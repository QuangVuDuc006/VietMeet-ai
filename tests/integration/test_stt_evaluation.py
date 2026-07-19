import json
from pathlib import Path

import pytest

from evaluation.runner import EvaluationConfig, evaluate_stt
from services.stt.whisper_service import RawTranscriptionResult, RawTranscriptSegmentResult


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
