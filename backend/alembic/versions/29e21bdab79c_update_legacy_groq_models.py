"""update_legacy_groq_models

Revision ID: 29e21bdab79c
Revises: 78385324f7f9
Create Date: 2026-12-19 11:20:50.795237

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '29e21bdab79c'
down_revision: Union[str, Sequence[str], None] = '78385324f7f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


LEGACY_MODELS = (
    "'llama-3.3-70b-versatile', "
    "'llama-3.1-8b-instant', "
    "'meta-llama/llama-4-scout-17b-16e-instruct', "
    "'qwen/qwen3-32b'"
)


def upgrade() -> None:
    op.execute(
        f"UPDATE users SET preferred_model = 'openai/gpt-oss-120b' "
        f"WHERE preferred_model IN ({LEGACY_MODELS})"
    )
    op.execute(
        f"UPDATE conversations SET model_name = 'openai/gpt-oss-120b' "
        f"WHERE model_name IN ({LEGACY_MODELS})"
    )


def downgrade() -> None:
    pass
