"""Keep only the latest view per user and product."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("""
        DELETE FROM product_views WHERE id IN (
            SELECT id FROM (
                SELECT id, row_number() OVER (
                    PARTITION BY user_id, product_id ORDER BY viewed_at DESC, id DESC
                ) AS position
                FROM product_views
            ) ranked WHERE position > 1
        )
    """)
    op.create_unique_constraint(
        "uq_product_views_user_product", "product_views", ["user_id", "product_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_product_views_user_product", "product_views", type_="unique")
