"""Extend the existing HRMS schema for leave team approval.

Revision ID: 001_leave
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '001_leave'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'teams',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.String(200), nullable=False, unique=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        'team_memberships',
        sa.Column('team_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('teams.id'), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('profiles.id'), nullable=False),
        sa.Column('is_lead', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('team_id', 'user_id'),
    )
    op.create_index('ix_team_memberships_team_id', 'team_memberships', ['team_id'])
    op.create_index('ix_team_memberships_user_id', 'team_memberships', ['user_id'])

    op.add_column('leave_requests', sa.Column('team_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('leave_requests', sa.Column('duration_minutes', sa.Integer(), nullable=True))
    op.add_column('leave_requests', sa.Column('supporting_information', sa.Text(), nullable=True))
    op.create_index('ix_leave_requests_team_id', 'leave_requests', ['team_id'])

    op.execute(sa.text("""
        INSERT INTO teams (id, name)
        SELECT gen_random_uuid(), COALESCE(NULLIF(BTRIM(department), ''), 'Unassigned')
        FROM profiles
        GROUP BY COALESCE(NULLIF(BTRIM(department), ''), 'Unassigned')
    """))
    op.execute(sa.text("""
        INSERT INTO team_memberships (team_id, user_id, is_lead)
        SELECT teams.id, profiles.id, LOWER(profiles.role) = 'lead'
        FROM profiles
        JOIN teams ON teams.name = COALESCE(NULLIF(BTRIM(profiles.department), ''), 'Unassigned')
        ON CONFLICT (team_id, user_id) DO NOTHING
    """))
    op.execute(sa.text("""
        UPDATE leave_requests AS requests
        SET team_id = memberships.team_id
        FROM team_memberships AS memberships
        WHERE memberships.user_id = requests.user_id
          AND requests.team_id IS NULL
    """))

    # Existing duration_days is expressed in workdays; preserve it and expose
    # a minute value for the API (8 hours per workday). Timestamps are a fallback.
    op.execute(sa.text("""
        UPDATE leave_requests
        SET duration_minutes = CASE
            WHEN duration_days > 0 THEN GREATEST(1, ROUND(duration_days * 480)::integer)
            WHEN end_date > start_date THEN GREATEST(1, CEIL(EXTRACT(EPOCH FROM (end_date - start_date)) / 60)::integer)
            ELSE 1
        END
        WHERE duration_minutes IS NULL
    """))

    op.alter_column('leave_requests', 'team_id', nullable=False)
    op.alter_column('leave_requests', 'duration_minutes', nullable=False)
    op.create_foreign_key(
        'fk_leave_requests_team_id_teams', 'leave_requests', 'teams', ['team_id'], ['id']
    )
    op.execute('ALTER TABLE teams ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE team_memberships ENABLE ROW LEVEL SECURITY')


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve existing HRMS and leave data')
