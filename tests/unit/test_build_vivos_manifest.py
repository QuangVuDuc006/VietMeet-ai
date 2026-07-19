import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import pytest
from scripts.build_vivos_manifest import main


def create_vivos_dataset(
    root: Path,
    speaker_names: Iterable[str],
    samples_per_speaker: int,
) -> Path:
    waves_dir = root / "waves"
    prompt_lines: list[str] = []

    for speaker_name in speaker_names:
        speaker_dir = waves_dir / speaker_name
        speaker_dir.mkdir(parents=True)

        for sample_number in range(samples_per_speaker, 0, -1):
            sample_id = f"{speaker_name}_{sample_number:03d}"
            (speaker_dir / f"{sample_id}.wav").write_bytes(b"test audio")
            prompt_lines.append(f"{sample_id} Reference text for {sample_id}")

    root.mkdir(parents=True, exist_ok=True)
    (root / "prompts.txt").write_text("\n".join(prompt_lines) + "\n", encoding="utf-8")
    return root


def run_builder(
    tmp_path: Path,
    vivos_root: Path,
    run_name: str,
    extra_args: Iterable[str] = (),
) -> list[dict[str, object]]:
    run_dir = tmp_path / run_name
    manifest_path = run_dir / "manifest.jsonl"
    audio_output_dir = run_dir / "audio"

    main(
        [
            "--vivos-root",
            str(vivos_root),
            "--output",
            str(manifest_path),
            "--audio-output-dir",
            str(audio_output_dir),
            *extra_args,
        ]
    )

    return [json.loads(line) for line in manifest_path.read_text(encoding="utf-8").splitlines()]


def sample_ids(records: list[dict[str, object]]) -> list[str]:
    return [str(record["sample_id"]) for record in records]


def test_default_sampling_is_deterministic_and_sorted(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    vivos_root = create_vivos_dataset(tmp_path / "vivos", ["SPK_B", "SPK_A"], 3)

    records = run_builder(
        tmp_path,
        vivos_root,
        "default",
        ["--samples-per-speaker", "2"],
    )

    assert sample_ids(records) == [
        "vivos_SPK_A_001",
        "vivos_SPK_A_002",
        "vivos_SPK_B_001",
        "vivos_SPK_B_002",
    ]
    captured = capsys.readouterr()
    assert "Randomized sampling: false" in captured.out
    assert "Seed:" not in captured.out


def test_random_sampling_with_same_seed_has_same_selection(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    vivos_root = create_vivos_dataset(
        tmp_path / "vivos",
        ["SPK_A", "SPK_B", "SPK_C", "SPK_D", "SPK_E"],
        4,
    )
    arguments = [
        "--randomize",
        "--seed",
        "17",
        "--samples-per-speaker",
        "2",
        "--max-samples",
        "7",
    ]

    first = run_builder(tmp_path, vivos_root, "first", arguments)
    second = run_builder(tmp_path, vivos_root, "second", arguments)

    assert sample_ids(first) == sample_ids(second)
    captured = capsys.readouterr()
    assert captured.out.count("Randomized sampling: true") == 2
    assert captured.out.count("Seed: 17") == 2


def test_random_sampling_with_different_seeds_changes_selection(tmp_path: Path) -> None:
    vivos_root = create_vivos_dataset(
        tmp_path / "vivos",
        ["SPK_A", "SPK_B", "SPK_C", "SPK_D", "SPK_E"],
        4,
    )
    common_arguments = ["--randomize", "--samples-per-speaker", "2", "--max-samples", "7"]

    first = run_builder(tmp_path, vivos_root, "seed-1", [*common_arguments, "--seed", "1"])
    second = run_builder(tmp_path, vivos_root, "seed-2", [*common_arguments, "--seed", "2"])

    assert sample_ids(first) != sample_ids(second)


def test_random_sampling_respects_max_samples(tmp_path: Path) -> None:
    vivos_root = create_vivos_dataset(
        tmp_path / "vivos",
        ["SPK_A", "SPK_B", "SPK_C", "SPK_D"],
        4,
    )

    records = run_builder(
        tmp_path,
        vivos_root,
        "maximum",
        [
            "--randomize",
            "--seed",
            "23",
            "--samples-per-speaker",
            "3",
            "--max-samples",
            "5",
        ],
    )

    assert len(records) == 5
    assert len({record["audio_path"] for record in records}) == 5


def test_random_sampling_respects_samples_per_speaker(tmp_path: Path) -> None:
    vivos_root = create_vivos_dataset(
        tmp_path / "vivos",
        ["SPK_A", "SPK_B", "SPK_C"],
        4,
    )

    records = run_builder(
        tmp_path,
        vivos_root,
        "per-speaker",
        [
            "--randomize",
            "--seed",
            "29",
            "--samples-per-speaker",
            "2",
            "--max-samples",
            "20",
        ],
    )
    speaker_counts = Counter(
        sample_id.removeprefix("vivos_").rsplit("_", maxsplit=1)[0]
        for sample_id in sample_ids(records)
    )

    assert speaker_counts == {"SPK_A": 2, "SPK_B": 2, "SPK_C": 2}
