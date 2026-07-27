"""Durable, capability-confined state for real-meeting benchmark runs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Literal

from vietmeet.evaluation.real_meeting.privacy import ValidatedPrivateLocation
from vietmeet.evaluation.real_meeting.schema import RunRecord

_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_MEETING_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SHA256_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")


class RunState(StrEnum):
    """Persisted run states accepted by :class:`RunRecord`."""

    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_FAILURES = "completed_with_failures"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class RunFailure:
    """A structured, privacy-safe run failure."""

    code: str
    meeting_id: str | None = None
    message: str | None = None

    def __post_init__(self) -> None:
        if type(self.code) is not str:
            raise TypeError("run failure code must be a string")
        if not _CODE_PATTERN.fullmatch(self.code):
            raise ValueError("run failure code is unsafe or out of bounds")
        if self.meeting_id is not None:
            if type(self.meeting_id) is not str:
                raise TypeError("run failure meeting_id must be a string")
            if not _MEETING_ID_PATTERN.fullmatch(self.meeting_id):
                raise ValueError("run failure meeting_id is unsafe or out of bounds")
        if self.message is not None:
            if type(self.message) is not str:
                raise TypeError("run failure message must be a string")
            if len(self.message) > 1024:
                raise ValueError("run failure message is out of bounds")


@dataclass(frozen=True, slots=True)
class ArtifactRecord:
    """Expected identity of one private run artifact."""

    relative_path: PurePosixPath
    sha256: str
    size_bytes: int
    scope: Literal["private", "public"] = "private"

    def __post_init__(self) -> None:
        if not isinstance(self.relative_path, PurePosixPath):
            raise TypeError("artifact paths must use PurePosixPath")
        if not _SHA256_PATTERN.fullmatch(self.sha256):
            raise ValueError("artifact sha256 must be a prefixed lowercase SHA-256")
        if type(self.size_bytes) is not int:
            raise TypeError("artifact size_bytes must be an integer")
        if self.size_bytes < 0:
            raise ValueError("artifact size_bytes must be non-negative")
        if type(self.scope) is not str or self.scope not in {"private", "public"}:
            raise ValueError("artifact scope must be private or public")


@dataclass(frozen=True, slots=True)
class _PreviousGeneration:
    target_relative_path: PurePosixPath
    backup_relative_path: PurePosixPath
    backup_path: Path
    identity: tuple[object, object]
    data: bytes


@dataclass(slots=True)
class RunJournal:
    """Own atomic checkpoints and finalization for a single private run."""

    location: ValidatedPrivateLocation
    run_path: PurePosixPath
    _record: RunRecord
    _state: RunState
    _checkpoint_keys: set[str]
    _finalized: bool = False
    _lock: object = field(default_factory=threading.RLock, repr=False)

    @classmethod
    def create(
        cls,
        location: ValidatedPrivateLocation,
        run_path: PurePosixPath,
        record: RunRecord,
    ) -> RunJournal:
        """Create a new run and persist its initial record before checkpoints."""

        if not isinstance(location, ValidatedPrivateLocation):
            raise TypeError("validated private location required")
        if not isinstance(run_path, PurePosixPath):
            raise TypeError("run paths must use PurePosixPath")
        if record.status != RunState.RUNNING.value:
            raise ValueError("a run journal requires a running initial record")

        run_record_path = run_path / "run.json"
        run_probe = location.resolve_output(run_path / "__journal_probe__")
        if run_probe.parent.exists():
            raise FileExistsError("run directory already exists")

        location.create_output_directory(run_path)
        _atomic_write(location, run_record_path, _json_bytes(record.model_dump(mode="json")))
        location.create_output_directory(run_path / "checkpoints")
        return cls(
            location=location,
            run_path=run_path,
            _record=record,
            _state=RunState.RUNNING,
            _checkpoint_keys=set(),
        )

    def checkpoint(self, meeting_id: str, payload: Mapping[str, object]) -> None:
        with self._lock:
            self._checkpoint(meeting_id, payload)

    def _checkpoint(self, meeting_id: str, payload: Mapping[str, object]) -> None:
        """Persist exactly one atomic checkpoint for a meeting."""

        if self._state is not RunState.RUNNING:
            raise ValueError("checkpoints require a running journal")
        if not isinstance(meeting_id, str) or not _MEETING_ID_PATTERN.fullmatch(meeting_id):
            raise ValueError("meeting_id must be a safe non-empty identifier")
        if not isinstance(payload, Mapping):
            raise TypeError("checkpoint payload must be a mapping")

        checkpoint_key = os.path.normcase(meeting_id)
        relative_path = self.run_path / "checkpoints" / f"{meeting_id}.json"
        target = self.location.resolve_output(relative_path)
        if checkpoint_key in self._checkpoint_keys or target.exists():
            raise ValueError("duplicate checkpoint for meeting")

        document = {"meeting_id": meeting_id, "payload": dict(payload)}
        try:
            serialized = _json_bytes(document)
        except (TypeError, ValueError):
            raise ValueError("checkpoint payload must be valid JSON") from None
        _atomic_write(self.location, relative_path, serialized)
        self._checkpoint_keys.add(checkpoint_key)

    def transition(self, state: RunState, *, failures: Sequence[RunFailure]) -> None:
        with self._lock:
            self._transition(state, failures=failures)

    def _transition(self, state: RunState, *, failures: Sequence[RunFailure]) -> None:
        """Commit the journal's one immutable terminal transition."""

        if not isinstance(state, RunState):
            raise TypeError("state must be a RunState")
        if state is RunState.RUNNING:
            raise ValueError("transition destination must be terminal")
        if self._state is not RunState.RUNNING:
            raise ValueError(f"cannot transition a {self._state.value} run")
        if any(not isinstance(failure, RunFailure) for failure in failures):
            raise TypeError("failures must contain RunFailure records")

        failure_records = [
            {
                "code": failure.code,
                "meeting_id": failure.meeting_id,
                "message": failure.message,
            }
            for failure in failures
        ]
        completed_at = datetime.now(UTC)
        record_payload = self._record.model_dump(mode="python")
        record_payload.update(
            {
                "status": state.value,
                "started_at": self._record.started_at or completed_at,
                "completed_at": completed_at,
            }
        )
        terminal_record = RunRecord.model_validate(record_payload)

        _atomic_write(
            self.location,
            self.run_path / "failures.json",
            _json_bytes(failure_records),
        )
        _atomic_write(
            self.location,
            self.run_path / "run.json",
            _json_bytes(terminal_record.model_dump(mode="json")),
        )
        self._record = terminal_record
        self._state = state

    def finalize(self, artifacts: Sequence[ArtifactRecord]) -> None:
        with self._lock:
            self._finalize(artifacts)

    def _finalize(self, artifacts: Sequence[ArtifactRecord]) -> None:
        """Verify artifacts, persist their inventory, then write ``_COMPLETE`` last."""

        if self._state not in {RunState.COMPLETED, RunState.COMPLETED_WITH_FAILURES}:
            raise ValueError("finalization requires a successful terminal run state")
        if self._finalized:
            raise ValueError("run journal is already finalized")
        if any(not isinstance(artifact, ArtifactRecord) for artifact in artifacts):
            raise TypeError("artifacts must contain ArtifactRecord values")
        if any(artifact.scope != "private" for artifact in artifacts):
            raise ValueError("finalize accepts private artifact scope only")

        ordered = sorted(artifacts, key=lambda artifact: artifact.relative_path.as_posix())
        seen: set[str] = set()
        inventory: list[dict[str, object]] = []
        for artifact in ordered:
            key = os.path.normcase(artifact.relative_path.as_posix())
            if key in seen:
                raise ValueError("duplicate artifact path")
            seen.add(key)
            try:
                data = self.location.read_bytes(artifact.relative_path)
            except (FileNotFoundError, ValueError):
                raise ValueError("artifact could not be verified") from None
            digest = f"sha256:{hashlib.sha256(data).hexdigest()}"
            if len(data) != artifact.size_bytes or digest != artifact.sha256:
                raise ValueError("artifact integrity mismatch")
            inventory.append(
                {
                    "relative_path": artifact.relative_path.as_posix(),
                    "sha256": artifact.sha256,
                    "size_bytes": artifact.size_bytes,
                }
            )

        _atomic_write(
            self.location,
            self.run_path / "artifacts.json",
            _json_bytes({"artifacts": inventory}),
        )
        for artifact in ordered:
            try:
                current_data = self.location.read_bytes(artifact.relative_path)
            except (FileNotFoundError, ValueError):
                raise ValueError("artifact changed before completion") from None
            current_digest = f"sha256:{hashlib.sha256(current_data).hexdigest()}"
            if len(current_data) != artifact.size_bytes or current_digest != artifact.sha256:
                raise ValueError("artifact changed before completion")
        _atomic_write(
            self.location,
            self.run_path / "_COMPLETE",
            b"",
            sync_directory=False,
        )
        self._finalized = True


