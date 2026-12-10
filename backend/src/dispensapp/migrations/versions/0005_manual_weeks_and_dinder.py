"""manual week lifecycle and dinder tables

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10 19:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("weekplan", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_weekplan_week_start"))
        batch_op.create_index(batch_op.f("ix_weekplan_week_start"), ["week_start"], unique=False)
        batch_op.add_column(sa.Column("closed_at", sa.DateTime(), nullable=True))
        batch_op.create_index(batch_op.f("ix_weekplan_closed_at"), ["closed_at"], unique=False)

    # Keep only the latest existing week plan open; archive older calendar weeks.
    op.execute(
        sa.text(
            "UPDATE weekplan "
            "SET closed_at = datetime(week_start, '+6 days') "
            "WHERE id NOT IN ("
            "  SELECT id FROM weekplan ORDER BY week_start DESC, id DESC LIMIT 1"
            ")"
        )
    )

    op.create_table(
        "dindersession",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("week_plan_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("meal_slot", sa.Enum("lunch", "dinner", name="mealslot"), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["week_plan_id"], ["weekplan.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("week_plan_id", "day", "meal_slot", "user_id"),
    )
    with op.batch_alter_table("dindersession", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_dindersession_day"), ["day"], unique=False)
        batch_op.create_index(batch_op.f("ix_dindersession_user_id"), ["user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_dindersession_week_plan_id"), ["week_plan_id"], unique=False)

    op.create_table(
        "dindervote",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("liked", sa.Boolean(), nullable=False),
        sa.Column("voted_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["recipe.id"]),
        sa.ForeignKeyConstraint(["session_id"], ["dindersession.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "recipe_id"),
    )
    with op.batch_alter_table("dindervote", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_dindervote_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_dindervote_session_id"), ["session_id"], unique=False)


def downgrade() -> None:
    op.drop_table("dindervote")
    op.drop_table("dindersession")
    with op.batch_alter_table("weekplan", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_weekplan_closed_at"))
        batch_op.drop_column("closed_at")
        batch_op.drop_index(batch_op.f("ix_weekplan_week_start"))
        batch_op.create_index(batch_op.f("ix_weekplan_week_start"), ["week_start"], unique=True)
