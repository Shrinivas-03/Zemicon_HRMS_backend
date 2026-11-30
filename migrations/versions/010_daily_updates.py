"""Create daily updates.

Revision ID: 010_daily_updates
Revises: 009_teamless_leave_requests
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '010_daily_updates'
down_revision = '009_teamless_leave_requests'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'daily_updates',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('author_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('profiles.id'), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('completed', sa.Text(), nullable=False),
        sa.Column('planned', sa.Text(), nullable=False),
        sa.Column('blockers', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('author_id', 'work_date', name='uq_daily_updates_author_date'),
    )
    op.create_index('ix_daily_updates_work_date', 'daily_updates', ['work_date'])


def downgrade():
    op.drop_index('ix_daily_updates_work_date', table_name='daily_updates')
    op.drop_table('daily_updates')