def _json_bytes(payload: object) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _atomic_write(
    location: ValidatedPrivateLocation,
    relative_path: PurePosixPath,
    data: bytes,
    *,
    sync_directory: bool = True,
) -> None:
    temporary_path = relative_path.with_name(f".{relative_path.name}.{uuid.uuid4().hex}.tmp")
    temporary = location.resolve_output(temporary_path)
    root_identity = _path_identity(location.root)
    parent_identity = _path_identity(temporary.parent)
    handle = None
    temporary_identity: tuple[object, object] | None = None
    replaced = False
    previous: _PreviousGeneration | None = None
    backup_cleaned = False
    try:
        handle = open(temporary, "xb")  # noqa: SIM115 - spans capability revalidation
        try:
            opened_metadata = os.fstat(handle.fileno())
        except OSError:
            raise ValueError("private temporary output identity is unavailable") from None
        temporary_identity = _file_identity(opened_metadata)
        temporary_identity = _verify_opened_temporary(location, temporary_path, handle)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
        _verify_opened_temporary(location, temporary_path, handle)
        handle.close()
        handle = None
        source = location.resolve_output(temporary_path)
        if _safe_identity(source) != temporary_identity:
            raise ValueError("private temporary output changed before replace")
        target = location.resolve_output(relative_path)
        previous = _backup_existing_target(location, relative_path, target)
        # Backup is a mutable filesystem operation. Re-resolve every capability
        # path immediately afterwards so a root/parent swap cannot redirect the
        # staged private file into the old tree at os.replace time.
        target = location.resolve_output(relative_path)
        source = location.resolve_output(temporary_path)
        if _path_identity(location.root) != root_identity:
            raise ValueError("private root changed after validation")
        if (
            _path_identity(source.parent) != parent_identity
            or _path_identity(target.parent) != parent_identity
        ):
            raise ValueError("private output directory changed after validation")
        if _safe_identity(source) != temporary_identity:
            raise ValueError("private temporary output changed before replace")
        os.replace(source, target)
        replaced = True
        target_identity = _safe_identity(target)
        try:
            target_data = location.read_bytes(relative_path)
        except (FileNotFoundError, ValueError):
            if previous is not None:
                restored = _restore_previous_generation(location, target, previous, target_identity)
                if restored:
                    _unlink_if_identity(previous.backup_path, previous.identity)
                    backup_cleaned = True
            else:
                _unlink_if_identity(target, target_identity)
            raise ValueError("private atomic write verification failed") from None
        if target_identity != temporary_identity or target_data != data:
            if previous is not None:
                if _restore_previous_generation(location, target, previous, target_identity):
                    _unlink_if_identity(previous.backup_path, previous.identity)
                    backup_cleaned = True
            else:
                _unlink_if_identity(target, target_identity)
            raise ValueError("private atomic write verification failed")
        if previous is not None:
            _unlink_if_identity(previous.backup_path, previous.identity)
            backup_cleaned = True
        if sync_directory:
            _fsync_directory(target.parent)
    except ValueError:
        raise
    except OSError:
        raise ValueError("private atomic write failed") from None
    finally:
        if handle is not None:
            try:
                handle.seek(0)
                handle.truncate(0)
                handle.flush()
                os.fsync(handle.fileno())
            except OSError:
                pass
            finally:
                handle.close()
        if not replaced:
            _remove_temporary_if_identity(
                location,
                temporary_path,
                temporary,
                temporary_identity,
                root_identity,
                parent_identity,
            )
        if previous is not None and not replaced and not backup_cleaned:
            _unlink_if_identity(previous.backup_path, previous.identity)


