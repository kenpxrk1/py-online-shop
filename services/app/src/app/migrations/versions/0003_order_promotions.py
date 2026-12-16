"""Order discounts and historical amounts."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"

promotion_type = sa.Enum("public", "personal", "welcome", name="order_promotion_type")
grant_source = sa.Enum("admin", "welcome", name="grant_source")


def upgrade() -> None:
    op.create_table(
        "order_promotions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("code", sa.String(32), unique=True),
        sa.Column("discount_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("type", promotion_type, nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("discount_percent > 0 AND discount_percent <= 100", name="discount"),
        sa.CheckConstraint("ends_at > starts_at", name="period"),
        sa.CheckConstraint(
            "(type = 'public' AND code IS NOT NULL AND code <> '' AND code = upper(trim(code))) "
            "OR (type <> 'public' AND code IS NULL)",
            name="code",
        ),
    )
    op.add_column("orders", sa.Column("subtotal_amount", sa.Numeric(12, 2)))
    op.add_column("orders", sa.Column("discount_amount", sa.Numeric(12, 2)))
    op.execute("UPDATE orders SET subtotal_amount = total_amount, discount_amount = 0")
    for name in ("subtotal_amount", "discount_amount"):
        op.alter_column("orders", name, nullable=False)
    op.create_check_constraint(
        "amounts",
        "orders",
        "discount_amount >= 0 AND subtotal_amount = total_amount + discount_amount",
    )
    op.add_column(
        "orders", sa.Column("order_promotion_id", sa.Uuid(), sa.ForeignKey("order_promotions.id"))
    )
    op.add_column("orders", sa.Column("promotion_name_snapshot", sa.String(255)))
    op.add_column("orders", sa.Column("promotion_code_snapshot", sa.String(32)))
    op.add_column("orders", sa.Column("discount_percent_snapshot", sa.Numeric(5, 2)))
    op.create_table(
        "user_promotion_grants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("promotion_id", sa.Uuid(), sa.ForeignKey("order_promotions.id"), nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("assigned_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("source", grant_source, nullable=False),
        sa.Column(
            "assigned_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("orders.id"), unique=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("promotion_id", "user_id"),
        sa.CheckConstraint(
            "(used_at IS NULL) = (order_id IS NULL) AND (used_at IS NULL OR revoked_at IS NULL)",
            name="usage",
        ),
    )
    op.create_index(
        "uq_user_welcome",
        "user_promotion_grants",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("source = 'welcome'"),
    )


def downgrade() -> None:
    op.drop_table("user_promotion_grants")
    op.drop_constraint(op.f("ck_orders_amounts"), "orders", type_="check")
    for name in (
        "discount_percent_snapshot",
        "promotion_code_snapshot",
        "promotion_name_snapshot",
        "order_promotion_id",
        "discount_amount",
        "subtotal_amount",
    ):
        op.drop_column("orders", name)
    op.drop_table("order_promotions")
    grant_source.drop(op.get_bind())
    promotion_type.drop(op.get_bind())
