from __future__ import annotations

import argparse
import json
import random
import shutil
from collections.abc import Sequence
from pathlib import Path


def load_prompts(prompts_path: Path) -> dict[str, str]:
    prompts: dict[str, str] = {}

    with prompts_path.open("r", encoding="utf-8") as file:
        for line_number, raw_line in enumerate(file, start=1):
            line = raw_line.strip()
            if not line:
                continue

            parts = line.split(maxsplit=1)
            if len(parts) != 2:
                raise ValueError(f"Invalid prompts.txt line {line_number}: {raw_line!r}")

            sample_id, text = parts
            prompts[sample_id] = text.strip()

    return prompts


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a balanced VietMeet STT manifest from the VIVOS test set."
    )

    parser.add_argument(
        "--vivos-root",
        type=Path,
        required=True,
        help="Path to the VIVOS test directory containing waves/ and prompts.txt.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Output JSONL manifest path.",
    )
    parser.add_argument(
        "--audio-output-dir",
        type=Path,
        default=Path("evaluation/datasets/stt_baseline/audio/vivos"),
        help="Directory where selected audio files will be copied.",
    )
    parser.add_argument(
        "--samples-per-speaker",
        type=int,
        default=1,
        help="Maximum number of samples selected from each speaker.",
    )
    parser.add_argument(
        "--max-samples",
        type=int,
        default=20,
        help="Maximum total number of selected samples.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Seed used for reproducible randomized sampling.",
    )
    parser.add_argument(
        "--randomize",
        action="store_true",
        help="Randomize speaker and per-speaker sample order reproducibly.",
    )

    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)

    vivos_root = args.vivos_root.resolve()
    waves_dir = vivos_root / "waves"
    prompts_path = vivos_root / "prompts.txt"

    if not waves_dir.is_dir():
        raise FileNotFoundError(f"Missing VIVOS waves directory: {waves_dir}")

    if not prompts_path.is_file():
        raise FileNotFoundError(f"Missing VIVOS prompts file: {prompts_path}")

    if args.samples_per_speaker < 1:
        raise ValueError("--samples-per-speaker must be at least 1")

    if args.max_samples < 1:
        raise ValueError("--max-samples must be at least 1")

    prompts = load_prompts(prompts_path)

    output_path = args.output.resolve()
    audio_output_dir = args.audio_output_dir.resolve()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    audio_output_dir.mkdir(parents=True, exist_ok=True)

    selected: list[tuple[str, Path, str]] = []
    selected_audio_paths: set[Path] = set()
    speaker_dirs = sorted(path for path in waves_dir.iterdir() if path.is_dir())
    randomizer = random.Random(args.seed) if args.randomize else None

    if randomizer is not None:
        randomizer.shuffle(speaker_dirs)

    for speaker_dir in speaker_dirs:
        speaker_samples = 0
        audio_paths = sorted(speaker_dir.glob("*.wav"))

        if randomizer is not None:
            randomizer.shuffle(audio_paths)

        for audio_path in audio_paths:
            resolved_audio_path = audio_path.resolve()
            if resolved_audio_path in selected_audio_paths:
                continue

            sample_id = audio_path.stem
            reference_text = prompts.get(sample_id)

            if reference_text is None:
                print(f"Skipping {sample_id}: transcript not found")
                continue

            selected.append((sample_id, audio_path, reference_text))
            selected_audio_paths.add(resolved_audio_path)
            speaker_samples += 1

            if len(selected) >= args.max_samples:
                break

            if speaker_samples >= args.samples_per_speaker:
                break

        if len(selected) >= args.max_samples:
            break

    if not selected:
        raise RuntimeError("No matching VIVOS samples were found")

    with output_path.open("w", encoding="utf-8", newline="\n") as manifest:
        for sample_id, source_audio, reference_text in selected:
            destination_audio = audio_output_dir / source_audio.name

            if source_audio.resolve() != destination_audio.resolve():
                shutil.copy2(source_audio, destination_audio)

            relative_audio_path = destination_audio.relative_to(output_path.parent)

            record = {
                "sample_id": f"vivos_{sample_id}",
                "audio_path": relative_audio_path.as_posix(),
                "reference_text": reference_text,
                "category": "public_clean_read_speech",
                "speaker_count": 1,
                "accent": "unknown",
                "noise_level": "low",
                "domain": "general",
                "contains_technical_terms": False,
                "notes": "VIVOS test split",
            }

            manifest.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"Randomized sampling: {str(args.randomize).lower()}")
    if args.randomize:
        print(f"Seed: {args.seed}")
    print(f"Created manifest: {output_path}")
    print(f"Selected samples: {len(selected)}")
    print(f"Copied audio to: {audio_output_dir}")


if __name__ == "__main__":
    main()
