"""Track once-per-user daily update reminder attempts.

Revision ID: 016_daily_update_reminders
Revises: 015_task_assignees_security
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '016_daily_update_reminders'
down_revision = '015_task_assignees_security'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table('daily_update_reminder_deliveries', schema='public'):
        op.create_table(
            'daily_update_reminder_deliveries',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('work_date', sa.Date(), nullable=False),
            sa.Column('status', sa.String(length=20), server_default='claimed', nullable=False),
            sa.Column('failure_reason', sa.Text(), nullable=True),
            sa.Column('claimed_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(['user_id'], ['profiles.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('user_id', 'work_date', name='uq_daily_update_reminders_user_date'),
            schema='public',
        )
        inspector = sa.inspect(bind)

    uniques = inspector.get_unique_constraints('daily_update_reminder_deliveries', schema='public')
    if not any(
        item.get('name') == 'uq_daily_update_reminders_user_date'
        or item.get('column_names') == ['user_id', 'work_date']
        for item in uniques
    ):
        op.create_unique_constraint(
            'uq_daily_update_reminders_user_date', 'daily_update_reminder_deliveries',
            ['user_id', 'work_date'], schema='public',
        )

    foreign_keys = inspector.get_foreign_keys('daily_update_reminder_deliveries', schema='public')
    if not any(item.get('constrained_columns') == ['user_id'] and item.get('referred_table') == 'profiles' for item in foreign_keys):
        op.create_foreign_key(
            'fk_daily_update_reminder_deliveries_user_id_profiles',
            'daily_update_reminder_deliveries', 'profiles', ['user_id'], ['id'],
            source_schema='public', referent_schema='public', ondelete='CASCADE',
        )
    op.execute(sa.text(
        'ALTER TABLE public.daily_update_reminder_deliveries ENABLE ROW LEVEL SECURITY'
    ))
    op.execute(sa.text(
        'REVOKE ALL PRIVILEGES ON TABLE public.daily_update_reminder_deliveries FROM PUBLIC'
    ))
    op.execute(sa.text(
        'REVOKE ALL PRIVILEGES ON TABLE public.daily_update_reminder_deliveries FROM anon, authenticated'
    ))


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve reminder delivery history')
