import wave
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from vietmeet.api.core.config import Settings
from vietmeet.api.models import Meeting, MeetingStatus, ProcessingJob, ProcessingJobStatus
from vietmeet.audio.preprocessing import (
    AudioMetadata,
    AudioPreprocessingError,
    PreprocessedAudio,
)
from vietmeet.stt.whisper_service import (
    InvalidTranscriptionResultError,
    TranscriptionInferenceError,
    TranscriptionOutcome,
    TranscriptionResult,
    TranscriptSegmentResult,
)
from vietmeet.stt.worker import SpeechToTextWorker


class FakePreprocessor:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[Path, Path]] = []

    def preprocess(self, source: Path, destination: Path) -> PreprocessedAudio:
        self.calls.append((source, destination))
        if self.fail:
            raise AudioPreprocessingError
        destination.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(destination), "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(16_000)
            writer.writeframes(b"\x00\x00" * 16_000)
        return PreprocessedAudio(
            destination,
            AudioMetadata(1.0, 16_000, 1, "pcm_s16le", "wav", 256_000),
        )


class FakeSpeechToText:
    model_size = "small"
    runtime = None

    def __init__(
        self,
        *,
        outcome: TranscriptionOutcome = TranscriptionOutcome.TRANSCRIBED,
        observe_progress: Callable[[], None] | None = None,
        failure: str | None = None,
    ) -> None:
        self.outcome = outcome
        self.observe_progress = observe_progress
        self.failure = failure
        self.calls: list[Path] = []
        self.completed_chunks: list[int] = []

    def transcribe(
        self,
        audio_path: Path,
        duration_seconds: float,
        *,
        on_progress: Callable[[int, int], None] | None = None,
        on_merge_start: Callable[[], None] | None = None,
    ) -> TranscriptionResult:
        self.calls.append(audio_path)
        assert on_progress is not None
        for completed in (1, 2, 3):
            self.completed_chunks.append(completed)
            on_progress(completed, 3)
            if self.observe_progress is not None:
                self.observe_progress()
            if self.failure == "model":
                raise TranscriptionInferenceError
        assert on_merge_start is not None
        on_merge_start()
        if self.observe_progress is not None:
            self.observe_progress()
        if self.failure == "merge":
            raise InvalidTranscriptionResultError("chunk_merge_ambiguous_overlap")
        segments = (
            []
            if self.outcome is TranscriptionOutcome.NO_SPEECH
            else [TranscriptSegmentResult(0, 0.0, duration_seconds, "Xin chao")]
        )
        return TranscriptionResult(
            language="vi",
            language_probability=0.9,
            duration_seconds=duration_seconds,
            segments=segments,
            inference_seconds=0.1,
            outcome=self.outcome,
        )


def make_factory(sqlite_engine: object) -> sessionmaker[Session]:
    return sessionmaker(  # type: ignore[call-overload]
        bind=sqlite_engine,
        class_=Session,
        expire_on_commit=False,
    )


def enqueue(factory: sessionmaker[Session], upload_root: Path) -> tuple[Meeting, ProcessingJob]:
    upload_root.mkdir(parents=True, exist_ok=True)
    source = upload_root / "source.wav"
    source.write_bytes(b"source audio")
    with factory() as db:
        meeting = Meeting(original_filename="source.wav", audio_path="source.wav")
        job = ProcessingJob(meeting=meeting, stage="queued", progress=0)
        db.add_all([meeting, job])
        db.commit()
        return meeting, job


def settings(tmp_path: Path) -> Settings:
    return Settings(
        UPLOAD_DIRECTORY=tmp_path / "uploads",
        PROCESSED_AUDIO_DIR=tmp_path / "processed",
        WHISPER_TIMEOUT_SECONDS=60,
    )


