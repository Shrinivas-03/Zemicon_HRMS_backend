"""Extend the existing meeting tables for authenticated MoM workflows.

Revision ID: 006_minutes_of_meeting
Revises: 005_leave_policy_setup
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '006_minutes_of_meeting'
down_revision = '005_leave_policy_setup'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('meetings', sa.Column('updated_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('profiles.id', ondelete='SET NULL'), nullable=True))
    op.add_column('meetings', sa.Column('published_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('profiles.id', ondelete='SET NULL'), nullable=True))
    op.add_column('meetings', sa.Column('published_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('meetings', sa.Column('archived_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('profiles.id', ondelete='SET NULL'), nullable=True))
    op.add_column('meetings', sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('action_points', sa.Column('context', sa.Text(), nullable=True))

    # The legacy meeting tables used timestamp-without-time-zone. Existing
    # values are interpreted as UTC; new API writes always send aware UTC.
    for table, column in [
        ('meetings', 'start_time'), ('meetings', 'end_time'),
        ('meetings', 'created_at'), ('meetings', 'updated_at'),
        ('meeting_agenda_items', 'created_at'), ('action_points', 'created_at'),
    ]:
        op.execute(sa.text(
            f'ALTER TABLE {table} ALTER COLUMN {column} TYPE TIMESTAMPTZ '
            f'USING {column} AT TIME ZONE \'UTC\''
        ))

    op.create_index('ix_meetings_date', 'meetings', ['date'])
    op.create_index('ix_meetings_status', 'meetings', ['status'])
    op.create_index('ix_meetings_created_by', 'meetings', ['created_by'])
    op.create_index('ix_meetings_is_hidden', 'meetings', ['is_hidden'])
    op.create_index('ix_meeting_agenda_items_meeting_order', 'meeting_agenda_items', ['meeting_id', 'order_index'])
    op.create_index('ix_action_points_meeting_id', 'action_points', ['meeting_id'])
    op.create_index('ix_meeting_attendees_user_id', 'meeting_attendees', ['user_id'])

    op.create_table(
        'meeting_links',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('meeting_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('meetings.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(300), nullable=False),
        sa.Column('url', sa.Text(), nullable=False),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('profiles.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_meeting_links_meeting_id', 'meeting_links', ['meeting_id'])

    op.create_table(
        'meeting_attachments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('meeting_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('meetings.id', ondelete='CASCADE'), nullable=False),
        sa.Column('action_point_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('action_points.id', ondelete='SET NULL'), nullable=True),
        sa.Column('uploaded_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('profiles.id', ondelete='SET NULL'), nullable=True),
        sa.Column('original_filename', sa.String(255), nullable=False),
        sa.Column('storage_path', sa.Text(), nullable=False, unique=True),
        sa.Column('mime_type', sa.String(150), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_meeting_attachments_meeting_id', 'meeting_attachments', ['meeting_id'])
    op.create_index('ix_meeting_attachments_action_point_id', 'meeting_attachments', ['action_point_id'])
    op.create_check_constraint('ck_meeting_attachments_positive_size', 'meeting_attachments', 'size_bytes > 0')


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve meeting minutes, tasks, and file metadata')