def _write_capability_file(
    location: ValidatedPrivateLocation,
    relative_path: PurePosixPath,
    data: bytes,
) -> tuple[Path, tuple[object, object]]:
    target = location.resolve_output(relative_path)
    root_identity = _path_identity(location.root)
    parent_identity = _path_identity(target.parent)
    handle = None
    target_identity: tuple[object, object] | None = None
    completed = False
    try:
        handle = open(target, "xb")  # noqa: SIM115 - spans capability revalidation
        try:
            opened_metadata = os.fstat(handle.fileno())
        except OSError:
            raise ValueError("private output identity is unavailable") from None
        target_identity = _file_identity(opened_metadata)
        target_identity = _verify_opened_temporary(location, relative_path, handle)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
        _verify_opened_temporary(location, relative_path, handle)
        handle.close()
        handle = None
        resolved = location.resolve_output(relative_path)
        if _safe_identity(resolved) != target_identity:
            raise ValueError("private output changed before completion")
        if location.read_bytes(relative_path) != data:
            raise ValueError("private output verification failed")
        _fsync_directory(resolved.parent)
        completed = True
        return resolved, target_identity
    except ValueError:
        raise
    except OSError:
        raise ValueError("private output write failed") from None
    finally:
        if handle is not None:
            try:
                handle.seek(0)
                handle.truncate(0)
                handle.flush()
                os.fsync(handle.fileno())
            except OSError:
                pass
            finally:
                handle.close()
        if not completed:
            _remove_temporary_if_identity(
                location,
                relative_path,
                target,
                target_identity,
                root_identity,
                parent_identity,
            )


