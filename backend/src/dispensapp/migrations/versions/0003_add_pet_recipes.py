"""add pet recipes

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10 09:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("recipe", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "kind",
                sa.Enum("human", "pet", name="recipekind"),
                nullable=False,
                server_default="human",
            )
        )
        batch_op.create_index(batch_op.f("ix_recipe_kind"), ["kind"], unique=False)

    with op.batch_alter_table("shoppingitem", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("for_pets", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("shoppingitem", schema=None) as batch_op:
        batch_op.drop_column("for_pets")

    with op.batch_alter_table("recipe", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_recipe_kind"))
        batch_op.drop_column("kind")
