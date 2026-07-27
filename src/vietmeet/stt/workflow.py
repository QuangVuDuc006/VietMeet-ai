import time
from pathlib import Path, PurePosixPath
from uuid import UUID

from sqlalchemy.orm import Session

from vietmeet.api.core.config import Settings
from vietmeet.api.models import Meeting, ProcessingJob, ProcessingJobStatus
from vietmeet.audio.preprocessing import (
    AudioPreprocessor,
    PreprocessedAudio,
    SourceAudioMissingError,
)
from vietmeet.stt.job_queue import SessionFactory, update_job_progress
from vietmeet.stt.persistence import replace_transcript
from vietmeet.stt.whisper_service import (
    InvalidProcessedAudioPathError,
    SpeechToTextError,
    SpeechToTextService,
    TranscriptionTimeoutError,
)


class JobNoLongerRunningError(SpeechToTextError):
    category = "processing_state_changed"
    safe_message = "Meeting processing state changed."


def _require_progress_update(
    session_factory: SessionFactory,
    job_id: UUID,
    *,
    stage: str,
    progress: int,
) -> None:
    if not update_job_progress(
        session_factory,
        job_id,
        stage=stage,
        progress=progress,
    ):
        raise JobNoLongerRunningError


def _resolve_source_audio_path(storage_key: str, upload_directory: Path) -> Path:
    normalized = storage_key.replace("\\", "/")
    pure_key = PurePosixPath(normalized)
    if not normalized or pure_key.is_absolute() or ".." in pure_key.parts:
        raise SourceAudioMissingError
    try:
        root = upload_directory.expanduser().resolve()
        source = (root / Path(*pure_key.parts)).resolve()
        if not source.is_relative_to(root) or not source.is_file() or source.stat().st_size <= 0:
            raise SourceAudioMissingError
    except SourceAudioMissingError:
        raise
    except OSError as exc:
        raise SourceAudioMissingError from exc
    return source


def _load_claimed_job(
    db: Session,
    job_id: UUID,
) -> tuple[ProcessingJob, Meeting]:
    job = db.get(ProcessingJob, job_id)
    if job is None or job.status is not ProcessingJobStatus.RUNNING:
        raise InvalidProcessedAudioPathError
    return job, job.meeting


def _persist_preprocessed_metadata(
    session_factory: SessionFactory,
    job_id: UUID,
    processed: PreprocessedAudio,
    processed_root: Path,
) -> None:
    with session_factory() as db, db.begin():
        job, meeting = _load_claimed_job(db, job_id)
        metadata = processed.metadata
        meeting.processed_audio_path = processed.path.relative_to(processed_root).as_posix()
        meeting.duration_seconds = metadata.duration_seconds
        meeting.audio_sample_rate = metadata.sample_rate
        meeting.audio_channels = metadata.channels
        meeting.audio_codec = metadata.codec_name
        job.stage = "audio_preprocessed"
        job.progress = 25


def process_claimed_job(
    *,
    job_id: UUID,
    settings: Settings,
    session_factory: SessionFactory,
    preprocessor: AudioPreprocessor,
    speech_to_text: SpeechToTextService,
) -> int:
    """Synchronously preprocess, transcribe, and persist one already-claimed job."""

    with session_factory() as db:
        _, meeting = _load_claimed_job(db, job_id)
        source_path = _resolve_source_audio_path(meeting.audio_path, settings.upload_directory)
        meeting_id = meeting.id

    processed_root = settings.processed_audio_directory.expanduser().resolve()
    processed_path = processed_root / f"{meeting_id}.wav"
    processed = preprocessor.preprocess(source_path, processed_path)
    _persist_preprocessed_metadata(session_factory, job_id, processed, processed_root)
    _require_progress_update(
        session_factory,
        job_id,
        stage="speech_to_text",
        progress=30,
    )
    deadline = time.monotonic() + settings.whisper_timeout_seconds

    def on_progress(completed_chunks: int, total_chunks: int) -> None:
        if time.monotonic() > deadline:
            raise TranscriptionTimeoutError
        progress = 30 + ((60 * completed_chunks) // total_chunks)
        _require_progress_update(
            session_factory,
            job_id,
            stage="speech_to_text",
            progress=min(90, progress),
        )

    def on_merge_start() -> None:
        if time.monotonic() > deadline:
            raise TranscriptionTimeoutError
        _require_progress_update(
            session_factory,
            job_id,
            stage="transcript_merge",
            progress=92,
        )

    result = speech_to_text.transcribe(
        processed.path,
        processed.metadata.duration_seconds,
        on_progress=on_progress,
        on_merge_start=on_merge_start,
    )
    if time.monotonic() > deadline:
        raise TranscriptionTimeoutError
    _require_progress_update(
        session_factory,
        job_id,
        stage="transcript_persistence",
        progress=95,
    )
    with session_factory() as db:
        job, meeting = _load_claimed_job(db, job_id)
        return replace_transcript(
            db,
            meeting=meeting,
            job=job,
            result=result,
            model_size=speech_to_text.model_size,
        )
