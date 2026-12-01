"""Add one-time QR challenges for geofenced attendance.

Revision ID: 012_attendance_qr_challenges
Revises: 011_attendance_location
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '012_attendance_qr_challenges'
down_revision = '011_attendance_location'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'attendance_qr_challenges',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            'user_id',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('profiles.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column('action', sa.String(length=10), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False, unique=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("action IN ('entry', 'exit')", name='ck_attendance_qr_challenges_action'),
        schema='public',
    )
    op.create_index(
        'ix_attendance_qr_challenges_user_id',
        'attendance_qr_challenges',
        ['user_id'],
        schema='public',
    )


def downgrade():
    op.drop_index('ix_attendance_qr_challenges_user_id', table_name='attendance_qr_challenges', schema='public')
    op.drop_table('attendance_qr_challenges', schema='public')
