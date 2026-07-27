from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from vietmeet.api.models import Meeting, ProcessingJob, ProcessingJobStatus
from vietmeet.stt.worker import SpeechToTextWorker, WorkerAlreadyRunningError

from .test_stt_worker import FakePreprocessor, FakeSpeechToText, settings


class ScalarResult:
    def __init__(self, value: bool) -> None:
        self.value = value

    def scalar_one(self) -> bool:
        return self.value


class FakeConnection:
    def __init__(self, acquired: bool) -> None:
        self.acquired = acquired
        self.calls: list[tuple[str, dict[str, object] | None]] = []
        self.closed = False
        self.commit_count = 0

    def execute(
        self,
        statement: object,
        parameters: dict[str, object] | None = None,
    ) -> ScalarResult:
        sql = str(statement)
        self.calls.append((sql, parameters))
        return ScalarResult(self.acquired if "pg_try_advisory_lock" in sql else True)

    def close(self) -> None:
        self.closed = True

    def commit(self) -> None:
        self.commit_count += 1


class FakeDialect:
    name = "postgresql"


class FakeEngine:
    dialect = FakeDialect()

    def __init__(self, acquired: bool) -> None:
        self.connection = FakeConnection(acquired)

    def connect(self) -> FakeConnection:
        return self.connection


def make_factory(sqlite_engine: object) -> sessionmaker[Session]:
    return sessionmaker(  # type: ignore[call-overload]
        bind=sqlite_engine,
        class_=Session,
        expire_on_commit=False,
    )


def test_second_worker_fails_before_abandoned_job_recovery(
    sqlite_engine: object,
    tmp_path: Any,
) -> None:
    factory = make_factory(sqlite_engine)
    with factory() as db:
        meeting = Meeting(original_filename="meeting.wav", audio_path="meeting.wav")
        job = ProcessingJob(
            meeting=meeting,
            status=ProcessingJobStatus.RUNNING,
            stage="speech_to_text",
            progress=70,
        )
        db.add_all([meeting, job])
        db.commit()
        job_id = job.id
    lock_engine = FakeEngine(acquired=False)
    worker = SpeechToTextWorker(
        settings=settings(tmp_path),
        session_factory=factory,
        preprocessor=FakePreprocessor(),
        speech_to_text=FakeSpeechToText(),
        lock_engine=lock_engine,
    )

    with pytest.raises(WorkerAlreadyRunningError):
        worker.startup()

    with factory() as db:
        persisted = db.get(ProcessingJob, job_id)
        assert persisted is not None
        assert persisted.status is ProcessingJobStatus.RUNNING
        assert persisted.stage == "speech_to_text"
        assert persisted.progress == 70
    assert lock_engine.connection.closed
    assert "pg_try_advisory_lock" in lock_engine.connection.calls[0][0]


def test_run_forever_holds_and_releases_lifetime_advisory_lock(
    sqlite_engine: object,
    tmp_path: Any,
) -> None:
    lock_engine = FakeEngine(acquired=True)
    worker = SpeechToTextWorker(
        settings=settings(tmp_path),
        session_factory=make_factory(sqlite_engine),
        preprocessor=FakePreprocessor(),
        speech_to_text=FakeSpeechToText(),
        lock_engine=lock_engine,
    )

    worker.run_forever(should_stop=lambda: True)

    assert [sql for sql, _ in lock_engine.connection.calls] == [
        "SELECT pg_try_advisory_lock(:lock_key)",
        "SELECT pg_advisory_unlock(:lock_key)",
    ]
    assert all(
        parameters == {"lock_key": 0x564945544D454554}
        for _, parameters in lock_engine.connection.calls
    )
    assert lock_engine.connection.commit_count == 2
    assert lock_engine.connection.closed
