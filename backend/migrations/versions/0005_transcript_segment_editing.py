"""Add transcript segment editing metadata.

Revision ID: 0005_transcript_segment_editing
Revises: 0004_async_processing_jobs
Create Date: 2026-07-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_transcript_segment_editing"
down_revision: str | Sequence[str] | None = "0004_async_processing_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Preserve original transcript text and track later edits."""

    op.add_column("transcript_segments", sa.Column("original_text", sa.Text(), nullable=True))
    op.add_column("transcript_segments", sa.Column("is_edited", sa.Boolean(), nullable=True))
    op.add_column(
        "transcript_segments",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
    )
    op.execute(
        sa.text(
            "UPDATE transcript_segments "
            "SET original_text = text, is_edited = false, updated_at = CURRENT_TIMESTAMP"
        )
    )
    op.alter_column("transcript_segments", "original_text", nullable=False)
    op.alter_column("transcript_segments", "is_edited", nullable=False)
    op.alter_column("transcript_segments", "updated_at", nullable=False)


def downgrade() -> None:
    """Remove transcript segment editing metadata."""

    op.drop_column("transcript_segments", "updated_at")
    op.drop_column("transcript_segments", "is_edited")
    op.drop_column("transcript_segments", "original_text")
