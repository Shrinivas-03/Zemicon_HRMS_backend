"""Allow new leave requests without legacy team assignment.

Revision ID: 009_teamless_leave_requests
Revises: 008_attendance
"""
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '009_teamless_leave_requests'
down_revision = '008_attendance'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        'leave_requests',
        'team_id',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve teamless leave request data')
