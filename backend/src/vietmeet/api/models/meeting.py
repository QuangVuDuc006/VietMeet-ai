from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Enum, Float, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from vietmeet.api.core.database import Base
from vietmeet.api.models.common import TimestampMixin
from vietmeet.api.models.enums import MeetingStatus

if TYPE_CHECKING:
    from vietmeet.api.models.processing_job import ProcessingJob
    from vietmeet.api.models.transcript_segment import TranscriptSegment


class Meeting(TimestampMixin, Base):
    __tablename__ = "meetings"
    __table_args__ = (
        CheckConstraint(
            "duration_seconds IS NULL OR duration_seconds > 0",
            name="duration_seconds_positive",
        ),
        CheckConstraint(
            "audio_sample_rate IS NULL OR audio_sample_rate > 0",
            name="audio_sample_rate_positive",
        ),
        CheckConstraint(
            "audio_channels IS NULL OR audio_channels > 0",
            name="audio_channels_positive",
        ),
        CheckConstraint(
            "language_probability IS NULL OR "
            "(language_probability >= 0 AND language_probability <= 1)",
            name="language_probability_between_0_and_1",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    audio_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    processed_audio_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    audio_sample_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    audio_channels: Mapped[int | None] = mapped_column(Integer, nullable=True)
    audio_codec: Mapped[str | None] = mapped_column(String(100), nullable=True)
    language: Mapped[str] = mapped_column(String(10), default="vi", server_default="vi")
    language_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    transcription_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    transcription_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    status: Mapped[MeetingStatus] = mapped_column(
        Enum(
            MeetingStatus,
            name="meeting_status",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda statuses: [status.value for status in statuses],
        ),
        default=MeetingStatus.PENDING,
        server_default=MeetingStatus.PENDING.value,
        nullable=False,
    )

    processing_jobs: Mapped[list["ProcessingJob"]] = relationship(
        back_populates="meeting",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    transcript_segments: Mapped[list["TranscriptSegment"]] = relationship(
        back_populates="meeting",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
