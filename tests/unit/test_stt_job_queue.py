from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, sessionmaker

from vietmeet.api.models import Meeting, MeetingStatus, ProcessingJob, ProcessingJobStatus
from vietmeet.stt.job_queue import (
    claim_next_job,
    mark_abandoned_jobs_failed,
    pending_job_claim_statement,
    update_job_progress,
)


def session_factory(sqlite_engine: object) -> sessionmaker[Session]:
    return sessionmaker(  # type: ignore[call-overload]
        bind=sqlite_engine,
        class_=Session,
        expire_on_commit=False,
    )


def add_job(factory: sessionmaker[Session], *, status: ProcessingJobStatus) -> ProcessingJob:
    with factory() as db:
        meeting = Meeting(original_filename="meeting.wav", audio_path="meeting.wav")
        job = ProcessingJob(
            meeting=meeting,
            status=status,
            stage="queued" if status is ProcessingJobStatus.PENDING else "speech_to_text",
            progress=0 if status is ProcessingJobStatus.PENDING else 55,
        )
        db.add_all([meeting, job])
        db.commit()
        return job


def test_postgres_claim_uses_skip_locked_and_creation_order() -> None:
    compiled = str(
        pending_job_claim_statement().compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "FOR UPDATE SKIP LOCKED" in compiled
    assert "ORDER BY processing_jobs.created_at, processing_jobs.id" in compiled


def test_sequential_claims_are_distinct_and_pending_queue_is_exhausted(
    sqlite_engine: object,
) -> None:
    factory = session_factory(sqlite_engine)
    first = add_job(factory, status=ProcessingJobStatus.PENDING)
    second = add_job(factory, status=ProcessingJobStatus.PENDING)

    claimed_ids = [claim_next_job(factory), claim_next_job(factory), claim_next_job(factory)]

    # SQLite's CURRENT_TIMESTAMP has one-second resolution, so two committed test
    # rows can legitimately tie. Match the production query's stable UUID
    # tie-break instead of assuming insertion order for equal timestamps.
    expected_ids = [
        job.id for job in sorted((first, second), key=lambda job: (job.created_at, job.id.hex))
    ]
    assert claimed_ids == [*expected_ids, None]
    with factory() as db:
        claimed = [db.get(ProcessingJob, job_id) for job_id in claimed_ids[:2]]
        assert all(job is not None for job in claimed)
        assert all(job.status is ProcessingJobStatus.RUNNING for job in claimed if job)
        assert all(job.stage == "audio_preprocessing" for job in claimed if job)
        assert all(job.progress == 10 for job in claimed if job)
        assert all(job.meeting.status is MeetingStatus.PROCESSING for job in claimed if job)


def test_worker_startup_marks_abandoned_running_jobs_failed_without_resetting_progress(
    sqlite_engine: object,
) -> None:
    factory = session_factory(sqlite_engine)
    abandoned = add_job(factory, status=ProcessingJobStatus.RUNNING)
    pending = add_job(factory, status=ProcessingJobStatus.PENDING)

    changed = mark_abandoned_jobs_failed(factory)

    assert changed == 1
    with factory() as db:
        recovered = db.get(ProcessingJob, abandoned.id)
        untouched = db.get(ProcessingJob, pending.id)
        assert recovered is not None and untouched is not None
        assert recovered.status is ProcessingJobStatus.FAILED
        assert recovered.stage == "speech_to_text"
        assert recovered.progress == 55
        assert recovered.error_code == "worker_interrupted"
        assert recovered.error_message == "Processing was interrupted and was not retried."
        assert recovered.meeting.status is MeetingStatus.FAILED
        assert untouched.status is ProcessingJobStatus.PENDING


def test_progress_updates_are_monotonic_and_ignore_regressions(sqlite_engine: object) -> None:
    factory = session_factory(sqlite_engine)
    job = add_job(factory, status=ProcessingJobStatus.RUNNING)

    assert update_job_progress(factory, job.id, stage="speech_to_text", progress=70)
    assert not update_job_progress(factory, job.id, stage="speech_to_text", progress=60)

    with factory() as db:
        persisted = db.get(ProcessingJob, job.id)
        assert persisted is not None
        assert persisted.progress == 70
        assert persisted.stage == "speech_to_text"
