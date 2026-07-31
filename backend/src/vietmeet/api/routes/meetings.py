import logging
import os
import stat
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, aliased

from vietmeet.api.core.audio_streaming import (
    ByteRange,
    InvalidRangeError,
    StoredAudioFile,
    iter_audio_bytes,
    parse_range_header,
    resolve_stored_audio,
)
from vietmeet.api.core.config import Settings, get_settings
from vietmeet.api.core.database import get_db
from vietmeet.api.core.errors import APIError
from vietmeet.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
    TranscriptSegment,
)
from vietmeet.api.models.common import utc_now
from vietmeet.api.schemas.meetings import (
    MeetingArchiveResponse,
    MeetingListItemResponse,
    MeetingTranscriptResponse,
    MeetingUploadResponse,
    TranscriptSegmentResponse,
    TranscriptSegmentUpdateRequest,
)
from vietmeet.audio.upload import store_validated_audio
from vietmeet.services.meeting_deletion import (
    InvalidMeetingArtifactPathError,
    MeetingArtifactDeletionError,
    cleanup_empty_artifact_directories,
    collect_meeting_artifacts,
    delete_meeting_artifacts,
)
from vietmeet.services.meeting_retry import (
    MeetingRetryArtifactCleanupError,
    MeetingRetrySourceAudioUnavailableError,
    MeetingRetryStorageReferenceError,
    collect_meeting_retry_artifacts,
    delete_retry_artifacts,
)
from vietmeet.services.transcript_export import (
    SUPPORTED_EXPORT_FORMATS,
    TranscriptExportValidationError,
    build_transcript_export,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/meetings", tags=["meetings"])

_ORIGINAL_AUDIO_MEDIA_TYPES = {
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
}
_PROCESSED_AUDIO_MEDIA_TYPES = {".wav": "audio/wav"}
_MAX_TRANSCRIPT_SEGMENT_TEXT_LENGTH = 10_000


def _audio_response_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }


def _transcript_segment_response(
    segment: TranscriptSegment,
) -> TranscriptSegmentResponse:
    return TranscriptSegmentResponse(
        id=segment.id,
        sequence_number=segment.sequence_number,
        start_time=segment.start_time,
        end_time=segment.end_time,
        text=segment.text,
        original_text=segment.original_text,
        is_edited=segment.is_edited,
        updated_at=segment.updated_at,
    )


def _select_meeting_audio(meeting: Meeting, settings: Settings) -> StoredAudioFile | None:
    candidates = (
        (
            meeting.processed_audio_path,
            settings.processed_audio_directory,
            _PROCESSED_AUDIO_MEDIA_TYPES,
        ),
        (meeting.audio_path, settings.upload_directory, _ORIGINAL_AUDIO_MEDIA_TYPES),
    )
    for storage_key, storage_root, media_types in candidates:
        resolved = resolve_stored_audio(
            storage_key,
            storage_root=storage_root,
            media_types=media_types,
        )
        if resolved is not None:
            return resolved
    return None


@router.get("", response_model=list[MeetingListItemResponse])
def list_meetings(
    db: Annotated[Session, Depends(get_db)],
    response: Response,
    include_archived: Annotated[bool, Query()] = False,
) -> list[MeetingListItemResponse]:
    """Return dashboard summaries using each meeting's latest processing job."""

    latest_job = aliased(ProcessingJob)
    latest_job_id = (
        select(ProcessingJob.id)
        .where(ProcessingJob.meeting_id == Meeting.id)
        .order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
        .limit(1)
        .correlate(Meeting)
        .scalar_subquery()
    )
    segment_counts = (
        select(
            TranscriptSegment.meeting_id.label("meeting_id"),
            func.count(TranscriptSegment.id).label("segment_count"),
        )
        .group_by(TranscriptSegment.meeting_id)
        .subquery()
    )
    statement = (
        select(
            Meeting,
            latest_job,
            func.coalesce(segment_counts.c.segment_count, 0),
        )
        .select_from(Meeting)
        .outerjoin(latest_job, latest_job.id == latest_job_id)
        .outerjoin(segment_counts, segment_counts.c.meeting_id == Meeting.id)
        .order_by(Meeting.created_at.desc(), Meeting.id.desc())
    )
    if not include_archived:
        statement = statement.where(Meeting.archived_at.is_(None))
    rows = db.execute(statement).all()

    response.headers["Cache-Control"] = "no-store"
    summaries = []
    for meeting, job, segment_count in rows:
        failed_job = job is not None and job.status is ProcessingJobStatus.FAILED
        summaries.append(
            MeetingListItemResponse(
                id=meeting.id,
                title=meeting.title,
                original_filename=meeting.original_filename,
                duration_seconds=meeting.duration_seconds,
                status=meeting.status.value,
                current_stage=job.stage if job is not None else None,
                progress=job.progress if job is not None else None,
                error_code=(job.error_code or "processing_failed" if failed_job else None),
                error_message=(
                    job.error_message or "Meeting processing failed." if failed_job else None
                ),
                segment_count=segment_count,
                created_at=meeting.created_at,
                updated_at=meeting.updated_at,
                completed_at=meeting.transcription_completed_at,
                processing_duration_seconds=None,
                archived_at=meeting.archived_at,
            )
        )
    return summaries


