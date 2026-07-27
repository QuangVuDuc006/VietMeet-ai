import json
from pathlib import Path

import pytest

from vietmeet.evaluation.manifest import ManifestValidationError, load_manifest


def valid_record(**overrides: object) -> dict[str, object]:
    return {
        "sample_id": "sample-1",
        "audio_path": "audio/sample.wav",
        "reference_text": "Xin chào mọi người.",
        "category": "clean",
        **overrides,
    }


def write_dataset(tmp_path: Path, records: list[object]) -> Path:
    audio_directory = tmp_path / "audio"
    audio_directory.mkdir(exist_ok=True)
    (audio_directory / "sample.wav").write_bytes(b"audio")
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records),
        encoding="utf-8",
    )
    return manifest


def issue_codes(error: ManifestValidationError) -> set[str]:
    return {issue.code for issue in error.issues}


def test_valid_manifest_loads_all_supported_fields(tmp_path: Path) -> None:
    manifest = write_dataset(
        tmp_path,
        [
            valid_record(
                duration_seconds=1.25,
                speaker_count=2,
                accent="miền Nam",
                noise_level="moderate",
                domain="engineering",
                contains_technical_terms=True,
                notes="reviewed",
            )
        ],
    )

    [sample] = load_manifest(manifest)

    assert sample.sample_id == "sample-1"
    assert sample.audio_path_display == "audio/sample.wav"
    assert sample.audio_path == (tmp_path / "audio" / "sample.wav").resolve()
    assert sample.duration_seconds == 1.25
    assert sample.speaker_count == 2
    assert sample.contains_technical_terms is True


def test_duplicate_sample_ids_are_rejected(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path, [valid_record(), valid_record()])

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert "duplicate_sample_id" in issue_codes(caught.value)


@pytest.mark.parametrize(
    ("overrides", "expected_code"),
    [
        ({"reference_text": "  "}, "empty_reference"),
        ({"duration_seconds": 0}, "invalid_duration"),
        ({"duration_seconds": -1}, "invalid_duration"),
        ({"duration_seconds": float("nan")}, "invalid_duration"),
        ({"duration_seconds": "1.0"}, "invalid_duration"),
        ({"speaker_count": 0}, "invalid_field"),
        ({"contains_technical_terms": "yes"}, "invalid_field"),
    ],
)
def test_invalid_fields_are_rejected(
    tmp_path: Path,
    overrides: dict[str, object],
    expected_code: str,
) -> None:
    manifest = write_dataset(tmp_path, [valid_record(**overrides)])

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert expected_code in issue_codes(caught.value)


def test_missing_required_field_is_rejected(tmp_path: Path) -> None:
    record = valid_record()
    del record["category"]
    manifest = write_dataset(tmp_path, [record])

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert "missing_field" in issue_codes(caught.value)


def test_missing_audio_file_is_rejected(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path, [valid_record(audio_path="audio/missing.wav")])

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert "missing_audio" in issue_codes(caught.value)


def test_path_traversal_outside_dataset_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.wav"
    outside.write_bytes(b"audio")
    manifest = write_dataset(tmp_path, [valid_record(audio_path="../outside.wav")])

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert "path_outside_dataset" in issue_codes(caught.value)


def test_absolute_audio_path_is_rejected(tmp_path: Path) -> None:
    audio = tmp_path / "audio" / "sample.wav"
    manifest = write_dataset(tmp_path, [valid_record(audio_path=str(audio.resolve()))])

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert "path_outside_dataset" in issue_codes(caught.value)


def test_malformed_json_and_non_object_records_are_rejected(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("not-json\n[]\n", encoding="utf-8")

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert issue_codes(caught.value) == {"malformed_json", "malformed_record"}


def test_unknown_fields_are_rejected_to_surface_manifest_typos(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path, [valid_record(categry="typo")])

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert "unknown_field" in issue_codes(caught.value)


def test_empty_manifest_is_rejected(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n", encoding="utf-8")

    with pytest.raises(ManifestValidationError) as caught:
        load_manifest(manifest)

    assert "empty_manifest" in issue_codes(caught.value)
