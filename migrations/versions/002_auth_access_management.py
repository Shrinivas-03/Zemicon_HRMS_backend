"""Additive schema changes for authenticated user and invitation management.

Revision ID: 002_auth_access_management
Revises: 001_leave
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '002_auth_access_management'
down_revision = '001_leave'
branch_labels = None
depends_on = None


def upgrade():
    # Keep the legacy single-role field for compatibility; multi-role access is
    # sourced from the existing roles/user_roles tables after this migration.
    op.add_column('profiles', sa.Column('employee_code', sa.String(100), nullable=True))
    op.create_unique_constraint('uq_profiles_employee_code', 'profiles', ['employee_code'])

    op.add_column('invitations', sa.Column('full_name', sa.String(200), nullable=True))
    op.add_column('invitations', sa.Column('employee_code', sa.String(100), nullable=True))
    op.add_column('invitations', sa.Column('intended_team_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('invitations', sa.Column('auth_user_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('invitations', sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('invitations', sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True))
    op.create_foreign_key('fk_invitations_intended_team_id_teams', 'invitations', 'teams', ['intended_team_id'], ['id'])
    # Native Supabase invitation tokens are never persisted by this app.
    op.alter_column('invitations', 'token', existing_type=sa.Text(), nullable=True)
    op.execute(sa.text(
        "CREATE UNIQUE INDEX uq_invitations_pending_email_lower "
        "ON invitations (lower(email)) WHERE status = 'Pending'"
    ))

    # The existing user_roles unique constraint is retained; use it for safe backfill.
    op.execute(sa.text("""
        INSERT INTO user_roles (id, user_id, role_id, assigned_at)
        SELECT gen_random_uuid(), p.id, r.id, now()
        FROM profiles AS p
        JOIN roles AS r ON lower(r.name) = lower(p.role)
        ON CONFLICT (user_id, role_id) DO NOTHING
    """))


def downgrade():
    # Downgrading would discard profile and invitation metadata. Preserve it.
    raise RuntimeError('Downgrade is disabled to preserve existing HRMS data')
