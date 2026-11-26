"""Ensure configurable leave notice policies exist.

Revision ID: 005_leave_policy_setup
Revises: 004_local_user_auth
"""
from alembic import op


revision = '005_leave_policy_setup'
down_revision = '004_local_user_auth'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS leave_policies (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            request_type TEXT NOT NULL UNIQUE,
            advance_notice_hours INTEGER NOT NULL DEFAULT 0,
            requires_approval BOOLEAN DEFAULT TRUE,
            annual_allowance INTEGER,
            description TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
    """)
    # Install any missing leave types without replacing policies already set by
    # an administrator. A case-insensitive match avoids duplicate labels such
    # as "Casual Leave" and "Casual leave" in an existing installation.
    op.execute("""
        INSERT INTO leave_policies
            (id, request_type, advance_notice_hours, requires_approval, description)
        SELECT gen_random_uuid(), seed.request_type, seed.advance_notice_hours,
               TRUE, seed.description
        FROM (VALUES
            ('Casual leave', 24, 'Requires at least 24 hours of advance notice.'),
            ('Sick leave', 0, 'May be requested immediately.'),
            ('Emergency leave', 0, 'May be requested immediately.'),
            ('Work from home', 2, 'Requires at least 2 hours of advance notice.'),
            ('Half-day leave', 2, 'Requires at least 2 hours of advance notice.')
        ) AS seed(request_type, advance_notice_hours, description)
        WHERE NOT EXISTS (
            SELECT 1
            FROM leave_policies existing
            WHERE LOWER(existing.request_type) = LOWER(seed.request_type)
        )
    """)


def downgrade():
    raise RuntimeError('Downgrade is disabled to preserve existing leave policies')
