import logging
import time
from collections.abc import Callable

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection

from vietmeet.api.core.config import Settings
from vietmeet.api.core.database import SessionLocal, engine
from vietmeet.audio.preprocessing import AudioPreprocessingError, AudioPreprocessor
from vietmeet.stt.dependencies import build_speech_to_text_service
from vietmeet.stt.job_queue import (
    SessionFactory,
    claim_next_job,
    mark_abandoned_jobs_failed,
    mark_job_failed,
)
from vietmeet.stt.whisper_service import SpeechToTextError, SpeechToTextService
from vietmeet.stt.workflow import process_claimed_job

logger = logging.getLogger(__name__)
WORKER_ADVISORY_LOCK_KEY = 0x564945544D454554


class WorkerAlreadyRunningError(RuntimeError):
    """Another worker owns the process-wide PostgreSQL advisory lock."""


class SpeechToTextWorker:
    """Single-process PostgreSQL queue worker intended to own one model/GPU."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: SessionFactory = SessionLocal,
        preprocessor: AudioPreprocessor | None = None,
        speech_to_text: SpeechToTextService | None = None,
        lock_engine: Engine | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.preprocessor = preprocessor or AudioPreprocessor(
            ffmpeg_binary=settings.ffmpeg_binary,
            ffprobe_binary=settings.ffprobe_binary,
            timeout_seconds=settings.ffmpeg_timeout_seconds,
            max_duration_seconds=settings.max_audio_duration_seconds,
        )
        self.speech_to_text = speech_to_text or build_speech_to_text_service(settings)
        self.lock_engine = (
            lock_engine
            if lock_engine is not None
            else (engine if session_factory is SessionLocal else None)
        )
        self._lock_connection: Connection | None = None

    def startup(self) -> int:
        self._acquire_advisory_lock()
        try:
            return mark_abandoned_jobs_failed(self.session_factory)
        except BaseException:
            self.shutdown()
            raise

    def _acquire_advisory_lock(self) -> None:
        if (
            self._lock_connection is not None
            or self.lock_engine is None
            or self.lock_engine.dialect.name != "postgresql"
        ):
            return
        connection = self.lock_engine.connect()
        try:
            acquired = connection.execute(
                text("SELECT pg_try_advisory_lock(:lock_key)"),
                {"lock_key": WORKER_ADVISORY_LOCK_KEY},
            ).scalar_one()
        except BaseException:
            connection.close()
            raise
        if not acquired:
            connection.close()
            raise WorkerAlreadyRunningError("another speech-to-text worker is active")
        try:
            connection.commit()
        except BaseException:
            connection.close()
            raise
        self._lock_connection = connection

    def shutdown(self) -> None:
        connection = self._lock_connection
        self._lock_connection = None
        if connection is None:
            return
        try:
            connection.execute(
                text("SELECT pg_advisory_unlock(:lock_key)"),
                {"lock_key": WORKER_ADVISORY_LOCK_KEY},
            )
            connection.commit()
        finally:
            connection.close()

    def run_once(self) -> bool:
        job_id = claim_next_job(self.session_factory)
        if job_id is None:
            return False
        try:
            process_claimed_job(
                job_id=job_id,
                settings=self.settings,
                session_factory=self.session_factory,
                preprocessor=self.preprocessor,
                speech_to_text=self.speech_to_text,
            )
        except (AudioPreprocessingError, SpeechToTextError) as exc:
            mark_job_failed(
                self.session_factory,
                job_id,
                error_code=exc.category,
                error_message=exc.safe_message,
            )
            logger.warning("Meeting processing failed job_id=%s category=%s", job_id, exc.category)
        except Exception:
            mark_job_failed(
                self.session_factory,
                job_id,
                error_code="processing_failed",
                error_message="Meeting processing failed.",
            )
            logger.exception("Unexpected meeting processing failure job_id=%s", job_id)
        return True

    def run_forever(self, *, should_stop: Callable[[], bool] | None = None) -> None:
        try:
            self.startup()
            while should_stop is None or not should_stop():
                if not self.run_once():
                    time.sleep(self.settings.stt_worker_poll_seconds)
        finally:
            self.shutdown()
