"""Collect and remove one meeting's local artifacts without crossing storage roots."""

from __future__ import annotations

import logging
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from vietmeet.api.core.config import Settings
from vietmeet.api.models import Meeting

logger = logging.getLogger(__name__)

_ORIGINAL_AUDIO_SUFFIXES = frozenset({".wav", ".mp3", ".m4a"})


class MeetingArtifactError(Exception):
    """Base class for meeting artifact failures without sensitive path details."""


class InvalidMeetingArtifactPathError(MeetingArtifactError):
    """A stored artifact reference does not satisfy the current storage contract."""


class MeetingArtifactDeletionError(MeetingArtifactError):
    """One or more validated artifacts could not be removed."""


@dataclass(frozen=True, slots=True)
class MeetingArtifact:
    """One validated file owned only by the meeting being deleted."""

    kind: str
    path: Path
    storage_root: Path


def _normalized_storage_key(storage_key: str) -> PurePosixPath:
    if not storage_key or "\x00" in storage_key:
        raise InvalidMeetingArtifactPathError

    normalized = storage_key.replace("\\", "/")
    posix_key = PurePosixPath(normalized)
    windows_key = PureWindowsPath(storage_key)
    if (
        posix_key.is_absolute()
        or windows_key.is_absolute()
        or bool(windows_key.drive)
        or not posix_key.parts
        or any(part in {"", ".", ".."} for part in posix_key.parts)
    ):
        raise InvalidMeetingArtifactPathError
    return posix_key


def _contains_symlink(root: Path, relative_parts: tuple[str, ...]) -> bool:
    current = root
    for part in relative_parts:
        current = current / part
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise InvalidMeetingArtifactPathError from exc
        if stat.S_ISLNK(metadata.st_mode):
            return True
    return False


def validate_storage_path(storage_root: Path, storage_key: str) -> Path:
    """Resolve a relative storage key and reject traversal, links, and directories."""

    key = _normalized_storage_key(storage_key)
    try:
        resolved_root = storage_root.expanduser().resolve(strict=False)
        if resolved_root.exists() and not resolved_root.is_dir():
            raise InvalidMeetingArtifactPathError
        if _contains_symlink(resolved_root, key.parts):
            raise InvalidMeetingArtifactPathError
        candidate = (resolved_root / Path(*key.parts)).resolve(strict=False)
        if not candidate.is_relative_to(resolved_root):
            raise InvalidMeetingArtifactPathError
        try:
            metadata = candidate.lstat()
        except FileNotFoundError:
            return candidate
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
            raise InvalidMeetingArtifactPathError
    except InvalidMeetingArtifactPathError:
        raise
    except (OSError, RuntimeError) as exc:
        raise InvalidMeetingArtifactPathError from exc
    return candidate


def _validate_original_audio_key(storage_key: str) -> PurePosixPath:
    key = _normalized_storage_key(storage_key)
    if len(key.parts) != 1 or key.suffix.lower() not in _ORIGINAL_AUDIO_SUFFIXES:
        raise InvalidMeetingArtifactPathError
    try:
        UUID(key.stem)
    except ValueError as exc:
        raise InvalidMeetingArtifactPathError from exc
    return key


def validate_original_audio_key(storage_key: str) -> PurePosixPath:
    """Validate the server-generated original-audio storage key."""

    return _validate_original_audio_key(storage_key)


def _validate_deletable_original_audio_key(storage_key: str) -> PurePosixPath:
    """Validate current and legacy original-audio keys for safe cleanup.

    Uploads created by the current API have a UUID filename at the storage root.
    Older test and development records can contain a nested relative key. Deletion
    may clean those records as long as the key still resolves safely below the
    configured upload root; retry continues to require the stricter current layout.
    """

    key = _normalized_storage_key(storage_key)
    if key.suffix.lower() not in _ORIGINAL_AUDIO_SUFFIXES:
        raise InvalidMeetingArtifactPathError
    return key


def _validate_processed_audio_key(storage_key: str, meeting_id: UUID) -> PurePosixPath:
    key = _normalized_storage_key(storage_key)
    if len(key.parts) != 1 or key.as_posix() != f"{meeting_id}.wav":
        raise InvalidMeetingArtifactPathError
    return key


def validate_processed_audio_key(storage_key: str, meeting_id: UUID) -> PurePosixPath:
    """Validate a canonical processed-audio storage key for one meeting."""

    return _validate_processed_audio_key(storage_key, meeting_id)


