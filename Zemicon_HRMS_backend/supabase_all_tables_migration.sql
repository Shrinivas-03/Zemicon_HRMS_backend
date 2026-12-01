-- ==============================================================================
-- Zemicon HRMS: Complete System Database Schema for Supabase PostgreSQL
-- Enforces all core data entities defined in Section 10 of read_me.md:
--   1. profiles, roles, user_roles
--   2. invitations, audit_logs
--   3. leave_policies, leave_requests
--   4. attendance_entries, attendance_daily_summaries
--   5. tasks, task_updates, task_links
--   6. meetings, meeting_attendees, meeting_agenda_items, action_points
--   7. notifications, job_runs
-- ==============================================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ------------------------------------------------------------------------------
-- 1. USERS, ROLES & ACCESS CONTROL
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'lead', 'employee')) DEFAULT 'employee',
    department TEXT DEFAULT 'Engineering',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.roles (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name TEXT UNIQUE NOT NULL CHECK (name IN ('admin', 'lead', 'employee')),
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.user_roles (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    role_id UUID NOT NULL REFERENCES public.roles(id) ON DELETE CASCADE,
    assigned_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (user_id, role_id)
);

-- Seed standard roles
INSERT INTO public.roles (name, description) VALUES
    ('admin', 'System-wide access, manage users, assign roles, configure leave rules and view audit logs.'),
    ('lead', 'Approve/reject team leave, monitor attendance, invite employees, create tasks.'),
    ('employee', 'Record attendance, request leave/WFH, manage tasks and view permitted meetings.')
ON CONFLICT (name) DO NOTHING;

-- ------------------------------------------------------------------------------
-- 2. INVITATIONS & AUDIT LOGS
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.invitations (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'lead', 'employee')) DEFAULT 'employee',
    department TEXT DEFAULT 'Engineering',
    invited_by UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    token TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Pending', 'Accepted', 'Expired', 'Revoked')) DEFAULT 'Pending',
    expires_at TIMESTAMPTZ NOT NULL,
    accepted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.audit_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    action TEXT NOT NULL, -- e.g. "USER_INVITED", "ROLE_CHANGED", "ACCOUNT_DEACTIVATED", "LEAVE_POLICY_UPDATED"
    entity_name TEXT NOT NULL,
    entity_id TEXT,
    details JSONB DEFAULT '{}'::jsonb,
    ip_address TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- ------------------------------------------------------------------------------
