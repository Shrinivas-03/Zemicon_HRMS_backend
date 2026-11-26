"""Align MoM status checks with the API workflow.

Revision ID: 007_mom_status_constraints
Revises: 006_minutes_of_meeting
"""
from alembic import op
import sqlalchemy as sa


revision = '007_mom_status_constraints'
down_revision = '006_minutes_of_meeting'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(sa.text(
        'ALTER TABLE meetings DROP CONSTRAINT IF EXISTS meetings_status_check'
    ))
    op.create_check_constraint(
        'meetings_status_check', 'meetings', "status IN ('Draft', 'Published', 'Archived')"
    )

    op.execute(sa.text(
        'ALTER TABLE meeting_attendees '
        'DROP CONSTRAINT IF EXISTS meeting_attendees_attendance_status_check'
    ))
    op.create_check_constraint(
        'meeting_attendees_attendance_status_check', 'meeting_attendees',
        "attendance_status IN ('Invited', 'Present', 'Absent', 'Excused')",
    )


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve archived MoM states and invitations')
