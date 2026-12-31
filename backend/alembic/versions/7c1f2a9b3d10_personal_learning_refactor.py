"""personal learning refactor

Revision ID: 7c1f2a9b3d10
Revises: 48d15d00bbb1
Create Date: 2026-12-30 10:00:00.000000

Notes:
- The interim per-user LLM columns (users.llm_*) were never part of a released
  schema; LLM configuration is now server-side (environment variables), so this
  migration only normalises legacy rows:
  * account role -> single personal learner role ("student")
  * class / teacher assignments cleared (no teacher or class system)
  * share seed courses (owner NULL) so every learner sees the same catalogue
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7c1f2a9b3d10'
down_revision: Union[str, None] = '48d15d00bbb1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1) single personal learner role
    op.execute(sa.text("UPDATE users SET role = 'student' WHERE role IS NOT NULL AND role <> 'student'"))
    # 2) remove class / teacher assignment data (teacher system retired)
    op.execute(sa.text("UPDATE users SET teacher_id = NULL, class_name = NULL"))
    op.execute(sa.text("UPDATE courses SET class_name = NULL"))
    # 3) shared seed content: courses created by former teacher accounts become shared (owner NULL)
    op.execute(
        sa.text(
            "UPDATE courses SET owner_teacher_id = NULL "
            "WHERE owner_teacher_id IN (SELECT id FROM users WHERE username LIKE 'teacher%')"
        )
    )


def downgrade() -> None:
    # Data normalisation is intentionally not reversible.
    pass
