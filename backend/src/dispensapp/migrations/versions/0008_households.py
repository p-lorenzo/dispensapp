"""households: existing data goes to one household with every module on

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-17 14:00:00.000000
"""

import os
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNED = ("product", "recipe", "weekplan", "importjob", "user")
# The initial schema left this constraint unnamed; batch mode needs a name to drop it.
NAMING = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def upgrade() -> None:
    household = op.create_table(
        "household",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("servings", sa.Integer(), nullable=False),
        sa.Column("modules", sa.JSON(), nullable=False),
        sa.Column("disabled_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("user") as batch_op:
        batch_op.add_column(sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("disabled_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True))
    for table in OWNED:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(sa.Column("household_id", sa.Integer(), nullable=True))

    bind = op.get_bind()
    if any(bind.scalar(sa.text(f'SELECT count(*) FROM "{table}"')) for table in OWNED):
        op.bulk_insert(
            household,
            [
                {
                    "id": 1,
                    "name": "Casa",
                    "servings": int(os.environ.get("DISPENSAPP_HOUSEHOLD_SERVINGS") or 2),
                    "modules": ["pets", "dinder", "imports"],
                    "created_at": datetime.now(UTC),
                }
            ],
        )
        for table in OWNED:
            op.execute(sa.text(f'UPDATE "{table}" SET household_id = 1'))
        # The first account created is the owner of the instance.
        op.execute(sa.text('UPDATE "user" SET is_admin = 1 WHERE id = (SELECT min(id) FROM "user")'))

    for table in OWNED:
        with op.batch_alter_table(table, naming_convention=NAMING) as batch_op:
            batch_op.alter_column("household_id", existing_type=sa.Integer(), nullable=False)
            batch_op.create_foreign_key(f"fk_{table}_household_id", "household", ["household_id"], ["id"])
            batch_op.create_index(f"ix_{table}_household_id", ["household_id"], unique=False)
            if table == "product":
                batch_op.drop_index("ix_product_name")
                batch_op.create_index("ix_product_name", ["name"], unique=False)
                batch_op.create_unique_constraint("uq_product_household_name", ["household_id", "name"])
            elif table == "recipe":
                batch_op.drop_constraint("uq_recipe_source_url", type_="unique")
                batch_op.create_unique_constraint(
                    "uq_recipe_household_source_url", ["household_id", "source_url"]
                )


def downgrade() -> None:
    count = op.get_bind().scalar(sa.text("SELECT count(*) FROM household"))
    if count > 1:
        raise RuntimeError("cannot merge several households back into one: restore a backup instead")
    for table in OWNED:
        with op.batch_alter_table(table, naming_convention=NAMING) as batch_op:
            if table == "product":
                batch_op.drop_constraint("uq_product_household_name", type_="unique")
                batch_op.drop_index("ix_product_name")
                batch_op.create_index("ix_product_name", ["name"], unique=True)
            elif table == "recipe":
                batch_op.drop_constraint("uq_recipe_household_source_url", type_="unique")
                batch_op.create_unique_constraint("uq_recipe_source_url", ["source_url"])
            batch_op.drop_index(f"ix_{table}_household_id")
            batch_op.drop_constraint(f"fk_{table}_household_id", type_="foreignkey")
            batch_op.drop_column("household_id")
            if table == "user":
                batch_op.drop_column("is_admin")
                batch_op.drop_column("disabled_at")
    op.drop_table("household")
