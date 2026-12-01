"""Normalize task assignees and restrict direct Supabase Data API access.

Revision ID: 015_task_assignees_security
Revises: 014_attendance_entries_privacy
"""
from alembic import op
import sqlalchemy as sa


revision = '015_task_assignees_security'
down_revision = '014_attendance_entries_privacy'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table('task_assignees', schema='public'):
        op.create_table(
            'task_assignees',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('task_id', sa.UUID(), nullable=False),
            sa.Column('user_id', sa.UUID(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['user_id'], ['profiles.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('task_id', 'user_id', name='uq_task_assignees_task_user'),
            schema='public',
        )
        inspector = sa.inspect(bind)

    uniques = inspector.get_unique_constraints('task_assignees', schema='public')
    if not any(
        item.get('name') == 'uq_task_assignees_task_user'
        or item.get('column_names') == ['task_id', 'user_id']
        for item in uniques
    ):
        op.create_unique_constraint(
            'uq_task_assignees_task_user', 'task_assignees', ['task_id', 'user_id'], schema='public'
        )

    foreign_keys = inspector.get_foreign_keys('task_assignees', schema='public')
    if not any(item.get('constrained_columns') == ['task_id'] and item.get('referred_table') == 'tasks' for item in foreign_keys):
        op.create_foreign_key(
            'fk_task_assignees_task_id_tasks', 'task_assignees', 'tasks', ['task_id'], ['id'],
            source_schema='public', referent_schema='public', ondelete='CASCADE',
        )
    if not any(item.get('constrained_columns') == ['user_id'] and item.get('referred_table') == 'profiles' for item in foreign_keys):
        op.create_foreign_key(
            'fk_task_assignees_user_id_profiles', 'task_assignees', 'profiles', ['user_id'], ['id'],
            source_schema='public', referent_schema='public', ondelete='CASCADE',
        )

    indexes = inspector.get_indexes('task_assignees', schema='public')
    if not any(item.get('name') == 'ix_task_assignees_user_id' for item in indexes):
        op.create_index('ix_task_assignees_user_id', 'task_assignees', ['user_id'], schema='public')

    op.execute(sa.text(
        'INSERT INTO public.task_assignees (id, task_id, user_id) '
        'SELECT gen_random_uuid(), id, assigned_to_id FROM public.tasks '
        'ON CONFLICT (task_id, user_id) DO NOTHING'
    ))

    for table in ('tasks', 'task_links', 'task_updates', 'task_assignees'):
        op.execute(sa.text(f'ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY'))
        op.execute(sa.text(f"""
            DO $$
            DECLARE policy_name text;
            BEGIN
                FOR policy_name IN
                    SELECT policyname FROM pg_policies
                    WHERE schemaname = 'public' AND tablename = '{table}'
                LOOP
                    EXECUTE format('DROP POLICY IF EXISTS %I ON public.{table}', policy_name);
                END LOOP;
            END $$;
        """))
        op.execute(sa.text(f'REVOKE ALL PRIVILEGES ON TABLE public.{table} FROM PUBLIC'))
        op.execute(sa.text(f'REVOKE ALL PRIVILEGES ON TABLE public.{table} FROM anon, authenticated'))


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve task access controls and assignments')
