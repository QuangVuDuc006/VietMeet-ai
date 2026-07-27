from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from vietmeet.api.core.database import get_db
from vietmeet.api.models import ProcessingJob, ProcessingJobStatus
from vietmeet.api.schemas.jobs import JobErrorResponse, JobStatusResponse

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobStatusResponse)
def get_processing_job(
    job_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    response: Response,
) -> JobStatusResponse | JSONResponse:
    response.headers["Cache-Control"] = "no-store"
    job = db.get(ProcessingJob, job_id)
    if job is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            headers={"Cache-Control": "no-store"},
            content={
                "error": {
                    "code": "job_not_found",
                    "message": "The processing job was not found.",
                }
            },
        )
    if job.status in {ProcessingJobStatus.PENDING, ProcessingJobStatus.RUNNING}:
        response.headers["Retry-After"] = "1"
    error = None
    if job.status is ProcessingJobStatus.FAILED:
        error = JobErrorResponse(
            code=job.error_code or "processing_failed",
            message=job.error_message or "Meeting processing failed.",
        )
    return JobStatusResponse(
        job_id=job.id,
        meeting_id=job.meeting_id,
        status=job.status.value,
        stage=job.stage,
        progress=job.progress,
        error=error,
    )
