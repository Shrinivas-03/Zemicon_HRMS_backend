"""Store the admin-managed attendance exclusion list."""

from alembic import op
import sqlalchemy as sa

revision = "019_attendance_exclusions"
down_revision = "018_notification_details"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "attendance_exclusions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.CheckConstraint(
            "ends_on IS NULL OR ends_on >= starts_on",
            name="ck_attendance_exclusion_dates",
        ),
        schema="public",
    )
    op.create_index("ix_attendance_exclusions_email", "attendance_exclusions", ["email"], schema="public")
    op.create_index(
        "uq_attendance_exclusions_active_email",
        "attendance_exclusions",
        ["email"],
        unique=True,
        postgresql_where=sa.text("ends_on IS NULL"),
        schema="public",
    )
    op.execute("ALTER TABLE public.attendance_exclusions ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.attendance_exclusions FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON public.attendance_exclusions FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                REVOKE ALL ON public.attendance_exclusions FROM authenticated;
            END IF;
        END
        $$;
    """)


def downgrade():
    op.drop_table("attendance_exclusions", schema="public")
