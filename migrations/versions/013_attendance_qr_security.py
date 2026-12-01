"""Restrict QR challenge access and index cleanup/rate-limit queries.

Revision ID: 013_attendance_qr_security
Revises: 012_attendance_qr_challenges
"""
from alembic import op
import sqlalchemy as sa

revision = '013_attendance_qr_security'
down_revision = '012_attendance_qr_challenges'
branch_labels = None
depends_on = None


def upgrade():
    # The API connects as the table owner and retains owner access. Do not use
    # FORCE ROW LEVEL SECURITY; no client-role policies are created here.
    op.execute(sa.text(
        'ALTER TABLE public.attendance_qr_challenges ENABLE ROW LEVEL SECURITY'
    ))
    op.execute(sa.text(
        'REVOKE ALL PRIVILEGES ON TABLE public.attendance_qr_challenges FROM PUBLIC'
    ))
    op.execute(sa.text(
        'REVOKE ALL PRIVILEGES ON TABLE public.attendance_qr_challenges FROM anon, authenticated'
    ))

    # Expiry supports bounded retention cleanup; the compound index supports
    # per-user challenge creation throttling.
    op.create_index(
        'ix_attendance_qr_challenges_expires_at',
        'attendance_qr_challenges',
        ['expires_at'],
        schema='public',
    )
    op.create_index(
        'ix_attendance_qr_challenges_user_created_at',
        'attendance_qr_challenges',
        ['user_id', 'created_at'],
        schema='public',
    )


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve attendance QR security')