def _other_meeting_artifact_paths(
    db: Session,
    *,
    meeting_id: UUID,
    settings: Settings,
) -> set[Path]:
    protected: set[Path] = set()
    rows = db.execute(
        select(
            Meeting.id,
            Meeting.audio_path,
            Meeting.processed_audio_path,
        ).where(Meeting.id != meeting_id)
    ).all()
    for other_id, audio_key, processed_key in rows:
        try:
            _validate_deletable_original_audio_key(audio_key)
            protected.add(validate_storage_path(settings.upload_directory, audio_key))
        except InvalidMeetingArtifactPathError:
            pass
        if processed_key is None:
            continue
        try:
            _validate_processed_audio_key(processed_key, other_id)
            protected.add(
                validate_storage_path(
                    settings.processed_audio_directory,
                    processed_key,
                )
            )
        except InvalidMeetingArtifactPathError:
            pass
    return protected


def collect_meeting_artifacts(
    db: Session,
    *,
    meeting: Meeting,
    settings: Settings,
) -> tuple[MeetingArtifact, ...]:
    """Preflight all current-layout artifacts and exclude files referenced elsewhere."""

    original_key = _validate_deletable_original_audio_key(meeting.audio_path)
    candidates = [
        MeetingArtifact(
            kind="original_audio",
            path=validate_storage_path(
                settings.upload_directory,
                original_key.as_posix(),
            ),
            storage_root=settings.upload_directory.expanduser().resolve(strict=False),
        )
    ]

    expected_processed_key = f"{meeting.id}.wav"
    if meeting.processed_audio_path is not None:
        _validate_processed_audio_key(meeting.processed_audio_path, meeting.id)
        candidates.append(
            MeetingArtifact(
                kind="processed_audio",
                path=validate_storage_path(
                    settings.processed_audio_directory,
                    meeting.processed_audio_path,
                ),
                storage_root=(
                    settings.processed_audio_directory.expanduser().resolve(strict=False)
                ),
            )
        )

    # The worker derives these paths from the meeting UUID before the final key is
    # persisted. Include both so failed/crashed preprocessing does not leave an orphan.
    for kind, storage_key in (
        ("processed_audio", expected_processed_key),
        ("processed_audio_temporary", f"{meeting.id}.processing.wav"),
    ):
        candidates.append(
            MeetingArtifact(
                kind=kind,
                path=validate_storage_path(
                    settings.processed_audio_directory,
                    storage_key,
                ),
                storage_root=(
                    settings.processed_audio_directory.expanduser().resolve(strict=False)
                ),
            )
        )

    protected = _other_meeting_artifact_paths(
        db,
        meeting_id=meeting.id,
        settings=settings,
    )
    unique: dict[Path, MeetingArtifact] = {}
    for artifact in candidates:
        if artifact.path not in protected:
            unique.setdefault(artifact.path, artifact)
    return tuple(unique.values())


def _preflight_existing_artifact(artifact: MeetingArtifact) -> bool:
    try:
        relative_key = artifact.path.relative_to(artifact.storage_root).as_posix()
    except ValueError as exc:
        raise InvalidMeetingArtifactPathError from exc
    validated = validate_storage_path(artifact.storage_root, relative_key)
    if validated != artifact.path:
        raise InvalidMeetingArtifactPathError
    return validated.exists()


def _unlink_artifact(artifact: MeetingArtifact) -> None:
    try:
        artifact.path.unlink(missing_ok=True)
    except OSError as exc:
        raise MeetingArtifactDeletionError from exc


def delete_meeting_artifacts(artifacts: tuple[MeetingArtifact, ...]) -> None:
    """Delete only preflighted regular files; missing files are already clean."""

    existing = tuple(artifact for artifact in artifacts if _preflight_existing_artifact(artifact))
    for artifact in existing:
        _unlink_artifact(artifact)


def cleanup_empty_artifact_directories(
    artifacts: tuple[MeetingArtifact, ...],
) -> None:
    """Best-effort removal of empty descendants without ever removing a storage root."""

    for artifact in artifacts:
        parent = artifact.path.parent
        while parent != artifact.storage_root and parent.is_relative_to(artifact.storage_root):
            try:
                parent.rmdir()
            except (FileNotFoundError, OSError):
                break
            parent = parent.parent
