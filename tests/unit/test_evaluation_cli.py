from pathlib import Path

import pytest

from vietmeet.evaluation.cli import build_parser, main
from vietmeet.evaluation.runner import EvaluationConfig


def test_manifest_validation_failure_returns_nonzero_without_loading_model(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("{}\n", encoding="utf-8")

    exit_code = main(
        [
            "--manifest",
            str(manifest),
            "--output-dir",
            str(tmp_path / "artifacts"),
        ]
    )

    assert exit_code == 2
    captured = capsys.readouterr()
    assert "Manifest validation failed" in captured.err
    assert "missing_field" in captured.err
    assert not (tmp_path / "artifacts").exists()


def test_cli_exposes_opt_in_vad_and_chunking_policy_flags() -> None:
    arguments = build_parser().parse_args(
        [
            "--manifest",
            "manifest.jsonl",
            "--vad",
            "--vad-threshold",
            "0.7",
            "--vad-min-speech-duration-ms",
            "10",
            "--vad-min-silence-duration-ms",
            "20",
            "--vad-speech-pad-ms",
            "30",
            "--chunking",
            "--max-chunk-seconds",
            "60",
            "--chunk-overlap-seconds",
            "4",
        ]
    )

    config = EvaluationConfig(
        manifest=arguments.manifest,
        model_size=arguments.model_size,
        device=arguments.device,
        compute_type=arguments.compute_type,
        language=arguments.language,
        beam_size=arguments.beam_size,
        dataset_version=arguments.dataset_version,
        output_directory=arguments.output_dir,
        vad_enabled=arguments.vad,
        vad_threshold=arguments.vad_threshold,
        vad_min_speech_duration_ms=arguments.vad_min_speech_duration_ms,
        vad_min_silence_duration_ms=arguments.vad_min_silence_duration_ms,
        vad_speech_pad_ms=arguments.vad_speech_pad_ms,
        chunking_enabled=arguments.chunking,
        max_chunk_seconds=arguments.max_chunk_seconds,
        chunk_overlap_seconds=arguments.chunk_overlap_seconds,
    )

    assert config.vad_policy.threshold == 0.7
    assert config.chunk_policy.max_chunk_seconds == 60


def test_cli_policy_validation_returns_configuration_error(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("{}\n", encoding="utf-8")

    exit_code = main(
        [
            "--manifest",
            str(manifest),
            "--max-chunk-seconds",
            "5",
            "--chunk-overlap-seconds",
            "5",
        ]
    )

    assert exit_code == 2
