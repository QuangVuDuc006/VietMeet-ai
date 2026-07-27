import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from vietmeet.evaluation.manifest import ManifestValidationError
from vietmeet.evaluation.runner import EvaluationConfig, evaluate_stt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the offline Vietnamese STT baseline.")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--model-size", default="base")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="cuda")
    parser.add_argument(
        "--compute-type",
        choices=("auto", "float16", "int8", "int8_float16", "float32"),
        default="float16",
    )
    parser.add_argument("--language", default="vi")
    parser.add_argument("--beam-size", type=int, default=5)
    parser.add_argument("--dataset-version", default="unversioned")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/evaluation"))
    parser.add_argument("--fail-on-invalid-timestamps", action="store_true")
    parser.add_argument("--timestamp-tolerance-seconds", type=float, default=0.5)
    parser.add_argument("--overlap-warning-seconds", type=float, default=0.1)
    parser.add_argument("--vad", action="store_true")
    parser.add_argument("--vad-threshold", type=float, default=0.5)
    parser.add_argument("--vad-min-speech-duration-ms", type=int, default=0)
    parser.add_argument("--vad-min-silence-duration-ms", type=int, default=2000)
    parser.add_argument("--vad-speech-pad-ms", type=int, default=400)
    parser.add_argument("--chunking", action="store_true")
    parser.add_argument("--max-chunk-seconds", type=float, default=300)
    parser.add_argument("--chunk-overlap-seconds", type=float, default=5)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    config = EvaluationConfig(
        manifest=arguments.manifest,
        model_size=arguments.model_size,
        device=arguments.device,
        compute_type=arguments.compute_type,
        language=arguments.language,
        beam_size=arguments.beam_size,
        dataset_version=arguments.dataset_version,
        output_directory=arguments.output_dir,
        fail_on_invalid_timestamps=arguments.fail_on_invalid_timestamps,
        duration_tolerance_seconds=arguments.timestamp_tolerance_seconds,
        overlap_warning_seconds=arguments.overlap_warning_seconds,
        vad_enabled=arguments.vad,
        vad_threshold=arguments.vad_threshold,
        vad_min_speech_duration_ms=arguments.vad_min_speech_duration_ms,
        vad_min_silence_duration_ms=arguments.vad_min_silence_duration_ms,
        vad_speech_pad_ms=arguments.vad_speech_pad_ms,
        chunking_enabled=arguments.chunking,
        max_chunk_seconds=arguments.max_chunk_seconds,
        chunk_overlap_seconds=arguments.chunk_overlap_seconds,
    )
    try:
        result = evaluate_stt(config)
    except ManifestValidationError as exc:
        print(str(exc), file=sys.stderr)
        for issue in exc.issues:
            location = f"line {issue.line_number}" if issue.line_number else "manifest"
            print(f"  {location}: {issue.code}: {issue.message}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Invalid evaluation configuration: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("Evaluation artifacts could not be written.", file=sys.stderr)
        return 3

    print(f"Evaluation artifacts: {result.run_directory}")
    return result.exit_code
