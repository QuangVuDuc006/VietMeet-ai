"""Add durable asynchronous processing job metadata.

Revision ID: 0004_async_processing_jobs
Revises: 0003_vietnamese_speech_to_text
Create Date: 2026-07-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_async_processing_jobs"
down_revision: str | Sequence[str] | None = "0003_vietnamese_speech_to_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add safe failure codes, normalize legacy jobs, and index FIFO claims."""

    op.add_column("processing_jobs", sa.Column("error_code", sa.String(100), nullable=True))
    op.execute(
        sa.text(
            "UPDATE processing_jobs "
            "SET status = 'completed', stage = 'transcript_completed', progress = 100, "
            "error_code = NULL, error_message = NULL "
            "WHERE stage = 'transcript_completed' AND status IN ('pending', 'running')"
        )
    )
    op.execute(
        sa.text(
            "UPDATE meetings SET status = 'completed' "
            "WHERE transcription_completed_at IS NOT NULL AND status <> 'completed'"
        )
    )
    op.execute(
        sa.text(
            "UPDATE processing_jobs "
            "SET status = 'failed', error_code = 'worker_interrupted', "
            "error_message = 'Processing was interrupted and was not retried.' "
            "WHERE status = 'running'"
        )
    )
    op.execute(
        sa.text(
            "UPDATE meetings SET status = 'failed' "
            "WHERE status = 'processing' AND EXISTS ("
            "SELECT 1 FROM processing_jobs "
            "WHERE processing_jobs.meeting_id = meetings.id "
            "AND processing_jobs.status = 'failed' "
            "AND processing_jobs.error_code = 'worker_interrupted'"
            ")"
        )
    )
    op.execute(
        sa.text(
            "UPDATE processing_jobs SET stage = 'queued', progress = 0, "
            "error_code = NULL, error_message = NULL WHERE status = 'pending'"
        )
    )
    op.create_index(
        "ix_processing_jobs_status_created_at",
        "processing_jobs",
        ["status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Remove asynchronous claim metadata."""

    op.drop_index("ix_processing_jobs_status_created_at", table_name="processing_jobs")
    op.drop_column("processing_jobs", "error_code")
