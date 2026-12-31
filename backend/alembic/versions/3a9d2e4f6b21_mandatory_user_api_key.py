"""mandatory per-account LLM API key

Revision ID: 3a9d2e4f6b21
Revises: 7c1f2a9b3d10
Create Date: 2026-12-30 12:00:00.000000

Notes:
- Every account must bring and verify its own LLM API key before using any AI
  service. Adds the per-account LLM configuration columns back to ``users``:
  * llm_provider, llm_api_key_enc (encrypted at rest), llm_base_url, llm_model
  * llm_configured_at, llm_verified_at (connection test must pass to unlock AI)
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '3a9d2e4f6b21'
down_revision: Union[str, None] = '7c1f2a9b3d10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = [
    ("llm_provider", sa.String(length=32)),
    ("llm_api_key_enc", sa.Text()),
    ("llm_base_url", sa.String(length=256)),
    ("llm_model", sa.String(length=128)),
    ("llm_configured_at", sa.DateTime(timezone=True)),
    ("llm_verified_at", sa.DateTime(timezone=True)),
]


def _existing_columns() -> set[str]:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return {c["name"] for c in inspector.get_columns("users")}


def upgrade() -> None:
    existing = _existing_columns()
    for name, coltype in _COLUMNS:
        if name not in existing:
            op.add_column("users", sa.Column(name, coltype, nullable=True))


def downgrade() -> None:
    existing = _existing_columns()
    with op.batch_alter_table("users") as batch:
        for name, _ in _COLUMNS:
            if name in existing:
                batch.drop_column(name)
