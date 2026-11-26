"""Add local user accounts and password-reset token storage.

Revision ID: 004_local_user_auth
Revises: 003_unique_employee_codes
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '004_local_user_auth'
down_revision = '003_unique_employee_codes'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'users',
        sa.Column('id', postgresql.UUID(as_uuid=True), sa.ForeignKey('profiles.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('email', sa.String(320), nullable=False, unique=True),
        sa.Column('password_hash', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('token_version', sa.Integer(), server_default='0', nullable=False),
        sa.Column('password_changed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        'password_reset_tokens',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_password_reset_tokens_user_id', 'password_reset_tokens', ['user_id'])
    # Preserve profile identifiers and all role/team/leave references. Existing
    # Supabase passwords cannot be transferred; migrated accounts set a local
    # password through the normal reset flow.
    op.execute(sa.text("""
        INSERT INTO users (id, email, is_active)
        SELECT id, lower(btrim(email)), is_active FROM profiles
    """))
    # Keep the legacy invitation identity column for historical data. Application
    # authentication no longer reads or writes it.


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve local account data and password hashes')
