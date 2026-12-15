"""One active cart per user; existing duplicates must be resolved before upgrade."""
from alembic import op
import sqlalchemy as sa
revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_index("uq_carts_active_user", "carts", ["user_id"], unique=True, postgresql_where=sa.text("status = 'active' AND user_id IS NOT NULL"), sqlite_where=sa.text("status = 'active' AND user_id IS NOT NULL"))

def downgrade() -> None:
    op.drop_index("uq_carts_active_user", table_name="carts")
