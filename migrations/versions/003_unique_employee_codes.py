"""Prevent case-insensitive duplicate employee codes in profiles/invitations."""
from alembic import op
import sqlalchemy as sa

revision = '003_unique_employee_codes'
down_revision = '002_auth_access_management'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(sa.text(
        "CREATE UNIQUE INDEX uq_profiles_employee_code_lower "
        "ON profiles (lower(btrim(employee_code))) WHERE employee_code IS NOT NULL"
    ))
    op.execute(sa.text(
        "CREATE UNIQUE INDEX uq_invitations_pending_employee_code_lower "
        "ON invitations (lower(btrim(employee_code))) "
        "WHERE employee_code IS NOT NULL AND status = 'Pending'"
    ))


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve existing HRMS data')
