"""Link subscriptions to source orders."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260818_0002"
down_revision: Union[str, None] = "20260807_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "subscriptions",
        sa.Column(
            "order_id",
            sa.Uuid(),
            nullable=True,
        ),
    )

    op.create_foreign_key(
        "fk_subscriptions_order_id_orders",
        "subscriptions",
        "orders",
        ["order_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_index(
        "ix_subscriptions_order_id",
        "subscriptions",
        ["order_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_subscriptions_order_id",
        table_name="subscriptions",
    )

    op.drop_constraint(
        "fk_subscriptions_order_id_orders",
        "subscriptions",
        type_="foreignkey",
    )

    op.drop_column(
        "subscriptions",
        "order_id",
    )
