"""Allow users to opt in to displaying notification details on devices."""

from alembic import op
import sqlalchemy as sa

revision = "018_notification_details"
down_revision = "017_notification_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "notification_preferences",
        sa.Column("show_details", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema="public",
    )


def downgrade():
    op.drop_column("notification_preferences", "show_details", schema="public")
