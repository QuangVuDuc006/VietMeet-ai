from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import pytest

from evaluation.real_meeting.hashing import (
    DatasetClosure,
    ModelIdentity,
    build_config_hash,
    build_dataset_hash,
    build_experiment_id,
    build_model_hash,
    build_run_id,
    build_test_hash,
    canonical_json_bytes,
    hash_file_inventory,
    sha256_bytes,
)
from evaluation.real_meeting.schema import BenchmarkConfig, DatasetRecord


def _descriptor(**changes: object) -> DatasetRecord:
    values: dict[str, object] = {
        "schema_version": "real_meeting_v1",
        "dataset_version": "1.0.0",
        "annotation_guideline_version": "1.0.0",
        "normalizer_version": "1.0.0",
        "privacy_classification": "private",
        "frozen": False,
    }
    values.update(changes)
    return DatasetRecord.model_validate(values)


def _config(**changes: object) -> BenchmarkConfig:
    values: dict[str, object] = {
        "schema_version": "real_meeting_v1",
        "dataset_id": "real_meeting_v1",
        "repetitions": 3,
        "warmup_runs": 1,
        "resource_sample_interval_ms": 100,
        "bootstrap_repetitions": 10_000,
        "bootstrap_seed": 7,
    }
    values.update(changes)
    return BenchmarkConfig.model_validate(values)


def test_canonical_json_normalizes_unicode_and_sorts_keys() -> None:
    composed = {"b": "café", "a": ["x", {"é": "value"}]}
    decomposed = {"a": ["x", {"e\u0301": "value"}], "b": "cafe\u0301"}

    assert canonical_json_bytes(composed) == canonical_json_bytes(decomposed)
    assert canonical_json_bytes(composed) == b'{"a":["x",{"\xc3\xa9":"value"}],"b":"caf\xc3\xa9"}'


def test_canonical_json_preserves_list_order() -> None:
    assert canonical_json_bytes(["first", "second"]) != canonical_json_bytes(
        ["second", "first"]
    )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_canonical_json_rejects_non_finite_numbers(value: float) -> None:
    with pytest.raises(ValueError):
        canonical_json_bytes({"value": value})


def test_sha256_bytes_uses_prefixed_lowercase_digest() -> None:
    assert sha256_bytes(b"benchmark") == (
        "sha256:0e89820860c342f2c7ec694d144023b10301c2accdd078cb5167a06d0c3d5bcc"
    )


def test_file_inventory_uses_posix_path_order_and_file_bytes(tmp_path: Path) -> None:
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / "a.wav").write_bytes(b"a")
    (tmp_path / "manifest.json").write_bytes(b"manifest")

    ordered = hash_file_inventory(
        tmp_path, (PurePosixPath("audio/a.wav"), PurePosixPath("manifest.json"))
    )
    reversed_paths = hash_file_inventory(
        tmp_path, (PurePosixPath("manifest.json"), PurePosixPath("audio/a.wav"))
    )

    assert ordered == reversed_paths


@pytest.mark.parametrize(
    "paths",
    [
        (PurePosixPath("manifest.json"), PurePosixPath("manifest.json")),
        (PurePosixPath("../outside.json"),),
        (PurePosixPath("/outside.json"),),
    ],
)
def test_file_inventory_rejects_duplicate_or_outside_paths(
    tmp_path: Path, paths: tuple[PurePosixPath, ...]
) -> None:
    (tmp_path / "manifest.json").write_bytes(b"manifest")

    with pytest.raises(ValueError):
        hash_file_inventory(tmp_path, paths)


def test_dataset_hash_excludes_embedded_dataset_and_test_hashes(tmp_path: Path) -> None:
    (tmp_path / "dataset.json").write_bytes(b"immutable descriptor source")
    closure = DatasetClosure((PurePosixPath("dataset.json"),), ({"meeting_id": "m-1"},))

    plain = build_dataset_hash(_descriptor(), closure, tmp_path)
    embedded = build_dataset_hash(
        _descriptor(dataset_hash="sha256:" + "a" * 64, test_hash="sha256:" + "b" * 64),
        closure,
        tmp_path,
    )

    assert plain == embedded


def test_test_hash_changes_when_a_frozen_test_transitive_record_changes(tmp_path: Path) -> None:
    (tmp_path / "audio.wav").write_bytes(b"audio")
    descriptor = _descriptor()
    complete_closure = DatasetClosure(
        (PurePosixPath("audio.wav"),),
        (
            {"excerpt_id": "test-1", "split": "frozen_test"},
            {"meeting_id": "meeting-1"},
            {"speaker_id": "speaker-1", "meeting_id": "meeting-1"},
            {"segment_id": "segment-1", "excerpt_id": "test-1", "text": "xin chao"},
        ),
    )
    changed_segment_closure = DatasetClosure(
        complete_closure.relative_paths,
        (
            *complete_closure.canonical_records[:-1],
            {"segment_id": "segment-1", "excerpt_id": "test-1", "text": "xin chào"},
        ),
    )

    assert build_test_hash(descriptor, complete_closure, tmp_path) != build_test_hash(
        descriptor, changed_segment_closure, tmp_path
    )


def test_config_hash_includes_resolved_defaults_and_configuration_changes() -> None:
    implicit_defaults = _config()
    explicit_defaults = _config(overlap_window_ms=10_000, chunk_duration_ms=300_000)
    changed_default = _config(use_gpu=True)

    assert build_config_hash(implicit_defaults) == build_config_hash(explicit_defaults)
    assert build_config_hash(implicit_defaults) != build_config_hash(changed_default)


