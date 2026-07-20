import json
from pathlib import Path

import pytest
from scripts.compare_stt_runs import main


def _run(directory: Path, *, role: str, failed: int = 0) -> Path:
    directory.mkdir()
    config: dict[str, object] = {
        "run_id": directory.name,
        "dataset": {
            "version": "v1",
            "manifest_name": "manifest_vivos_100_seed42.jsonl",
            "sample_count": 1,
            "categories": ["clean"],
        },
        "model": {
            "model_size": "base",
            "device": "cuda",
            "compute_type": "float16",
            "runtime_device": "cuda",
            "runtime_compute_type": "float16",
            "language": "vi",
            "beam_size": 5,
        },
        "timestamp_validation": {
            "duration_tolerance_seconds": 0.5,
            "overlap_warning_seconds": 0.1,
            "fail_on_invalid_timestamps": False,
            "timestamps_are_modified": role != "baseline",
        },
        "inference_parameters": {
            "vad_filter": role == "vad",
            "word_timestamps": False,
        },
    }
    if role != "baseline":
        config["enhanced_mode"] = {
            "vad": {
                "enabled": role == "vad",
                "threshold": 0.5,
                "min_speech_duration_ms": 0,
                "min_silence_duration_ms": 2000,
                "speech_pad_ms": 400,
            },
            "chunking": {"enabled": True, "max_chunk_seconds": 300, "overlap_seconds": 5},
        }
    (directory / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (directory / "summary.json").write_text(
        json.dumps(
            {
                "aggregate_metrics": {
                    "normalized_wer": 0.2,
                    "normalized_cer": 0.1,
                    "semantic_normalized_wer": 0.2,
                    "semantic_normalized_cer": 0.1,
                    "real_time_factor": 0.1,
                    "failed_sample_count": failed,
                    "invalid_timestamp_sample_count": 0,
                }
            }
        ),
        encoding="utf-8",
    )
    (directory / "samples.jsonl").write_text(
        json.dumps(
            {
                "sample_id": "sample",
                "audio_path": "audio/sample.wav",
                "reference_text": "reference",
                "category": "clean",
                "duration_seconds": 2.0,
                "speaker_count": 1,
                "accent": "north",
                "noise_level": "clean",
                "domain": "meeting",
                "contains_technical_terms": False,
                "notes": "reviewed",
                "timestamp_validation": {"is_valid": True},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return directory


def _arguments(baseline: Path, no_vad: Path, vad: Path, output: Path) -> list[str]:
    return [
        "--baseline-run",
        str(baseline),
        "--chunked-no-vad-run",
        str(no_vad),
        "--chunked-vad-run",
        str(vad),
        "--output-dir",
        str(output),
    ]


def test_compare_cli_writes_explicit_output_and_fails_candidate_gates(tmp_path: Path) -> None:
    baseline = _run(tmp_path / "baseline", role="baseline")
    no_vad = _run(tmp_path / "no-vad", role="no_vad", failed=1)
    vad = _run(tmp_path / "vad", role="vad")
    output = tmp_path / "output"

    exit_code = main(_arguments(baseline, no_vad, vad, output))

    assert exit_code == 1
    assert (output / "comparison.json").is_file()
    assert (output / "comparison.md").is_file()


@pytest.mark.parametrize("output_name", ("baseline", "baseline/child", "baseline/../baseline"))
def test_compare_cli_rejects_input_alias_or_descendant_without_writing(
    tmp_path: Path,
    output_name: str,
) -> None:
    baseline = _run(tmp_path / "baseline", role="baseline")
    no_vad = _run(tmp_path / "no-vad", role="no_vad")
    vad = _run(tmp_path / "vad", role="vad")
    sentinel = baseline / "sentinel.txt"
    sentinel.write_text("preserve", encoding="utf-8")

    exit_code = main(_arguments(baseline, no_vad, vad, tmp_path / output_name))

    assert exit_code == 2
    assert sentinel.read_text(encoding="utf-8") == "preserve"
    assert not (baseline / "comparison.json").exists()


def test_compare_cli_rejects_existing_output_without_modifying_sentinel(tmp_path: Path) -> None:
    baseline = _run(tmp_path / "baseline", role="baseline")
    no_vad = _run(tmp_path / "no-vad", role="no_vad")
    vad = _run(tmp_path / "vad", role="vad")
    output = tmp_path / "existing-output"
    output.mkdir()
    sentinel = output / "sentinel.txt"
    sentinel.write_text("preserve", encoding="utf-8")

    exit_code = main(_arguments(baseline, no_vad, vad, output))

    assert exit_code == 2
    assert sentinel.read_text(encoding="utf-8") == "preserve"


def test_compare_cli_rejects_nonfinite_json_without_artifacts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    baseline = _run(tmp_path / "baseline", role="baseline")
    no_vad = _run(tmp_path / "no-vad", role="no_vad")
    vad = _run(tmp_path / "vad", role="vad")
    (no_vad / "summary.json").write_text(
        '{"aggregate_metrics":{"normalized_wer":NaN}}', encoding="utf-8"
    )
    output = tmp_path / "output"

    exit_code = main(_arguments(baseline, no_vad, vad, output))

    assert exit_code == 2
    assert "STT comparison failed" in capsys.readouterr().err
    assert not output.exists()
