from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import Enum, Float, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apps.api.core.database import Base
from apps.api.models.common import TimestampMixin
from apps.api.models.enums import MeetingStatus

if TYPE_CHECKING:
    from apps.api.models.processing_job import ProcessingJob
    from apps.api.models.transcript_segment import TranscriptSegment


class Meeting(TimestampMixin, Base):
    __tablename__ = "meetings"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    audio_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    language: Mapped[str] = mapped_column(String(10), default="vi", server_default="vi")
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