def test_model_hash_uses_immutable_revision_without_file_inventory(tmp_path: Path) -> None:
    model_file = tmp_path / "weights.bin"
    model_file.write_bytes(b"first")
    model = ModelIdentity(provider="local", model_id="synthetic-model", revision="commit-123")

    before = build_model_hash(model, [model_file])
    model_file.write_bytes(b"changed")

    assert before == build_model_hash(model, [model_file])


def test_model_hash_uses_exact_file_inventory_without_revision(tmp_path: Path) -> None:
    model_file = tmp_path / "weights.bin"
    model_file.write_bytes(b"first")
    model = ModelIdentity(provider="local", model_id="synthetic-model")

    before = build_model_hash(model, [model_file])
    model_file.write_bytes(b"changed")

    assert before != build_model_hash(model, [model_file])


def test_model_file_inventory_is_stable_across_install_locations(tmp_path: Path) -> None:
    first_root = tmp_path / "first" / "model"
    second_root = tmp_path / "second" / "model"
    for root in (first_root, second_root):
        (root / "nested").mkdir(parents=True)
        (root / "config.json").write_bytes(b"config")
        (root / "nested" / "weights.bin").write_bytes(b"weights")
    model = ModelIdentity(provider="local", model_id="synthetic-model")

    assert build_model_hash(
        model, [first_root / "config.json", first_root / "nested" / "weights.bin"]
    ) == build_model_hash(
        model, [second_root / "config.json", second_root / "nested" / "weights.bin"]
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_model_file_inventory_rejects_nfc_collisions_in_any_order(
    tmp_path: Path, reverse: bool
) -> None:
    model_root = tmp_path / "model"
    model_root.mkdir()
    composed = model_root / "café.bin"
    decomposed = model_root / "cafe\u0301.bin"
    composed.write_bytes(b"first")
    decomposed.write_bytes(b"second")
    files = [composed, decomposed]
    if reverse:
        files.reverse()

    with pytest.raises(ValueError, match="NFC"):
        build_model_hash(ModelIdentity(provider="local", model_id="synthetic-model"), files)


def test_model_hash_requires_immutable_revision_or_files() -> None:
    with pytest.raises(ValueError):
        build_model_hash(ModelIdentity(provider="local", model_id="synthetic-model"), [])


def test_experiment_id_is_stable_for_same_identity_inputs() -> None:
    identity = (
        "sha256:" + "a" * 64,
        "sha256:" + "b" * 64,
        "sha256:" + "c" * 64,
        "sha256:" + "d" * 64,
        "deadbeef",
        "real_meeting_v1",
    )

    assert build_experiment_id(*identity) == build_experiment_id(*identity)


def test_run_id_is_distinct_for_distinct_attempt_nonces() -> None:
    now = datetime(2026, 7, 22, 12, 0, tzinfo=UTC)

    assert build_run_id(now, "attempt-a") != build_run_id(now, "attempt-b")


@pytest.mark.parametrize("nonce", [".", "../escape", "line\nbreak", "has space", "é", "x" * 65])
def test_run_id_rejects_unsafe_nonces(nonce: str) -> None:
    with pytest.raises(ValueError):
        build_run_id(datetime(2026, 7, 22, 12, 0, tzinfo=UTC), nonce)


def test_run_id_accepts_maximum_length_safe_nonce() -> None:
    run_id = build_run_id(datetime(2026, 7, 22, 12, 0, tzinfo=UTC), "a" * 64)

    assert run_id.endswith("-" + "a" * 64)


def test_run_id_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        build_run_id(datetime(2026, 7, 22, 12, 0), "attempt-a")


def test_run_id_converts_aware_datetime_to_filename_safe_utc() -> None:
    local_time = datetime(
        2026,
        7,
        22,
        19,
        30,
        45,
        123_456,
        tzinfo=timezone(timedelta(hours=7)),
    )

    assert build_run_id(local_time, "attempt_a") == (
        "run-20260722T123045.123456Z-attempt_a"
    )


def test_file_inventory_is_stable_across_root_locations(tmp_path: Path) -> None:
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    for root in (first_root, second_root):
        (root / "nested").mkdir(parents=True)
        (root / "nested" / "file.bin").write_bytes(b"same")

    paths = (PurePosixPath("nested/file.bin"),)
    assert hash_file_inventory(first_root, paths) == hash_file_inventory(second_root, paths)


@pytest.mark.parametrize("path", [PurePosixPath("."), PurePosixPath("nested/../file.bin")])
def test_file_inventory_rejects_lexical_dot_segments(tmp_path: Path, path: PurePosixPath) -> None:
    with pytest.raises(ValueError):
        hash_file_inventory(tmp_path, (path,))


def test_file_inventory_rejects_nfc_colliding_logical_paths(tmp_path: Path) -> None:
    composed = PurePosixPath("café.bin")
    decomposed = PurePosixPath("cafe\u0301.bin")
    (tmp_path / composed.as_posix()).write_bytes(b"first")
    (tmp_path / decomposed.as_posix()).write_bytes(b"second")

    with pytest.raises(ValueError, match="NFC"):
        hash_file_inventory(tmp_path, (composed, decomposed))