def _backup_existing_target(
    location: ValidatedPrivateLocation,
    relative_path: PurePosixPath,
    target: Path,
) -> _PreviousGeneration | None:
    try:
        metadata = os.stat(target, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError:
        raise ValueError("private target identity is unavailable") from None
    if not stat.S_ISREG(metadata.st_mode):
        raise ValueError("private target is not a regular file")
    identity = _file_identity(metadata)
    try:
        data = location.read_bytes(relative_path)
    except (FileNotFoundError, ValueError):
        raise ValueError("private target could not be backed up") from None
    if _safe_identity(target) != identity:
        raise ValueError("private target changed during backup")

    backup_relative_path = relative_path.with_name(f".{relative_path.name}.{uuid.uuid4().hex}.bak")
    backup_path, backup_identity = _write_capability_file(location, backup_relative_path, data)
    try:
        if location.read_bytes(backup_relative_path) != data:
            raise ValueError("private target backup verification failed")
    except (FileNotFoundError, ValueError):
        _unlink_if_identity(backup_path, backup_identity)
        raise ValueError("private target backup verification failed") from None
    return _PreviousGeneration(
        target_relative_path=relative_path,
        backup_relative_path=backup_relative_path,
        backup_path=backup_path,
        identity=backup_identity,
        data=data,
    )


def _restore_previous_generation(
    location: ValidatedPrivateLocation,
    target: Path,
    previous: _PreviousGeneration,
    current_identity: tuple[object, object] | None,
) -> bool:
    if current_identity is None or _safe_regular_identity(target) != current_identity:
        return False
    if _safe_regular_identity(previous.backup_path) != previous.identity:
        return False
    restore_relative_path = previous.target_relative_path.with_name(
        f".{previous.target_relative_path.name}.{uuid.uuid4().hex}.restore"
    )
    restore_path: Path | None = None
    restore_identity: tuple[object, object] | None = None
    try:
        if location.read_bytes(previous.backup_relative_path) != previous.data:
            return False
        restore_path, restore_identity = _write_capability_file(
            location, restore_relative_path, previous.data
        )
        if _safe_regular_identity(target) != current_identity:
            return False
        target_path = location.resolve_output(previous.target_relative_path)
        if target_path != target:
            return False
        os.replace(restore_path, target_path)
        if _safe_regular_identity(target_path) != restore_identity:
            return False
        if location.read_bytes(previous.target_relative_path) != previous.data:
            return False
        _fsync_directory(target_path.parent)
        return True
    except (FileNotFoundError, OSError, ValueError):
        return False
    finally:
        if restore_path is not None and restore_identity is not None:
            _unlink_if_identity(restore_path, restore_identity)


def _verify_opened_temporary(
    location: ValidatedPrivateLocation,
    relative_path: PurePosixPath,
    handle: object,
) -> tuple[object, object]:
    current = location.resolve_output(relative_path)
    try:
        path_metadata = os.stat(current, follow_symlinks=False)
        handle_metadata = os.fstat(handle.fileno())
    except OSError:
        raise ValueError("private temporary output identity is unavailable") from None
    path_identity = _file_identity(path_metadata)
    if not stat.S_ISREG(path_metadata.st_mode) or path_identity != _file_identity(handle_metadata):
        raise ValueError("private temporary output changed during open")
    return path_identity


def _file_identity(metadata: object) -> tuple[object, object]:
    return (getattr(metadata, "st_dev", None), getattr(metadata, "st_ino", None))


def _path_identity(path: os.PathLike[str]) -> tuple[object, object]:
    try:
        return _file_identity(os.stat(path, follow_symlinks=False))
    except OSError:
        raise ValueError("private output identity is unavailable") from None


def _remove_temporary_if_identity(
    location: ValidatedPrivateLocation,
    relative_path: PurePosixPath,
    temporary: Path,
    identity: tuple[object, object] | None,
    root_identity: tuple[object, object],
    parent_identity: tuple[object, object],
) -> None:
    if identity is None:
        return
    candidates = [temporary]
    for root in _directories_with_identity(location.root.parent, root_identity):
        expected_parent = root.joinpath(*relative_path.parent.parts)
        candidates.append(expected_parent / relative_path.name)
        if _safe_identity(expected_parent) != parent_identity:
            for moved_parent in _directories_with_identity(expected_parent.parent, parent_identity):
                candidates.append(moved_parent / relative_path.name)

    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.normcase(str(candidate))
        if key in seen:
            continue
        seen.add(key)
        _unlink_if_identity(candidate, identity)


def _directories_with_identity(parent: Path, identity: tuple[object, object]) -> list[Path]:
    matches: list[Path] = []
    try:
        with os.scandir(parent) as entries:
            for entry in entries:
                try:
                    metadata = os.stat(entry.path, follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISDIR(metadata.st_mode) and _file_identity(metadata) == identity:
                    matches.append(Path(entry.path))
    except OSError:
        return []
    return matches


def _safe_identity(path: Path) -> tuple[object, object] | None:
    try:
        return _file_identity(os.stat(path, follow_symlinks=False))
    except OSError:
        return None


def _safe_regular_identity(path: Path) -> tuple[object, object] | None:
    try:
        metadata = os.stat(path, follow_symlinks=False)
    except OSError:
        return None
    if not stat.S_ISREG(metadata.st_mode):
        return None
    return _file_identity(metadata)


def _unlink_if_identity(path: Path, identity: tuple[object, object]) -> None:
    try:
        metadata = os.stat(path, follow_symlinks=False)
        if stat.S_ISREG(metadata.st_mode) and _file_identity(metadata) == identity:
            os.unlink(path)
    except OSError:
        pass


def _fsync_directory(directory: os.PathLike[str]) -> None:
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)
