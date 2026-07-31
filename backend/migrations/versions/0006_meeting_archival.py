"""Add reversible meeting archival.

Revision ID: 0006_meeting_archival
Revises: 0005_transcript_segment_editing
Create Date: 2026-07-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_meeting_archival"
down_revision: str | Sequence[str] | None = "0005_transcript_segment_editing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("meetings", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_meetings_archived_at", "meetings", ["archived_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_meetings_archived_at", table_name="meetings")
    op.drop_column("meetings", "archived_at")
