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

-- 1a. LEAVE NOTICE POLICIES
CREATE TABLE IF NOT EXISTS public.leave_policies (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    request_type TEXT UNIQUE NOT NULL,
    advance_notice_hours INTEGER NOT NULL DEFAULT 0,
    requires_approval BOOLEAN DEFAULT TRUE,
    annual_allowance INTEGER,
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

INSERT INTO public.leave_policies
    (id, request_type, advance_notice_hours, requires_approval, description)
SELECT uuid_generate_v4(), seed.request_type, seed.advance_notice_hours,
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
    FROM public.leave_policies existing
    WHERE LOWER(existing.request_type) = LOWER(seed.request_type)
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

-- Allow anon key access for API client
CREATE POLICY "Allow anon read profiles" ON public.profiles FOR SELECT USING (true);
CREATE POLICY "Allow anon insert profiles" ON public.profiles FOR INSERT WITH CHECK (true);
CREATE POLICY "Allow anon update profiles" ON public.profiles FOR UPDATE USING (true);

CREATE POLICY "Allow anon read tasks" ON public.tasks FOR SELECT USING (true);
CREATE POLICY "Allow anon insert tasks" ON public.tasks FOR INSERT WITH CHECK (true);
CREATE POLICY "Allow anon update tasks" ON public.tasks FOR UPDATE USING (true);
CREATE POLICY "Allow anon delete tasks" ON public.tasks FOR DELETE USING (true);

CREATE POLICY "Allow anon read task_links" ON public.task_links FOR SELECT USING (true);
CREATE POLICY "Allow anon insert task_links" ON public.task_links FOR INSERT WITH CHECK (true);
CREATE POLICY "Allow anon delete task_links" ON public.task_links FOR DELETE USING (true);

CREATE POLICY "Allow anon read task_updates" ON public.task_updates FOR SELECT USING (true);
CREATE POLICY "Allow anon insert task_updates" ON public.task_updates FOR INSERT WITH CHECK (true);
