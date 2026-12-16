-- Phase 4 Migration 008: Single-College Institutions & Admin-Controlled Student Roster
-- Non-destructive migration that introduces institutions & student_roster, links
-- profiles/notices/notifications, and backfills existing baseline SJCIT records.

CREATE TABLE IF NOT EXISTS public.institutions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL UNIQUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

DROP TRIGGER IF EXISTS trg_institutions_updated_at ON public.institutions;
CREATE TRIGGER trg_institutions_updated_at
    BEFORE UPDATE ON public.institutions
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

INSERT INTO public.institutions (id, name, code, is_active)
VALUES (
    '11111111-1111-4111-8111-111111111111',
    'SJC Institute of Technology',
    'SJCIT',
    TRUE
)
ON CONFLICT (code) DO UPDATE
SET name = EXCLUDED.name,
    is_active = TRUE;

CREATE TABLE IF NOT EXISTS public.student_roster (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    institution_id UUID NOT NULL REFERENCES public.institutions(id) ON DELETE RESTRICT,
    usn TEXT NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT,
    department TEXT,
    academic_year TEXT,
    semester TEXT,
    section TEXT,
    status TEXT NOT NULL DEFAULT 'enrolled'
        CHECK (status IN ('enrolled', 'suspended', 'removed')),
    enrolled_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_student_roster_institution_usn_unique
    ON public.student_roster (institution_id, lower(usn));

CREATE UNIQUE INDEX IF NOT EXISTS idx_student_roster_institution_email_unique
    ON public.student_roster (institution_id, lower(email));

CREATE INDEX IF NOT EXISTS idx_student_roster_institution_status
    ON public.student_roster (institution_id, status);

CREATE INDEX IF NOT EXISTS idx_student_roster_department
    ON public.student_roster (institution_id, department);

DROP TRIGGER IF EXISTS trg_student_roster_updated_at ON public.student_roster;
CREATE TRIGGER trg_student_roster_updated_at
    BEFORE UPDATE ON public.student_roster
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS institution_id UUID REFERENCES public.institutions(id) ON DELETE RESTRICT,
    ADD COLUMN IF NOT EXISTS roster_id UUID REFERENCES public.student_roster(id) ON DELETE SET NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_profiles_roster_id_unique
    ON public.profiles (roster_id)
    WHERE roster_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_profiles_institution_role_status
    ON public.profiles (institution_id, role, approval_status, is_active);

ALTER TABLE public.notices
    ADD COLUMN IF NOT EXISTS institution_id UUID REFERENCES public.institutions(id) ON DELETE RESTRICT;

CREATE INDEX IF NOT EXISTS idx_notices_institution_status_created
    ON public.notices (institution_id, status, created_at DESC);

ALTER TABLE public.notifications
    ADD COLUMN IF NOT EXISTS institution_id UUID REFERENCES public.institutions(id) ON DELETE RESTRICT;

CREATE INDEX IF NOT EXISTS idx_notifications_user_unread
    ON public.notifications (user_id, is_read, created_at DESC);

ALTER TABLE public.activity_logs
    ADD COLUMN IF NOT EXISTS institution_id UUID REFERENCES public.institutions(id) ON DELETE RESTRICT;

-- Non-destructive backfill of baseline SJCIT records and existing student roster link
DO $$
DECLARE
    v_inst_id UUID;
    v_admin_id UUID;
BEGIN
    SELECT id INTO v_inst_id
    FROM public.institutions
    WHERE lower(name) = lower('SJC Institute of Technology')
    LIMIT 1;

    SELECT id INTO v_admin_id
    FROM public.profiles
    WHERE role = 'admin' AND approval_status = 'approved' AND is_active = TRUE
    ORDER BY created_at ASC
    LIMIT 1;

    -- Backfill institution_id for existing SJCIT profiles without overwriting other values
    UPDATE public.profiles
    SET institution_id = v_inst_id
    WHERE institution_id IS NULL
      AND (
          lower(COALESCE(college_name, '')) = lower('SJC Institute of Technology')
          OR role = 'admin'
      );

    -- Ensure baseline or existing approved student accounts have a matching institutional roster entry
    INSERT INTO public.student_roster (
        institution_id,
        usn,
        full_name,
        email,
        phone,
        department,
        academic_year,
        semester,
        section,
        status,
        enrolled_by
    )
    SELECT
        v_inst_id,
        upper(btrim(p.student_id)),
        p.full_name,
        lower(btrim(p.email)),
        p.phone,
        p.department,
        p.academic_year,
        p.current_semester,
        p.section,
        CASE WHEN p.is_active THEN 'enrolled' ELSE 'suspended' END,
        v_admin_id
    FROM public.profiles p
    WHERE p.role = 'student'
      AND p.student_id IS NOT NULL
      AND btrim(p.student_id) <> ''
      AND p.institution_id = v_inst_id
    ON CONFLICT (institution_id, lower(usn)) DO UPDATE
    SET email = EXCLUDED.email,
        full_name = EXCLUDED.full_name;

    -- Link student profiles back to their roster rows
    UPDATE public.profiles p
    SET roster_id = r.id
    FROM public.student_roster r
    WHERE p.role = 'student'
      AND p.roster_id IS NULL
      AND p.institution_id = r.institution_id
      AND p.student_id IS NOT NULL
      AND lower(btrim(p.student_id)) = lower(btrim(r.usn));

    -- Backfill institution_id on existing notices, notifications, and activity_logs
    UPDATE public.notices
    SET institution_id = v_inst_id
    WHERE institution_id IS NULL;

    UPDATE public.notifications
    SET institution_id = v_inst_id
    WHERE institution_id IS NULL;

    UPDATE public.activity_logs
    SET institution_id = v_inst_id
    WHERE institution_id IS NULL;
END $$;

-- Update signup trigger so unverified/direct auth signups NEVER auto-grant college membership or admin role
CREATE OR REPLACE FUNCTION private.handle_new_auth_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_full_name TEXT;
    v_phone TEXT;
BEGIN
    v_full_name := COALESCE(
        NULLIF(btrim(NEW.raw_user_meta_data ->> 'full_name'), ''),
        split_part(COALESCE(NEW.email, 'Student'), '@', 1)
    );
    v_phone := NULLIF(btrim(NEW.raw_user_meta_data ->> 'phone'), '');

    INSERT INTO public.profiles (
        id,
        full_name,
        email,
        role,
        approval_status,
        is_active,
        must_change_password,
        phone,
        college_name,
        institution_id,
        roster_id
    )
    VALUES (
        NEW.id,
        left(v_full_name, 120),
        lower(COALESCE(NEW.email, '')),
        'student',
        'pending',
        FALSE,
        FALSE,
        v_phone,
        NULL,
        NULL,
        NULL
    )
    ON CONFLICT (id) DO NOTHING;

    RETURN NEW;
END;
$$;
