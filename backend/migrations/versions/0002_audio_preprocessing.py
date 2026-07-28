"""Add canonical audio preprocessing metadata.

Revision ID: 0002_audio_preprocessing
Revises: 0001_initial_database
Create Date: 2026-07-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_audio_preprocessing"
down_revision: str | Sequence[str] | None = "0001_initial_database"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Store the canonical WAV key and verified audio properties."""

    op.add_column("meetings", sa.Column("processed_audio_path", sa.String(1024), nullable=True))
    op.add_column("meetings", sa.Column("audio_sample_rate", sa.Integer(), nullable=True))
    op.add_column("meetings", sa.Column("audio_channels", sa.Integer(), nullable=True))
    op.add_column("meetings", sa.Column("audio_codec", sa.String(100), nullable=True))
    # Task 3 treated probe duration as optional metadata. Preserve those rows while making the
    # new positive-duration invariant safe to apply to values accepted by the old parser.
    op.execute(
        sa.text(
            "UPDATE meetings SET duration_seconds = NULL "
            "WHERE duration_seconds <= 0 "
            "OR duration_seconds::text IN ('NaN', 'Infinity', '-Infinity')"
        )
    )
    op.create_check_constraint(
        op.f("ck_meetings_duration_seconds_positive"),
        "meetings",
        "duration_seconds IS NULL OR duration_seconds > 0",
    )
    op.create_check_constraint(
        op.f("ck_meetings_audio_sample_rate_positive"),
        "meetings",
        "audio_sample_rate IS NULL OR audio_sample_rate > 0",
    )
    op.create_check_constraint(
        op.f("ck_meetings_audio_channels_positive"),
        "meetings",
        "audio_channels IS NULL OR audio_channels > 0",
    )


def downgrade() -> None:
    """Remove canonical audio preprocessing metadata."""

    op.drop_constraint(op.f("ck_meetings_audio_channels_positive"), "meetings", type_="check")
    op.drop_constraint(op.f("ck_meetings_audio_sample_rate_positive"), "meetings", type_="check")
    op.drop_constraint(op.f("ck_meetings_duration_seconds_positive"), "meetings", type_="check")
    op.drop_column("meetings", "audio_codec")
    op.drop_column("meetings", "audio_channels")
    op.drop_column("meetings", "audio_sample_rate")
    op.drop_column("meetings", "processed_audio_path")
