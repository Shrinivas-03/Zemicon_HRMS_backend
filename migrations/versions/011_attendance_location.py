"""Store user-triggered geolocation with attendance entry and exit.

Revision ID: 011_attendance_location
Revises: 010_daily_updates
"""
from alembic import op
import sqlalchemy as sa

revision = '011_attendance_location'
down_revision = '010_daily_updates'
branch_labels = None
depends_on = None


def upgrade():
    for name in (
        'entry_latitude',
        'entry_longitude',
        'entry_accuracy_meters',
        'exit_latitude',
        'exit_longitude',
        'exit_accuracy_meters',
    ):
        op.add_column(
            'attendance_entries',
            sa.Column(name, sa.Float(), nullable=True),
            schema='public',
        )


def downgrade():
    for name in (
        'exit_accuracy_meters',
        'exit_longitude',
        'exit_latitude',
        'entry_accuracy_meters',
        'entry_longitude',
        'entry_latitude',
    ):
        op.drop_column('attendance_entries', name, schema='public')