def test_worker_success_uses_truthful_monotonic_progress_and_completes(
    sqlite_engine: object,
    tmp_path: Path,
) -> None:
    factory = make_factory(sqlite_engine)
    configured = settings(tmp_path)
    meeting, job = enqueue(factory, configured.upload_directory)
    observed: list[tuple[str, int]] = []

    def observe() -> None:
        with factory() as db:
            current = db.get(ProcessingJob, job.id)
            assert current is not None
            observed.append((current.stage, current.progress))

    stt = FakeSpeechToText(observe_progress=observe)
    worker = SpeechToTextWorker(
        settings=configured,
        session_factory=factory,
        preprocessor=FakePreprocessor(),
        speech_to_text=stt,
    )

    assert worker.run_once()

    assert observed == [
        ("speech_to_text", 50),
        ("speech_to_text", 70),
        ("speech_to_text", 90),
        ("transcript_merge", 92),
    ]
    with factory() as db:
        persisted_job = db.get(ProcessingJob, job.id)
        persisted_meeting = db.get(Meeting, meeting.id)
        assert persisted_job is not None and persisted_meeting is not None
        assert persisted_job.status is ProcessingJobStatus.COMPLETED
        assert persisted_job.stage == "transcript_completed"
        assert persisted_job.progress == 100
        assert persisted_job.error_code is None
        assert persisted_meeting.status is MeetingStatus.COMPLETED
        assert persisted_meeting.transcription_completed_at is not None


def test_worker_no_speech_is_success_with_empty_transcript(
    sqlite_engine: object,
    tmp_path: Path,
) -> None:
    factory = make_factory(sqlite_engine)
    configured = settings(tmp_path)
    meeting, job = enqueue(factory, configured.upload_directory)
    worker = SpeechToTextWorker(
        settings=configured,
        session_factory=factory,
        preprocessor=FakePreprocessor(),
        speech_to_text=FakeSpeechToText(outcome=TranscriptionOutcome.NO_SPEECH),
    )

    assert worker.run_once()

    with factory() as db:
        persisted_job = db.get(ProcessingJob, job.id)
        persisted_meeting = db.get(Meeting, meeting.id)
        assert persisted_job is not None and persisted_meeting is not None
        assert persisted_job.status is ProcessingJobStatus.COMPLETED
        assert persisted_job.stage == "no_speech"
        assert persisted_job.progress == 100
        assert persisted_meeting.status is MeetingStatus.COMPLETED


def test_worker_failure_keeps_last_truthful_stage_progress_and_safe_error(
    sqlite_engine: object,
    tmp_path: Path,
) -> None:
    factory = make_factory(sqlite_engine)
    configured = settings(tmp_path)
    meeting, job = enqueue(factory, configured.upload_directory)
    worker = SpeechToTextWorker(
        settings=configured,
        session_factory=factory,
        preprocessor=FakePreprocessor(fail=True),
        speech_to_text=FakeSpeechToText(),
    )

    assert worker.run_once()

    with factory() as db:
        persisted_job = db.get(ProcessingJob, job.id)
        persisted_meeting = db.get(Meeting, meeting.id)
        assert persisted_job is not None and persisted_meeting is not None
        assert persisted_job.status is ProcessingJobStatus.FAILED
        assert persisted_job.stage == "audio_preprocessing"
        assert persisted_job.progress == 10
        assert persisted_job.error_code == "audio_preprocessing_error"
        assert persisted_job.error_message == "Audio preprocessing failed."
        assert persisted_meeting.status is MeetingStatus.FAILED


@pytest.mark.parametrize(
    ("failure", "expected_stage", "expected_progress", "expected_code"),
    [
        ("model", "speech_to_text", 50, "transcription_inference_failed"),
        ("merge", "transcript_merge", 92, "invalid_transcription_result"),
    ],
)
def test_worker_failure_preserves_model_or_merge_stage(
    sqlite_engine: object,
    tmp_path: Path,
    failure: str,
    expected_stage: str,
    expected_progress: int,
    expected_code: str,
) -> None:
    factory = make_factory(sqlite_engine)
    configured = settings(tmp_path)
    _, job = enqueue(factory, configured.upload_directory)
    worker = SpeechToTextWorker(
        settings=configured,
        session_factory=factory,
        preprocessor=FakePreprocessor(),
        speech_to_text=FakeSpeechToText(failure=failure),
    )

    assert worker.run_once()

    with factory() as db:
        persisted = db.get(ProcessingJob, job.id)
        assert persisted is not None
        assert persisted.status is ProcessingJobStatus.FAILED
        assert persisted.stage == expected_stage
        assert persisted.progress == expected_progress
        assert persisted.error_code == expected_code


