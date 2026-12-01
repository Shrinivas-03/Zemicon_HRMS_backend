-- ========================================================
-- Zemicon HRMS: Core Database Schema for Supabase PostgreSQL
-- Based on Final Project Requirements (Sections 2, 5, 10, 11)
-- ========================================================

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1. PROFILES TABLE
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

-- 2. TASKS TABLE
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

-- 3. TASK LINKS TABLE
CREATE TABLE IF NOT EXISTS public.task_links (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_id UUID NOT NULL REFERENCES public.tasks(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- 4. TASK UPDATES / ACTIVITY LOG TABLE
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

-- Enable Row Level Security (RLS)
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.task_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.task_updates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.task_assignees ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_update_reminder_deliveries ENABLE ROW LEVEL SECURITY;

-- Allow anon key access for API client
CREATE POLICY "Allow anon read profiles" ON public.profiles FOR SELECT USING (true);
CREATE POLICY "Allow anon insert profiles" ON public.profiles FOR INSERT WITH CHECK (true);
CREATE POLICY "Allow anon update profiles" ON public.profiles FOR UPDATE USING (true);

-- Task records are served only through the authenticated FastAPI layer.
-- Keep no client policies on tasks, links, updates, or assignee membership.
DO $$
DECLARE policy_name text;
    tbl text;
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

-- Insert initial bootstrap Admin account (Section 2.2: CLI bootstrap admin)
INSERT INTO public.profiles (name, email, role, department, is_active)
VALUES ('Initial Admin', 'admin@zemicon.com', 'admin', 'Leadership', true)
ON CONFLICT (email) DO NOTHING;

