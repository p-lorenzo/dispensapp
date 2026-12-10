"""plan entries track prepared units

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("weekplanrecipe") as batch_op:
        batch_op.add_column(sa.Column("cooked_units", sa.Integer(), nullable=False, server_default="0"))
    # Entries already marked as cooked were cooked in full: pet units are days (= servings),
    # human units are household meals (DISPENSAPP_HOUSEHOLD_SERVINGS, 2 in every deployment).
    op.execute(
        "UPDATE weekplanrecipe SET cooked_units = CASE "
        "WHEN (SELECT kind FROM recipe WHERE recipe.id = weekplanrecipe.recipe_id) = 'pet' THEN servings "
        "ELSE MAX(1, (servings + 1) / 2) END "
        "WHERE cooked = 1"
    )


def downgrade() -> None:
    with op.batch_alter_table("weekplanrecipe") as batch_op:
        batch_op.drop_column("cooked_units")