def test_worker_startup_recovers_abandoned_jobs(sqlite_engine: object, tmp_path: Path) -> None:
    factory = make_factory(sqlite_engine)
    configured = settings(tmp_path)
    meeting, job = enqueue(factory, configured.upload_directory)
    with factory() as db:
        persisted = db.get(ProcessingJob, job.id)
        assert persisted is not None
        persisted.status = ProcessingJobStatus.RUNNING
        persisted.stage = "speech_to_text"
        persisted.progress = 70
        db.commit()
    worker = SpeechToTextWorker(
        settings=configured,
        session_factory=factory,
        preprocessor=FakePreprocessor(),
        speech_to_text=FakeSpeechToText(),
    )

    assert worker.startup() == 1

    with factory() as db:
        persisted = db.get(ProcessingJob, job.id)
        assert persisted is not None
        assert persisted.status is ProcessingJobStatus.FAILED
        assert persisted.stage == "speech_to_text"
        assert persisted.progress == 70


def test_worker_has_no_job_is_idle(sqlite_engine: object, tmp_path: Path) -> None:
    worker = SpeechToTextWorker(
        settings=settings(tmp_path),
        session_factory=make_factory(sqlite_engine),
        preprocessor=FakePreprocessor(),
        speech_to_text=FakeSpeechToText(),
    )

    assert not worker.run_once()


def test_stt_deadline_starts_after_preprocessing(
    sqlite_engine: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = make_factory(sqlite_engine)
    configured = settings(tmp_path)
    _, job = enqueue(factory, configured.upload_directory)
    clock = [0.0]

    class SlowPreprocessor(FakePreprocessor):
        def preprocess(self, source: Path, destination: Path) -> PreprocessedAudio:
            processed = super().preprocess(source, destination)
            clock[0] = configured.whisper_timeout_seconds + 1.0
            return processed

    monkeypatch.setattr("vietmeet.stt.workflow.time.monotonic", lambda: clock[0])
    worker = SpeechToTextWorker(
        settings=configured,
        session_factory=factory,
        preprocessor=SlowPreprocessor(),
        speech_to_text=FakeSpeechToText(),
    )

    assert worker.run_once()

    with factory() as db:
        persisted = db.get(ProcessingJob, job.id)
        assert persisted is not None
        assert persisted.status is ProcessingJobStatus.COMPLETED


def test_worker_aborts_chunks_when_job_is_no_longer_running(
    sqlite_engine: object,
    tmp_path: Path,
) -> None:
    factory = make_factory(sqlite_engine)
    configured = settings(tmp_path)
    _, job = enqueue(factory, configured.upload_directory)
    externally_failed = False

    def stop_after_first_chunk() -> None:
        nonlocal externally_failed
        if externally_failed:
            return
        with factory() as db:
            persisted = db.get(ProcessingJob, job.id)
            assert persisted is not None
            persisted.status = ProcessingJobStatus.FAILED
            persisted.error_code = "cancelled_externally"
            persisted.error_message = "Processing was cancelled."
            db.commit()
        externally_failed = True

    stt = FakeSpeechToText(observe_progress=stop_after_first_chunk)
    worker = SpeechToTextWorker(
        settings=configured,
        session_factory=factory,
        preprocessor=FakePreprocessor(),
        speech_to_text=stt,
    )

    assert worker.run_once()

    assert stt.completed_chunks == [1, 2]
    with factory() as db:
        persisted = db.get(ProcessingJob, job.id)
        assert persisted is not None
        assert persisted.status is ProcessingJobStatus.FAILED
        assert persisted.stage == "speech_to_text"
        assert persisted.progress == 50
        assert persisted.error_code == "cancelled_externally"


def test_worker_rejects_upload_path_escape(sqlite_engine: object, tmp_path: Path) -> None:
    factory = make_factory(sqlite_engine)
    configured = settings(tmp_path)
    with factory() as db:
        meeting = Meeting(original_filename="source.wav", audio_path="../escape.wav")
        job = ProcessingJob(meeting=meeting, stage="queued", progress=0)
        db.add_all([meeting, job])
        db.commit()
        job_id = job.id

    worker = SpeechToTextWorker(
        settings=configured,
        session_factory=factory,
        preprocessor=FakePreprocessor(),
        speech_to_text=FakeSpeechToText(),
    )

    assert worker.run_once()

    with factory() as db:
        persisted = db.get(ProcessingJob, job_id)
        assert persisted is not None
        assert persisted.status is ProcessingJobStatus.FAILED
        assert persisted.error_code == "source_audio_missing"
        assert "escape" not in (persisted.error_message or "")
