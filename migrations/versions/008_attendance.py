"""Ensure attendance tables exist and add their supporting columns and indexes.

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
from sqlalchemy.dialects import postgresql

revision = '008_attendance'
down_revision = '007_mom_status_constraints'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    # Some installations were initialized from the SQL seed and already have
    # these tables. The documented Alembic setup does not create them, so create
    # either table only when it is absent and then apply the same additive
    # column/index updates to both paths.
    if not inspector.has_table('attendance_entries', schema='public'):
        op.create_table(
            'attendance_entries',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False,
                      server_default=sa.text('gen_random_uuid()')),
            sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('date', sa.Date(), nullable=False),
            sa.Column('entry_time', sa.DateTime(timezone=True), nullable=False),
            sa.Column('exit_time', sa.DateTime(timezone=True), nullable=True),
            sa.Column('working_hours', sa.Numeric(4, 2), nullable=True),
            sa.Column('timezone', sa.Text(), nullable=False, server_default='Asia/Kolkata'),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column('is_short_day', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.ForeignKeyConstraint(['user_id'], ['public.profiles.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('user_id', 'date', name='uq_attendance_entries_user_date'),
            schema='public',
        )

    if not inspector.has_table('attendance_daily_summaries', schema='public'):
        op.create_table(
            'attendance_daily_summaries',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False,
                      server_default=sa.text('gen_random_uuid()')),
            sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('date', sa.Date(), nullable=False),
            sa.Column('total_hours', sa.Numeric(4, 2), nullable=False, server_default='0'),
            sa.Column('is_short_hours', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('consecutive_short_days_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('leave_status', sa.Text(), nullable=True),
            sa.Column('finalized_at', sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column('alert_sent', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.ForeignKeyConstraint(['user_id'], ['public.profiles.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('user_id', 'date', name='uq_attendance_summaries_user_date'),
            schema='public',
        )

    # Preserve compatibility with existing SQL-seeded tables that predate
    # these columns.
    conn.execute(sa.text("""
        ALTER TABLE public.attendance_entries
        ADD COLUMN IF NOT EXISTS is_short_day BOOLEAN NOT NULL DEFAULT FALSE
    """))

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
