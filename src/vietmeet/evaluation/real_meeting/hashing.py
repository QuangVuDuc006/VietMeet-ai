"""Deterministic identities for real-meeting benchmark inputs and runs."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, is_dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path, PurePosixPath
from unicodedata import normalize

from pydantic import BaseModel

from vietmeet.evaluation.real_meeting.schema import BenchmarkConfig, DatasetRecord

_RUN_NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@dataclass(frozen=True, slots=True)
class DatasetClosure:
    """The files and canonical records that make up a hashable dataset closure."""

    relative_paths: tuple[PurePosixPath, ...]
    canonical_records: tuple[object, ...]


@dataclass(frozen=True, slots=True)
class ModelIdentity:
    """Provider identity, with an optional immutable resolved revision."""

    provider: str
    model_id: str
    revision: str | None = None


def canonical_json_bytes(value: object) -> bytes:
    """Return NFC-normalized, deterministic JSON encoded as UTF-8 bytes."""

    normalized_value = _normalize_json_value(value)
    return json.dumps(
        normalized_value,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    """Return a labeled lowercase SHA-256 digest for *data*."""

    return f"sha256:{sha256(data).hexdigest()}"


def hash_file_inventory(root: Path, relative_paths: Iterable[PurePosixPath]) -> str:
    """Hash a sorted inventory of files rooted under *root*."""

    resolved_root = root.resolve()
    inventory: list[dict[str, str]] = []
    seen_paths: set[Path] = set()
    seen_logical_paths: set[str] = set()
    for relative_path in relative_paths:
        if (
            relative_path.is_absolute()
            or not relative_path.parts
            or any(part in {".", ".."} for part in relative_path.parts)
        ):
            raise ValueError("inventory paths must be relative POSIX paths")
        normalized_logical_path = normalize("NFC", relative_path.as_posix())
        if normalized_logical_path in seen_logical_paths:
            raise ValueError("inventory paths collide after NFC normalization")
        seen_logical_paths.add(normalized_logical_path)
        candidate = (resolved_root / relative_path.as_posix()).resolve()
        if not candidate.is_relative_to(resolved_root):
            raise ValueError("inventory path is outside the supplied root")
        if candidate in seen_paths:
            raise ValueError("duplicate inventory path")
        seen_paths.add(candidate)
        inventory.append(
            {
                "path": normalize("NFC", candidate.relative_to(resolved_root).as_posix()),
                "sha256": sha256_bytes(candidate.read_bytes()),
            }
        )
    inventory.sort(key=lambda entry: entry["path"])
    return sha256_bytes(canonical_json_bytes(inventory))


def build_dataset_hash(descriptor: DatasetRecord, closure: DatasetClosure, root: Path) -> str:
    """Hash a dataset descriptor without its self-referential hash fields."""

    return _build_closure_hash("dataset", descriptor, closure, root)


def build_test_hash(descriptor: DatasetRecord, closure: DatasetClosure, root: Path) -> str:
    """Hash a caller-validated frozen-test transitive closure."""

    return _build_closure_hash("frozen_test", descriptor, closure, root)


def build_config_hash(config: BenchmarkConfig) -> str:
    """Hash all resolved benchmark configuration fields, including defaults."""

    return sha256_bytes(canonical_json_bytes(config.model_dump(mode="json")))


def build_model_hash(model: ModelIdentity, files: Sequence[Path]) -> str:
    """Hash an immutable revision, or an exact inventory when no revision exists."""

    identity: dict[str, object] = {"provider": model.provider, "model_id": model.model_id}
    if model.revision:
        identity["revision"] = model.revision
        return sha256_bytes(canonical_json_bytes(identity))
    if not files:
        raise ValueError("model identity requires an immutable revision or file inventory")

    inventory: list[dict[str, str]] = []
    seen_paths: set[Path] = set()
    seen_logical_paths: set[str] = set()
    resolved_paths = [file_path.resolve() for file_path in files]
    common_root = Path(os.path.commonpath([str(path.parent) for path in resolved_paths]))
    for resolved_path in resolved_paths:
        if resolved_path in seen_paths:
            raise ValueError("duplicate model file")
        seen_paths.add(resolved_path)
        logical_path = normalize("NFC", resolved_path.relative_to(common_root).as_posix())
        if logical_path in seen_logical_paths:
            raise ValueError("model file paths collide after NFC normalization")
        seen_logical_paths.add(logical_path)
        inventory.append(
            {
                "path": logical_path,
                "sha256": sha256_bytes(resolved_path.read_bytes()),
            }
        )
    inventory.sort(key=lambda entry: entry["path"])
    identity["files"] = inventory
    return sha256_bytes(canonical_json_bytes(identity))


def build_experiment_id(
    dataset_hash: str,
    test_hash: str,
    config_hash: str,
    model_hash: str,
    git_commit: str,
    schema_version: str,
) -> str:
    """Build the stable content identity for an experiment definition."""

    return sha256_bytes(
        canonical_json_bytes(
            {
                "dataset_hash": dataset_hash,
                "test_hash": test_hash,
                "config_hash": config_hash,
                "model_hash": model_hash,
                "git_commit": git_commit,
                "schema_version": schema_version,
            }
        )
    )


def build_run_id(now: datetime, nonce: str) -> str:
    """Build a readable, unique identifier for one execution attempt."""

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("run datetime must be timezone-aware")
    if _RUN_NONCE_PATTERN.fullmatch(nonce) is None:
        raise ValueError(
            "run nonce must contain 1-64 ASCII letters, digits, underscores, or hyphens"
        )
    timestamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    return f"run-{timestamp}-{nonce}"


def _build_closure_hash(
    kind: str, descriptor: DatasetRecord, closure: DatasetClosure, root: Path
) -> str:
    descriptor_data = descriptor.model_dump(mode="json")
    descriptor_data.pop("dataset_hash")
    descriptor_data.pop("test_hash")
    return sha256_bytes(
        canonical_json_bytes(
            {
                "kind": kind,
                "descriptor": descriptor_data,
                "records": closure.canonical_records,
                "file_inventory": hash_file_inventory(root, closure.relative_paths),
            }
        )
    )


def _normalize_json_value(value: object) -> object:
    if isinstance(value, BaseModel):
        return _normalize_json_value(value.model_dump(mode="json"))
    if is_dataclass(value) and not isinstance(value, type):
        return _normalize_json_value(asdict(value))
    if isinstance(value, str):
        return normalize("NFC", value)
    if isinstance(value, Mapping):
        normalized: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("canonical JSON object keys must be strings")
            normalized_key = normalize("NFC", key)
            if normalized_key in normalized:
                raise ValueError("canonical JSON has duplicate normalized object keys")
            normalized[normalized_key] = _normalize_json_value(item)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_normalize_json_value(item) for item in value]
    return value
