"""Register attendance_entries and attendance_daily_summaries tables with Alembic.

These tables were already created by the initial SQL migration (supabase_all_tables_migration.sql).
This migration only adds missing columns/indexes and ensures Alembic tracks revision 008.

Revision ID: 008_attendance
Revises: 007_mom_status_constraints

Actual schema (from supabase_all_tables_migration.sql):
  attendance_entries:
    id UUID PK, user_id UUID FK->profiles, date DATE,
    entry_time TIMESTAMPTZ, exit_time TIMESTAMPTZ,
    working_hours NUMERIC(4,2), timezone TEXT, created_at TIMESTAMPTZ
    UNIQUE(user_id, date)

  attendance_daily_summaries:
    id UUID PK, user_id UUID FK->profiles, date DATE,
    total_hours NUMERIC(4,2), is_short_hours BOOL,
    consecutive_short_days_count INT, leave_status TEXT,
    finalized_at TIMESTAMPTZ
    UNIQUE(user_id, date)
"""
from alembic import op
import sqlalchemy as sa

revision = '008_attendance'
down_revision = '007_mom_status_constraints'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()

    # Tables already exist from the SQL seed migration.
    # Add any missing columns that our service layer expects.

    # attendance_entries: add is_short_day if not present
    conn.execute(sa.text("""
        ALTER TABLE public.attendance_entries
        ADD COLUMN IF NOT EXISTS is_short_day BOOLEAN NOT NULL DEFAULT FALSE
    """))

    # attendance_daily_summaries: add alert_sent if not present
    conn.execute(sa.text("""
        ALTER TABLE public.attendance_daily_summaries
        ADD COLUMN IF NOT EXISTS alert_sent BOOLEAN NOT NULL DEFAULT FALSE
    """))

    # Add indexes if they don't exist
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_attendance_entries_user_id
        ON public.attendance_entries (user_id)
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_attendance_entries_date
        ON public.attendance_entries (date)
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_attendance_daily_summaries_user_id
        ON public.attendance_daily_summaries (user_id)
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_attendance_daily_summaries_date
        ON public.attendance_daily_summaries (date)
    """))


def downgrade():
    conn = op.get_bind()
    conn.execute(sa.text("ALTER TABLE public.attendance_entries DROP COLUMN IF EXISTS is_short_day"))
    conn.execute(sa.text("ALTER TABLE public.attendance_daily_summaries DROP COLUMN IF EXISTS alert_sent"))
    conn.execute(sa.text("DROP INDEX IF EXISTS ix_attendance_entries_user_id"))
    conn.execute(sa.text("DROP INDEX IF EXISTS ix_attendance_entries_date"))
    conn.execute(sa.text("DROP INDEX IF EXISTS ix_attendance_daily_summaries_user_id"))
    conn.execute(sa.text("DROP INDEX IF EXISTS ix_attendance_daily_summaries_date"))