-- 3. LEAVE & WORK FROM HOME MANAGEMENT
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.leave_policies (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    request_type TEXT UNIQUE NOT NULL CHECK (request_type IN ('Casual leave', 'Work from home', 'Half-day leave', 'Sick leave', 'Emergency leave')),
    advance_notice_hours INT NOT NULL DEFAULT 0,
    requires_approval BOOLEAN DEFAULT TRUE,
    annual_allowance INT DEFAULT 12,
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Seed default leave policies from Section 3
INSERT INTO public.leave_policies (request_type, advance_notice_hours, annual_allowance, description) VALUES
    ('Casual leave', 24, 12, 'Advance notice of at least 24 hours required.'),
    ('Work from home', 6, 24, 'Advance notice of at least 6 hours required.'),
    ('Half-day leave', 6, 12, 'Advance notice of at least 6 hours required.'),
    ('Sick leave', 0, 10, 'May be requested immediately with zero advance notice.'),
    ('Emergency leave', 0, 5, 'May be requested immediately with zero advance notice.')
ON CONFLICT (request_type) DO NOTHING;

CREATE TABLE IF NOT EXISTS public.leave_requests (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    request_type TEXT NOT NULL REFERENCES public.leave_policies(request_type),
    start_date TIMESTAMPTZ NOT NULL,
    end_date TIMESTAMPTZ NOT NULL,
    duration_days NUMERIC(4, 1) NOT NULL,
    reason TEXT NOT NULL,
    policy_notice_hours_at_submission INT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Pending', 'Approved', 'Rejected', 'Cancelled')) DEFAULT 'Pending',
    approver_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    decision_reason TEXT,
    decision_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- ------------------------------------------------------------------------------
-- 4. ATTENDANCE & ANALYTICS
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.attendance_entries (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    date DATE NOT NULL,
    entry_time TIMESTAMPTZ NOT NULL,
    exit_time TIMESTAMPTZ,
    working_hours NUMERIC(4, 2),
    timezone TEXT DEFAULT 'UTC',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (user_id, date)
);

CREATE TABLE IF NOT EXISTS public.attendance_daily_summaries (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    date DATE NOT NULL,
    total_hours NUMERIC(4, 2) NOT NULL DEFAULT 0,
    is_short_hours BOOLEAN DEFAULT FALSE, -- < 9 working hours
    consecutive_short_days_count INT DEFAULT 0,
    leave_status TEXT,
    finalized_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (user_id, date)
);

-- ------------------------------------------------------------------------------
-- 5. TASK MANAGEMENT
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.tasks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    assigned_by_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    assigned_by_name TEXT NOT NULL,
    assigned_to_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    assigned_to_name TEXT NOT NULL,
    priority TEXT NOT NULL CHECK (priority IN ('Low', 'Medium', 'High', 'Urgent')) DEFAULT 'Medium',
    status TEXT NOT NULL CHECK (status IN ('New', 'In Progress', 'Blocked', 'Done')) DEFAULT 'New',
    start_date DATE,
    due_date DATE,
    is_hidden BOOLEAN DEFAULT FALSE,
    blocker_reason TEXT,
    completion_note TEXT,
    completion_result TEXT,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.task_assignees (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_id UUID NOT NULL REFERENCES public.tasks(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_task_assignees_task_user UNIQUE (task_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_task_assignees_user_id ON public.task_assignees(user_id);

CREATE TABLE IF NOT EXISTS public.daily_update_reminder_deliveries (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    work_date DATE NOT NULL,
    status TEXT NOT NULL DEFAULT 'claimed',
    failure_reason TEXT,
    claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    CONSTRAINT uq_daily_update_reminders_user_date UNIQUE (user_id, work_date)
);

CREATE TABLE IF NOT EXISTS public.task_links (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_id UUID NOT NULL REFERENCES public.tasks(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.task_updates (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_id UUID NOT NULL REFERENCES public.tasks(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    user_name TEXT NOT NULL,
    update_type TEXT NOT NULL CHECK (update_type IN ('COMMENT', 'STATUS_CHANGE', 'BLOCKER')),
    comment TEXT,
    old_status TEXT,
    new_status TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- ------------------------------------------------------------------------------
-- 6. MINUTES OF MEETING (MoM) & ACTION POINTS
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.meetings (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    title TEXT NOT NULL,
    department TEXT,
    date DATE NOT NULL,
    start_time TIMESTAMPTZ NOT NULL,
    end_time TIMESTAMPTZ NOT NULL,
    location_or_url TEXT,
    organizer_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    objective TEXT,
    is_hidden BOOLEAN DEFAULT FALSE,
    status TEXT NOT NULL CHECK (status IN ('Draft', 'Published')) DEFAULT 'Draft',
    created_by UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.meeting_attendees (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    meeting_id UUID NOT NULL REFERENCES public.meetings(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    attendance_status TEXT NOT NULL CHECK (attendance_status IN ('Present', 'Absent', 'Excused')) DEFAULT 'Present',
    UNIQUE (meeting_id, user_id)
);

CREATE TABLE IF NOT EXISTS public.meeting_agenda_items (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    meeting_id UUID NOT NULL REFERENCES public.meetings(id) ON DELETE CASCADE,
    agenda_title TEXT NOT NULL,
    discussion_notes TEXT,
    decisions_made TEXT,
    open_questions TEXT,
    order_index INT DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.action_points (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    meeting_id UUID NOT NULL REFERENCES public.meetings(id) ON DELETE CASCADE,
    agenda_item_id UUID REFERENCES public.meeting_agenda_items(id) ON DELETE SET NULL,
    action_point TEXT NOT NULL,
    expected_outcome TEXT,
    priority TEXT NOT NULL CHECK (priority IN ('Low', 'Medium', 'High', 'Urgent')) DEFAULT 'Medium',
    reference_link TEXT,
    created_task_id UUID REFERENCES public.tasks(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- ------------------------------------------------------------------------------
-- 7. NOTIFICATIONS & BACKGROUND JOB RUNS
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.notifications (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL, -- "LEAVE_STATUS", "TASK_ASSIGNED", "DEADLINE_APPROACHING", "SHORT_HOURS_ALERT"
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    link_url TEXT,
    is_read BOOLEAN DEFAULT FALSE,
    email_sent BOOLEAN DEFAULT FALSE,
    email_error TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.job_runs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    job_name TEXT NOT NULL, -- e.g. "attendance_finalization", "deadline_reminder_scan"
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'SUCCESS', 'FAILED')),
    items_processed INT DEFAULT 0,
    details JSONB DEFAULT '{}'::jsonb,
    error_message TEXT,
    started_at TIMESTAMPTZ DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);

-- ------------------------------------------------------------------------------
-- 8. ROW LEVEL SECURITY & PUBLIC PERMISSIONS
-- ------------------------------------------------------------------------------
DO $$
DECLARE
    tbl text;
    tbls text[] := ARRAY[
        'profiles', 'roles', 'user_roles', 'invitations', 'audit_logs',
        'leave_policies', 'leave_requests', 'attendance_daily_summaries',
        'meetings', 'meeting_attendees', 'meeting_agenda_items', 'action_points',
        'notifications', 'job_runs'
    ];
BEGIN
    FOREACH tbl IN ARRAY tbls LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I;', 'Allow all on ' || tbl, tbl);
        EXECUTE format('CREATE POLICY %I ON public.%I FOR ALL USING (true) WITH CHECK (true);', 'Allow all on ' || tbl, tbl);
    END LOOP;
END $$;

GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT ALL ON ALL TABLES IN SCHEMA public TO anon, authenticated, service_role;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO anon, authenticated, service_role;
GRANT ALL ON ALL ROUTINES IN SCHEMA public TO anon, authenticated, service_role;

ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON ROUTINES TO anon, authenticated, service_role;

-- Attendance includes precise employee locations and is backend-only. Keep
-- this cleanup after the global grants above so rerunning this bootstrap does
-- not leave the table accessible through the Supabase Data API.
ALTER TABLE public.attendance_entries ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE
    policy_name text;
BEGIN
    FOR policy_name IN
        SELECT policyname
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'attendance_entries'
    LOOP
        EXECUTE format(
            'DROP POLICY IF EXISTS %I ON public.attendance_entries',
            policy_name
        );
    END LOOP;
END $$;

REVOKE ALL PRIVILEGES ON TABLE public.attendance_entries FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.attendance_entries FROM anon, authenticated;

-- Task data is served only through the authenticated FastAPI layer. This must
-- follow the global grants above so rerunning this bootstrap stays restrictive.
ALTER TABLE public.tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.task_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.task_updates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.task_assignees ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_update_reminder_deliveries ENABLE ROW LEVEL SECURITY;
DO $$
DECLARE
    tbl text;
    policy_name text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['tasks', 'task_links', 'task_updates', 'task_assignees', 'daily_update_reminder_deliveries'] LOOP
        FOR policy_name IN
            SELECT policyname FROM pg_policies
            WHERE schemaname = 'public' AND tablename = tbl
        LOOP
            EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', policy_name, tbl);
        END LOOP;
        EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM PUBLIC', tbl);
        EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM anon, authenticated', tbl);
    END LOOP;
END $$;
