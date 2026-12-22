"""add resolved_budget to schedule_runs

Revision ID: d9e7a8b0c1f2
Revises: c8d6f7a9b0e1
Create Date: 2026-12-21 12:00:00.000000+00:00

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d9e7a8b0c1f2"
down_revision: Union[str, Sequence[str], None] = "c8d6f7a9b0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the nullable resolved_budget column to schedule_runs.

    VARCHAR(256) matches the budget format limit (1-256 printable ASCII characters), which both
    budget sources are validated against. Nullable with no server default and no backfill:
    existing runs read as NULL, meaning "no budget recorded". No index: the column is only read
    back with its run.
    """
    op.add_column(
        "schedule_runs",
        sa.Column("resolved_budget", sa.String(256), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("schedule_runs", "resolved_budget")
