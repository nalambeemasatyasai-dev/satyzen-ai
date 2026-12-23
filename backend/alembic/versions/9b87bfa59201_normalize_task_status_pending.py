"""normalize_task_status_pending

Revision ID: 9b87bfa59201
Revises: 29e21bdab79c
Create Date: 2026-12-19 11:44:02.856380

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9b87bfa59201'
down_revision: Union[str, Sequence[str], None] = '29e21bdab79c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE tasks SET status = 'pending' WHERE status = 'todo'")


def downgrade() -> None:
    op.execute("UPDATE tasks SET status = 'todo' WHERE status = 'pending'")