def _meeting_for_archive_change(db: Session, meeting_id: UUID) -> Meeting:
    meeting = db.scalar(select(Meeting).where(Meeting.id == meeting_id).with_for_update())
    if meeting is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_not_found",
            "The meeting was not found.",
        )
    return meeting


@router.post("/{meeting_id}/archive", response_model=MeetingArchiveResponse)
def archive_meeting(
    meeting_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> MeetingArchiveResponse:
    """Hide a terminal meeting from the active workspace without deleting data."""

    meeting = _meeting_for_archive_change(db, meeting_id)
    if meeting.status in {MeetingStatus.PENDING, MeetingStatus.PROCESSING}:
        db.rollback()
        raise APIError(
            status.HTTP_409_CONFLICT,
            "meeting_archive_in_progress",
            "A meeting cannot be archived while it is pending or processing.",
        )
    if meeting.archived_at is None:
        meeting.archived_at = utc_now()
        db.commit()
    return MeetingArchiveResponse(meeting_id=meeting.id, archived_at=meeting.archived_at)


@router.post("/{meeting_id}/restore", response_model=MeetingArchiveResponse)
def restore_meeting(
    meeting_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> MeetingArchiveResponse:
    """Return an archived meeting to the active workspace."""

    meeting = _meeting_for_archive_change(db, meeting_id)
    if meeting.archived_at is not None:
        meeting.archived_at = None
        db.commit()
    return MeetingArchiveResponse(meeting_id=meeting.id, archived_at=None)


@router.post("", response_model=MeetingUploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_meeting(
    file: Annotated[UploadFile, File(description="WAV, MP3, or M4A audio")],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
    title: Annotated[str | None, Form(max_length=255)] = None,
) -> MeetingUploadResponse:
    """Store a validated upload and enqueue processing without running FFmpeg or STT."""

    try:
        stored_audio = await store_validated_audio(
            file=file,
            upload_directory=settings.upload_directory,
            max_bytes=settings.max_upload_size_bytes,
            ffprobe_binary=settings.ffprobe_binary,
        )
    finally:
        await file.close()

    meeting = Meeting(
        title=title,
        original_filename=stored_audio.original_filename,
        audio_path=stored_audio.relative_path,
        duration_seconds=stored_audio.duration_seconds,
        language="vi",
        status=MeetingStatus.PENDING,
    )
    job = ProcessingJob(
        meeting=meeting,
        status=ProcessingJobStatus.PENDING,
        stage="queued",
        progress=0,
    )
    try:
        db.add_all([meeting, job])
        db.commit()
    except Exception as exc:
        db.rollback()
        stored_audio.absolute_path.unlink(missing_ok=True)
        logger.exception("Failed to create database records for an uploaded meeting")
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_creation_failed",
            "The meeting could not be created.",
        ) from exc

    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    response.headers["Cache-Control"] = "no-store"
    return MeetingUploadResponse(
        meeting_id=meeting.id,
        job_id=job.id,
        status="pending",
        stage="queued",
        progress=0,
    )


@router.delete("/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_meeting(
    meeting_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Delete a terminal meeting only after its local artifacts are safely removed."""

    meeting = db.scalar(select(Meeting).where(Meeting.id == meeting_id).with_for_update())
    if meeting is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_not_found",
            "The meeting was not found.",
        )

    if meeting.status in {MeetingStatus.PENDING, MeetingStatus.PROCESSING}:
        db.rollback()
        raise APIError(
            status.HTTP_409_CONFLICT,
            "meeting_deletion_in_progress",
            "A meeting cannot be deleted while it is pending or processing.",
        )

    active_job = db.scalar(
        select(ProcessingJob).where(
            ProcessingJob.meeting_id == meeting.id,
            ProcessingJob.status.in_((ProcessingJobStatus.PENDING, ProcessingJobStatus.RUNNING)),
        )
    )
    if active_job is not None:
        db.rollback()
        raise APIError(
            status.HTTP_409_CONFLICT,
            "meeting_deletion_in_progress",
            "A meeting cannot be deleted while it is pending or processing.",
        )

    try:
        artifacts = collect_meeting_artifacts(
            db,
            meeting=meeting,
            settings=settings,
        )
    except InvalidMeetingArtifactPathError:
        db.rollback()
        logger.warning(
            "Meeting deletion rejected an invalid storage reference meeting_id=%s",
            meeting_id,
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_storage_reference_invalid",
            "The meeting contains an invalid storage reference and was not deleted.",
        ) from None

    try:
        delete_meeting_artifacts(artifacts)
    except MeetingArtifactDeletionError:
        db.rollback()
        logger.warning(
            "Meeting artifact cleanup failed meeting_id=%s artifact_count=%s",
            meeting_id,
            len(artifacts),
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_storage_cleanup_failed",
            "The meeting files could not be removed. The meeting was not deleted.",
        ) from None
    except InvalidMeetingArtifactPathError:
        db.rollback()
        logger.warning(
            "Meeting artifact changed during deletion preflight meeting_id=%s",
            meeting_id,
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_storage_reference_invalid",
            "The meeting contains an invalid storage reference and was not deleted.",
        ) from None

    try:
        db.delete(meeting)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Meeting database deletion failed meeting_id=%s", meeting_id)
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_deletion_failed",
            "The meeting could not be deleted.",
        ) from exc

    cleanup_empty_artifact_directories(artifacts)
    return Response(
        status_code=status.HTTP_204_NO_CONTENT,
        headers={"Cache-Control": "no-store"},
    )


@router.post(
    "/{meeting_id}/retry",
    response_model=MeetingUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_meeting(
    meeting_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
) -> MeetingUploadResponse:
    """Queue a fresh processing job for one failed meeting."""

    meeting = db.scalar(select(Meeting).where(Meeting.id == meeting_id).with_for_update())
    if meeting is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_not_found",
            "The meeting was not found.",
        )

    active_job = db.scalar(
        select(ProcessingJob).where(
            ProcessingJob.meeting_id == meeting.id,
            ProcessingJob.status.in_((ProcessingJobStatus.PENDING, ProcessingJobStatus.RUNNING)),
        )
    )
    if active_job is not None:
        db.rollback()
        raise APIError(
            status.HTTP_409_CONFLICT,
            "meeting_retry_in_progress",
            "The meeting already has an active processing job.",
        )

    if meeting.status is not MeetingStatus.FAILED:
        db.rollback()
        raise APIError(
            status.HTTP_409_CONFLICT,
            "meeting_retry_not_allowed",
            "Only a failed meeting can be retried.",
        )

    edited_segment_id = db.scalar(
        select(TranscriptSegment.id)
        .where(
            TranscriptSegment.meeting_id == meeting.id,
            TranscriptSegment.is_edited.is_(True),
        )
        .limit(1)
    )
    if edited_segment_id is not None:
        db.rollback()
        raise APIError(
            status.HTTP_409_CONFLICT,
            "meeting_retry_edited_transcript",
            "The failed meeting contains edited transcript data and was not retried.",
        )

    try:
        artifacts = collect_meeting_retry_artifacts(
            db,
            meeting=meeting,
            settings=settings,
        )
    except MeetingRetrySourceAudioUnavailableError:
        db.rollback()
        raise APIError(
            status.HTTP_409_CONFLICT,
            "meeting_original_audio_unavailable",
            "The original meeting audio is unavailable and cannot be retried.",
        ) from None
    except MeetingRetryStorageReferenceError:
        db.rollback()
        logger.warning(
            "Meeting retry rejected an invalid storage reference meeting_id=%s",
            meeting_id,
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_storage_reference_invalid",
            "The meeting contains an invalid storage reference and was not retried.",
        ) from None

    try:
        delete_retry_artifacts(artifacts)
    except MeetingRetryArtifactCleanupError:
        db.rollback()
        logger.warning(
            "Meeting retry artifact cleanup failed meeting_id=%s artifact_count=%s",
            meeting_id,
            len(artifacts.processed_audio),
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_retry_cleanup_failed",
            "The meeting files could not be prepared for another processing attempt.",
        ) from None

    retry_job = ProcessingJob(
        meeting_id=meeting.id,
        status=ProcessingJobStatus.PENDING,
        stage="queued",
        progress=0,
        error_code=None,
        error_message=None,
    )
    try:
        db.execute(delete(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting.id))
        meeting.status = MeetingStatus.PENDING
        if artifacts.clear_processed_reference:
            meeting.processed_audio_path = None
            meeting.audio_sample_rate = None
            meeting.audio_channels = None
            meeting.audio_codec = None
        meeting.language_probability = None
        meeting.transcription_model = None
        meeting.transcription_completed_at = None
        db.add(retry_job)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Meeting retry enqueue failed meeting_id=%s", meeting_id)
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_retry_failed",
            "The meeting could not be queued for another processing attempt.",
        ) from exc

    response.headers["Location"] = f"/api/v1/jobs/{retry_job.id}"
    response.headers["Cache-Control"] = "no-store"
    return MeetingUploadResponse(
        meeting_id=meeting.id,
        job_id=retry_job.id,
        status="pending",
        stage="queued",
        progress=0,
    )


@router.get("/{meeting_id}/audio")
def get_meeting_audio(
    meeting_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_not_found",
            "The meeting was not found.",
            headers=_audio_response_headers(),
        )

    selected_audio = _select_meeting_audio(meeting, settings)
    if selected_audio is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_audio_not_found",
            "The meeting audio was not found.",
            headers=_audio_response_headers(),
        )

    try:
        file_handle = selected_audio.path.open("rb")
        file_stat = os.fstat(file_handle.fileno())
        if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_size <= 0:
            file_handle.close()
            raise OSError
    except OSError:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_audio_not_found",
            "The meeting audio was not found.",
            headers=_audio_response_headers(),
        ) from None

    file_size = file_stat.st_size
    try:
        requested_range = parse_range_header(
            request.headers.get("range"),
            file_size=file_size,
        )
    except InvalidRangeError:
        file_handle.close()
        raise APIError(
            status.HTTP_416_RANGE_NOT_SATISFIABLE,
            "invalid_audio_range",
            "The requested audio range cannot be satisfied.",
            headers={
                **_audio_response_headers(),
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes */{file_size}",
            },
        ) from None

    byte_range = requested_range or ByteRange(start=0, end=file_size - 1)
    response_headers = {
        **_audio_response_headers(),
        "Accept-Ranges": "bytes",
        "Content-Length": str(byte_range.length),
    }
    response_status = status.HTTP_200_OK
    if requested_range is not None:
        response_status = status.HTTP_206_PARTIAL_CONTENT
        response_headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{file_size}"

    try:
        return StreamingResponse(
            iter_audio_bytes(file_handle, byte_range=byte_range),
            status_code=response_status,
            media_type=selected_audio.media_type,
            headers=response_headers,
        )
    except Exception:
        file_handle.close()
        raise


@router.get("/{meeting_id}/transcript", response_model=MeetingTranscriptResponse)
def get_meeting_transcript(
    meeting_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> MeetingTranscriptResponse:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_not_found",
            "The meeting was not found.",
        )
    if meeting.status is MeetingStatus.FAILED:
        raise APIError(
            status.HTTP_409_CONFLICT,
            "transcript_unavailable",
            "The transcript is unavailable because processing failed.",
        )
    if (
        meeting.status is not MeetingStatus.COMPLETED
        or meeting.transcription_completed_at is None
        or not meeting.transcription_model
    ):
        raise APIError(
            status.HTTP_409_CONFLICT,
            "transcript_not_ready",
            "The transcript is not ready.",
        )

    segments = db.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.meeting_id == meeting.id)
        .order_by(TranscriptSegment.sequence_number)
    ).all()
    if not segments:
        terminal_job = db.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.meeting_id == meeting.id)
            .order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
            .limit(1)
        )
        if (
            terminal_job is None
            or terminal_job.status is not ProcessingJobStatus.COMPLETED
            or terminal_job.stage != "no_speech"
        ):
            raise APIError(
                status.HTTP_409_CONFLICT,
                "transcript_not_ready",
                "The transcript is not ready.",
            )

    return MeetingTranscriptResponse(
        meeting_id=meeting.id,
        language=meeting.language,
        model=meeting.transcription_model,
        segments=[_transcript_segment_response(segment) for segment in segments],
    )


@router.get("/{meeting_id}/exports/{format}")
def export_meeting_transcript(
    meeting_id: UUID,
    format: str,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Generate a one-off transcript download from the current database text."""

    if format not in SUPPORTED_EXPORT_FORMATS:
        raise APIError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "transcript_export_format_not_supported",
            "The requested transcript export format is not supported.",
        )

    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_not_found",
            "The meeting was not found.",
        )
    if meeting.status is not MeetingStatus.COMPLETED:
        raise APIError(
            status.HTTP_409_CONFLICT,
            "transcript_export_not_ready",
            "Only a completed meeting transcript can be exported.",
        )

    segments = db.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.meeting_id == meeting.id)
        .order_by(
            TranscriptSegment.sequence_number,
            TranscriptSegment.start_time,
            TranscriptSegment.id,
        )
    ).all()
    if not segments:
        raise APIError(
            status.HTTP_409_CONFLICT,
            "transcript_export_empty",
            "The meeting does not contain any transcript segments to export.",
        )

    try:
        export = build_transcript_export(meeting, segments, format)  # type: ignore[arg-type]
    except TranscriptExportValidationError:
        logger.warning(
            "Transcript export rejected invalid stored timestamps meeting_id=%s format=%s",
            meeting_id,
            format,
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "transcript_export_invalid_data",
            "The transcript contains invalid timestamps and could not be exported.",
        ) from None
    except Exception as exc:
        logger.exception(
            "Transcript export failed meeting_id=%s format=%s",
            meeting_id,
            format,
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "transcript_export_failed",
            "The transcript export could not be generated.",
        ) from exc

    return Response(
        content=export.content,
        media_type=export.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{export.filename}"',
            "Content-Length": str(len(export.content)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch(
    "/{meeting_id}/transcript/segments/{segment_id}",
    response_model=TranscriptSegmentResponse,
)
def update_transcript_segment(
    meeting_id: UUID,
    segment_id: UUID,
    payload: TranscriptSegmentUpdateRequest,
    db: Annotated[Session, Depends(get_db)],
    response: Response,
) -> TranscriptSegmentResponse:
    """Update one completed meeting transcript segment without changing its evidence."""

    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_not_found",
            "The meeting was not found.",
        )
    if meeting.status is not MeetingStatus.COMPLETED:
        raise APIError(
            status.HTTP_409_CONFLICT,
            "transcript_not_editable",
            "Only a completed meeting transcript can be edited.",
        )

    segment = db.scalar(
        select(TranscriptSegment).where(
            TranscriptSegment.id == segment_id,
            TranscriptSegment.meeting_id == meeting.id,
        )
    )
    if segment is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "transcript_segment_not_found",
            "The transcript segment was not found in this meeting.",
        )

    normalized_text = payload.text.strip()
    if not normalized_text:
        raise APIError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "transcript_text_empty",
            "Transcript segment text cannot be empty.",
        )
    if len(normalized_text) > _MAX_TRANSCRIPT_SEGMENT_TEXT_LENGTH:
        raise APIError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "transcript_text_too_long",
            "Transcript segment text cannot exceed 10000 characters.",
        )

    try:
        segment.text = normalized_text
        segment.is_edited = normalized_text != segment.original_text
        segment.updated_at = utc_now()
        db.commit()
        db.refresh(segment)
    except Exception as exc:
        db.rollback()
        logger.exception(
            "Transcript segment update failed meeting_id=%s segment_id=%s",
            meeting_id,
            segment_id,
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "transcript_segment_update_failed",
            "The transcript segment could not be updated.",
        ) from exc

    response.headers["Cache-Control"] = "no-store"
    return _transcript_segment_response(segment)
