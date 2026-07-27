from collections.abc import Callable
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from vietmeet.api.models import MeetingStatus, ProcessingJob, ProcessingJobStatus

SessionFactory = Callable[[], Session]


def pending_job_claim_statement() -> Select[tuple[ProcessingJob]]:
    """Return the PostgreSQL-safe FIFO claim query used by the single GPU worker."""

    return (
        select(ProcessingJob)
        .where(ProcessingJob.status == ProcessingJobStatus.PENDING)
        .order_by(ProcessingJob.created_at, ProcessingJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )


def claim_next_job(session_factory: SessionFactory) -> UUID | None:
    """Claim one pending job in a short transaction and return its stable identifier."""

    with session_factory() as db, db.begin():
        job = db.scalar(pending_job_claim_statement())
        if job is None:
            return None
        job.status = ProcessingJobStatus.RUNNING
        job.stage = "audio_preprocessing"
        job.progress = 10
        job.error_code = None
        job.error_message = None
        job.meeting.status = MeetingStatus.PROCESSING
        return job.id


def mark_abandoned_jobs_failed(session_factory: SessionFactory) -> int:
    """Fail jobs left running by a previous worker process; jobs are never retried."""

    with session_factory() as db, db.begin():
        jobs = db.scalars(
            select(ProcessingJob)
            .where(ProcessingJob.status == ProcessingJobStatus.RUNNING)
            .with_for_update()
        ).all()
        for job in jobs:
            job.status = ProcessingJobStatus.FAILED
            job.error_code = "worker_interrupted"
            job.error_message = "Processing was interrupted and was not retried."
            job.meeting.status = MeetingStatus.FAILED
        return len(jobs)


def update_job_progress(
    session_factory: SessionFactory,
    job_id: UUID,
    *,
    stage: str,
    progress: int,
) -> bool:
    """Persist a truthful monotonic progress point for a currently running job."""

    with session_factory() as db, db.begin():
        job = db.get(ProcessingJob, job_id)
        if job is None or job.status is not ProcessingJobStatus.RUNNING or progress < job.progress:
            return False
        job.stage = stage
        job.progress = progress
        job.error_code = None
        job.error_message = None
        return True


def mark_job_failed(
    session_factory: SessionFactory,
    job_id: UUID,
    *,
    error_code: str,
    error_message: str,
) -> None:
    """Fail a claimed job while preserving its last committed truthful stage and progress."""

    with session_factory() as db, db.begin():
        job = db.get(ProcessingJob, job_id)
        if job is None or job.status is not ProcessingJobStatus.RUNNING:
            return
        job.status = ProcessingJobStatus.FAILED
        job.error_code = error_code
        job.error_message = error_message
        job.meeting.status = MeetingStatus.FAILED
