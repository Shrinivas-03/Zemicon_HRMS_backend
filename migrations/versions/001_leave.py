"""Create leave management tables.

Revision ID: 001_leave
"""
from alembic import op

revision = "001_leave"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE TABLE profiles (\n\tid UUID NOT NULL, \n\temployee_code VARCHAR(100) NOT NULL, \n\tfull_name VARCHAR(200) NOT NULL, \n\temail VARCHAR(320) NOT NULL, \n\tis_active BOOLEAN DEFAULT 'true' NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (employee_code), \n\tUNIQUE (email)\n)")
    op.execute("CREATE TABLE roles (\n\tid SERIAL NOT NULL, \n\tname VARCHAR(20) NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT ck_role_name CHECK (name IN ('Admin','Lead','Employee')), \n\tUNIQUE (name)\n)")
    op.execute('CREATE TABLE teams (\n\tid UUID NOT NULL, \n\tname VARCHAR(200) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (name)\n)')
    op.execute('CREATE TABLE audit_logs (\n\tid UUID NOT NULL, \n\tactor_id UUID NOT NULL, \n\taction VARCHAR(100) NOT NULL, \n\trecord_type VARCHAR(100) NOT NULL, \n\trecord_id UUID NOT NULL, \n\tdetails JSON NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(actor_id) REFERENCES profiles (id)\n)')
    op.execute('CREATE INDEX ix_audit_logs_record_id ON audit_logs (record_id)')
    op.execute("CREATE TABLE leave_policies (\n\tid UUID NOT NULL, \n\tleave_type VARCHAR(20) NOT NULL, \n\tminimum_notice_minutes INTEGER NOT NULL, \n\tis_active BOOLEAN DEFAULT 'true' NOT NULL, \n\teffective_from DATE DEFAULT CURRENT_DATE NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_by UUID, \n\tPRIMARY KEY (id), \n\tCONSTRAINT ck_policy_notice CHECK (minimum_notice_minutes >= 0), \n\tCONSTRAINT ck_policy_type CHECK (leave_type IN ('casual','sick','emergency','wfh','half_day')), \n\tUNIQUE (leave_type), \n\tFOREIGN KEY(updated_by) REFERENCES profiles (id)\n)")
    op.execute("CREATE TABLE team_memberships (\n\tid UUID NOT NULL, \n\tteam_id UUID NOT NULL, \n\tuser_id UUID NOT NULL, \n\tis_lead BOOLEAN DEFAULT 'false' NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (team_id, user_id), \n\tFOREIGN KEY(team_id) REFERENCES teams (id), \n\tFOREIGN KEY(user_id) REFERENCES profiles (id)\n)")
    op.execute('CREATE INDEX ix_team_memberships_team_id ON team_memberships (team_id)')
    op.execute('CREATE INDEX ix_team_memberships_user_id ON team_memberships (user_id)')
    op.execute('CREATE TABLE user_roles (\n\tuser_id UUID NOT NULL, \n\trole_id INTEGER NOT NULL, \n\tPRIMARY KEY (user_id, role_id), \n\tFOREIGN KEY(user_id) REFERENCES profiles (id), \n\tFOREIGN KEY(role_id) REFERENCES roles (id)\n)')
    op.execute("CREATE TABLE leave_requests (\n\tid UUID NOT NULL, \n\temployee_id UUID NOT NULL, \n\tteam_id UUID NOT NULL, \n\tleave_type VARCHAR(20) NOT NULL, \n\tstart_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tend_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tduration_minutes INTEGER NOT NULL, \n\treason TEXT NOT NULL, \n\tsupporting_information TEXT, \n\tstatus VARCHAR(20) DEFAULT 'pending' NOT NULL, \n\tapproved_by UUID, \n\tdecision_reason TEXT, \n\tdecided_at TIMESTAMP WITH TIME ZONE, \n\tnotice_minutes_at_submission INTEGER NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT ck_leave_status CHECK (status IN ('pending','approved','rejected')), \n\tCONSTRAINT ck_leave_dates CHECK (end_at > start_at), \n\tCONSTRAINT ck_leave_duration CHECK (duration_minutes > 0), \n\tCONSTRAINT ck_leave_notice CHECK (notice_minutes_at_submission >= 0), \n\tFOREIGN KEY(employee_id) REFERENCES profiles (id), \n\tFOREIGN KEY(team_id) REFERENCES teams (id), \n\tFOREIGN KEY(leave_type) REFERENCES leave_policies (leave_type), \n\tFOREIGN KEY(approved_by) REFERENCES profiles (id)\n)")
    op.execute('CREATE INDEX ix_leave_requests_employee_id ON leave_requests (employee_id)')
    op.execute('CREATE INDEX ix_leave_requests_end_at ON leave_requests (end_at)')
    op.execute('CREATE INDEX ix_leave_requests_leave_type ON leave_requests (leave_type)')
    op.execute('CREATE INDEX ix_leave_requests_start_at ON leave_requests (start_at)')
    op.execute('CREATE INDEX ix_leave_requests_status ON leave_requests (status)')
    op.execute('CREATE INDEX ix_leave_requests_team_id ON leave_requests (team_id)')
    op.execute("INSERT INTO roles (id, name) VALUES (1, 'Admin'), (2, 'Lead'), (3, 'Employee')")
    op.execute("INSERT INTO leave_policies (id, leave_type, minimum_notice_minutes, is_active) VALUES ('00000000-0000-4000-8000-000000000001', 'casual', 1440, true), ('00000000-0000-4000-8000-000000000002', 'sick', 0, true), ('00000000-0000-4000-8000-000000000003', 'emergency', 0, true), ('00000000-0000-4000-8000-000000000004', 'wfh', 120, true), ('00000000-0000-4000-8000-000000000005', 'half_day', 120, true)")

    op.execute("SELECT setval(pg_get_serial_sequence('roles', 'id'), (SELECT max(id) FROM roles))")
    op.execute("ALTER TABLE profiles ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE roles ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_roles ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE teams ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE team_memberships ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE leave_policies ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE leave_requests ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY")


def downgrade():
    raise RuntimeError("Downgrade is disabled to preserve leave history")
