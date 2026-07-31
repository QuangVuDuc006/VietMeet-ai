"""Prepare a failed meeting for one safe, manual processing retry."""

from __future__ import annotations

import math
import wave
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from vietmeet.api.core.config import Settings
from vietmeet.api.models import Meeting
from vietmeet.services.meeting_deletion import (
    InvalidMeetingArtifactPathError,
    validate_original_audio_key,
    validate_processed_audio_key,
    validate_storage_path,
)


class MeetingRetryError(Exception):
    """Base class for retry preflight and cleanup failures."""


class MeetingRetryStorageReferenceError(MeetingRetryError):
    """A stored path does not satisfy the local storage contract."""


class MeetingRetrySourceAudioUnavailableError(MeetingRetryError):
    """The original upload is missing or no longer usable."""


class MeetingRetryArtifactCleanupError(MeetingRetryError):
    """A derived processed artifact could not be removed."""


@dataclass(frozen=True, slots=True)
class MeetingRetryArtifacts:
    """Validated paths that may be removed before a retry is enqueued."""

    original_audio: Path
    processed_audio: tuple[Path, ...]
    clear_processed_reference: bool


def _is_reusable_processed_audio(path: Path, *, max_duration_seconds: float) -> bool:
    """Verify the canonical WAV properties required by the existing worker."""

    try:
        with path.open("rb") as audio_file, wave.open(audio_file, "rb") as reader:
            sample_rate = reader.getframerate()
            frame_count = reader.getnframes()
            duration_seconds = frame_count / sample_rate
            return (
                reader.getnchannels() == 1
                and reader.getsampwidth() == 2
                and sample_rate == 16_000
                and reader.getcomptype() == "NONE"
                and frame_count > 0
                and math.isfinite(duration_seconds)
                and duration_seconds <= max_duration_seconds
            )
    except (EOFError, OSError, ValueError, wave.Error, ZeroDivisionError):
        return False


def _protected_paths(
    db: Session,
    *,
    meeting_id: UUID,
    settings: Settings,
) -> set[Path]:
    """Return valid artifacts referenced by another meeting."""

    protected: set[Path] = set()
    rows = db.execute(
        select(Meeting.audio_path, Meeting.processed_audio_path).where(
            Meeting.id != meeting_id,
        )
    ).all()
    for audio_key, processed_key in rows:
        with suppress(InvalidMeetingArtifactPathError):
            protected.add(validate_storage_path(settings.upload_directory, audio_key))
        if processed_key is None:
            continue
        with suppress(InvalidMeetingArtifactPathError):
            protected.add(validate_storage_path(settings.processed_audio_directory, processed_key))
    return protected


def collect_meeting_retry_artifacts(
    db: Session,
    *,
    meeting: Meeting,
    settings: Settings,
) -> MeetingRetryArtifacts:
    """Validate the original audio and enumerate only derived retry artifacts."""

    try:
        original_key = validate_original_audio_key(meeting.audio_path)
        original_path = validate_storage_path(
            settings.upload_directory,
            original_key.as_posix(),
        )
    except InvalidMeetingArtifactPathError as exc:
        raise MeetingRetryStorageReferenceError from exc

    expected_processed_key = f"{meeting.id}.wav"
    if meeting.processed_audio_path is not None:
        try:
            validate_processed_audio_key(meeting.processed_audio_path, meeting.id)
        except InvalidMeetingArtifactPathError as exc:
            raise MeetingRetryStorageReferenceError from exc

    try:
        expected_processed_path = validate_storage_path(
            settings.processed_audio_directory,
            expected_processed_key,
        )
        temporary_processed_path = validate_storage_path(
            settings.processed_audio_directory,
            f"{meeting.id}.processing.wav",
        )
    except InvalidMeetingArtifactPathError as exc:
        raise MeetingRetryStorageReferenceError from exc

    protected = _protected_paths(
        db,
        meeting_id=meeting.id,
        settings=settings,
    )
    try:
        if not original_path.is_file() or original_path.stat().st_size <= 0:
            raise MeetingRetrySourceAudioUnavailableError
    except OSError as exc:
        raise MeetingRetrySourceAudioUnavailableError from exc

    keep_processed_audio = (
        meeting.processed_audio_path is not None
        and _is_reusable_processed_audio(
            expected_processed_path,
            max_duration_seconds=settings.max_audio_duration_seconds,
        )
    )
    processed_paths = [temporary_processed_path]
    if not keep_processed_audio:
        processed_paths.append(expected_processed_path)

    return MeetingRetryArtifacts(
        original_audio=original_path,
        processed_audio=tuple(
            dict.fromkeys(path for path in processed_paths if path not in protected)
        ),
        clear_processed_reference=not keep_processed_audio,
    )


def delete_retry_artifacts(artifacts: MeetingRetryArtifacts) -> None:
    """Remove derived processed files, treating missing files as already clean."""

    for path in artifacts.processed_audio:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise MeetingRetryArtifactCleanupError from exc
