"""Restrict Supabase Data API access to employee attendance records.

Revision ID: 014_attendance_entries_privacy
Revises: 013_attendance_qr_security
"""
from alembic import op
import sqlalchemy as sa

revision = '014_attendance_entries_privacy'
down_revision = '013_attendance_qr_security'
branch_labels = None
depends_on = None


def upgrade():
    # Do not FORCE RLS: the backend database owner retains access. No client
    # role policies are appropriate for precise employee attendance records.
    op.execute(sa.text(
        'ALTER TABLE public.attendance_entries ENABLE ROW LEVEL SECURITY'
    ))
    op.execute(sa.text("""
        DO $$
        DECLARE policy_name text;
        BEGIN
            FOR policy_name IN
                SELECT policyname
                FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = 'attendance_entries'
            LOOP
                EXECUTE format(
                    'DROP POLICY IF EXISTS %I ON public.attendance_entries',
                    policy_name
                );
            END LOOP;
        END $$;
    """))
    op.execute(sa.text(
        'REVOKE ALL PRIVILEGES ON TABLE public.attendance_entries FROM PUBLIC'
    ))
    op.execute(sa.text(
        'REVOKE ALL PRIVILEGES ON TABLE public.attendance_entries FROM anon, authenticated'
    ))


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve attendance location privacy')
