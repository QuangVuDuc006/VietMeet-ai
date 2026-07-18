"""Add Vietnamese speech-to-text persistence metadata and stricter constraints.

Revision ID: 0003_vietnamese_speech_to_text
Revises: 0002_audio_preprocessing
Create Date: 2026-07-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_vietnamese_speech_to_text"
down_revision: str | Sequence[str] | None = "0002_audio_preprocessing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Store transcript metadata and reject empty or zero-length transcript segments."""

    op.add_column("meetings", sa.Column("language_probability", sa.Float(), nullable=True))
    op.add_column("meetings", sa.Column("transcription_model", sa.String(100), nullable=True))
    op.add_column(
        "meetings",
        sa.Column("transcription_completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_meetings_language_probability_between_0_and_1"),
        "meetings",
        "language_probability IS NULL OR (language_probability >= 0 AND language_probability <= 1)",
    )
    op.execute(sa.text("DELETE FROM transcript_segments WHERE length(trim(text)) = 0"))
    op.execute(sa.text("DELETE FROM transcript_segments WHERE end_time <= start_time"))
    op.drop_constraint(
        op.f("ck_transcript_segments_end_time_after_start_time"),
        "transcript_segments",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_transcript_segments_end_time_after_start_time"),
        "transcript_segments",
        "end_time > start_time",
    )
    op.create_check_constraint(
        op.f("ck_transcript_segments_text_non_empty"),
        "transcript_segments",
        "length(trim(text)) > 0",
    )


def downgrade() -> None:
    """Remove transcription metadata and restore the original timing constraint."""

    op.drop_constraint(
        op.f("ck_transcript_segments_text_non_empty"),
        "transcript_segments",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_transcript_segments_end_time_after_start_time"),
        "transcript_segments",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_transcript_segments_end_time_after_start_time"),
        "transcript_segments",
        "end_time >= start_time",
    )
    op.drop_constraint(
        op.f("ck_meetings_language_probability_between_0_and_1"),
        "meetings",
        type_="check",
    )
    op.drop_column("meetings", "transcription_completed_at")
    op.drop_column("meetings", "transcription_model")
    op.drop_column("meetings", "language_probability")
