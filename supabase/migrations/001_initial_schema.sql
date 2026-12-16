-- =============================================================================
-- NoticeLens – Supabase Migration 001: Initial UUID Schema, Constraints & Triggers
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Private schema for internal RLS security-definer helpers (never exposed via PostgREST)
CREATE SCHEMA IF NOT EXISTS private;
REVOKE ALL ON SCHEMA private FROM PUBLIC;

-- -----------------------------------------------------------------------------
-- 1. Timestamp trigger helper
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    NEW.updated_at = timezone('utc', now());
    RETURN NEW;
END;
$$;

-- -----------------------------------------------------------------------------
-- 2. Table: public.profiles (linked 1:1 to auth.users)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    full_name VARCHAR(120) NOT NULL,
    email VARCHAR(150) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'student'
        CONSTRAINT chk_profiles_role CHECK (role IN ('admin', 'student')),
    approval_status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CONSTRAINT chk_profiles_approval_status CHECK (approval_status IN ('pending', 'approved', 'rejected')),
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
    student_id VARCHAR(50),
    college_name VARCHAR(150) DEFAULT 'SJC Institute of Technology',
    department VARCHAR(100),
    academic_year VARCHAR(50),
    phone VARCHAR(30),
    designation VARCHAR(100),
    avatar_path VARCHAR(255),
    section VARCHAR(20),
    current_semester VARCHAR(50),
    interests TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    in_app_alerts_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    email_notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    theme_preference VARCHAR(20) NOT NULL DEFAULT 'light'
        CONSTRAINT chk_profiles_theme CHECK (theme_preference IN ('light', 'dark')),
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_profiles_email UNIQUE (email)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_profiles_student_id_lower
    ON public.profiles (lower(student_id))
    WHERE student_id IS NOT NULL AND btrim(student_id) <> '';

CREATE UNIQUE INDEX IF NOT EXISTS uq_profiles_phone_clean
    ON public.profiles (phone)
    WHERE phone IS NOT NULL AND btrim(phone) <> '';

CREATE INDEX IF NOT EXISTS idx_profiles_role ON public.profiles (role);
CREATE INDEX IF NOT EXISTS idx_profiles_approval_active ON public.profiles (approval_status, is_active);
CREATE INDEX IF NOT EXISTS idx_profiles_department ON public.profiles (department);

DROP TRIGGER IF EXISTS trg_profiles_updated_at ON public.profiles;
CREATE TRIGGER trg_profiles_updated_at
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 3. Table: public.categories
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    category_name VARCHAR(100) NOT NULL,
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_categories_name UNIQUE (category_name)
);

-- -----------------------------------------------------------------------------
-- 4. Table: public.notices
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.notices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title VARCHAR(255) NOT NULL,
    description TEXT,
    extracted_text TEXT,
    event_date TIMESTAMPTZ,
    deadline TIMESTAMPTZ,
    venue VARCHAR(255),
    department VARCHAR(100),
    eligibility VARCHAR(255),
    category_id UUID REFERENCES public.categories(id) ON DELETE SET NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'draft'
        CONSTRAINT chk_notices_status CHECK (status IN ('draft', 'published', 'archived')),
    uploaded_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_notices_status_created ON public.notices (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notices_category_id ON public.notices (category_id);
CREATE INDEX IF NOT EXISTS idx_notices_department ON public.notices (department);
CREATE INDEX IF NOT EXISTS idx_notices_event_date ON public.notices (event_date);
CREATE INDEX IF NOT EXISTS idx_notices_deadline ON public.notices (deadline);
CREATE INDEX IF NOT EXISTS idx_notices_uploaded_by ON public.notices (uploaded_by);

DROP TRIGGER IF EXISTS trg_notices_updated_at ON public.notices;
CREATE TRIGGER trg_notices_updated_at
    BEFORE UPDATE ON public.notices
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 5. Table: public.notice_documents
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.notice_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    notice_id UUID NOT NULL REFERENCES public.notices(id) ON DELETE CASCADE,
    bucket_name VARCHAR(100) NOT NULL DEFAULT 'notice-documents',
    storage_path VARCHAR(512) NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    stored_filename VARCHAR(255) NOT NULL,
    file_type VARCHAR(50) NOT NULL,
    mime_type VARCHAR(100) NOT NULL,
    file_size_bytes BIGINT NOT NULL
        CONSTRAINT chk_notice_documents_size CHECK (file_size_bytes > 0 AND file_size_bytes <= 16777216),
    uploaded_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_notice_documents_storage_path UNIQUE (storage_path)
);

CREATE INDEX IF NOT EXISTS idx_notice_documents_notice_id ON public.notice_documents (notice_id);
CREATE INDEX IF NOT EXISTS idx_notice_documents_stored_filename ON public.notice_documents (stored_filename);
CREATE INDEX IF NOT EXISTS idx_notice_documents_uploaded_by ON public.notice_documents (uploaded_by);

-- -----------------------------------------------------------------------------
-- 6. Table: public.saved_notices
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.saved_notices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    notice_id UUID NOT NULL REFERENCES public.notices(id) ON DELETE CASCADE,
    saved_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_saved_notices_user_notice UNIQUE (user_id, notice_id)
);

CREATE INDEX IF NOT EXISTS idx_saved_notices_user_id ON public.saved_notices (user_id);
CREATE INDEX IF NOT EXISTS idx_saved_notices_notice_id ON public.saved_notices (notice_id);

-- -----------------------------------------------------------------------------
-- 7. Table: public.reminder_settings
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.reminder_settings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    notice_id UUID NOT NULL REFERENCES public.notices(id) ON DELETE CASCADE,
    reminder_date TIMESTAMPTZ NOT NULL,
    reminder_type VARCHAR(50) NOT NULL DEFAULT 'email'
        CONSTRAINT chk_reminder_type CHECK (reminder_type IN ('email', 'in_app')),
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_notified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_reminder_user_notice UNIQUE (user_id, notice_id)
);

CREATE INDEX IF NOT EXISTS idx_reminder_settings_user_date ON public.reminder_settings (user_id, reminder_date);
CREATE INDEX IF NOT EXISTS idx_reminder_settings_notice_id ON public.reminder_settings (notice_id);

DROP TRIGGER IF EXISTS trg_reminder_settings_updated_at ON public.reminder_settings;
CREATE TRIGGER trg_reminder_settings_updated_at
    BEFORE UPDATE ON public.reminder_settings
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 8. Table: public.notifications
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    notice_id UUID REFERENCES public.notices(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    notification_type VARCHAR(50) NOT NULL DEFAULT 'deadline'
        CONSTRAINT chk_notification_type CHECK (notification_type IN ('deadline', 'event', 'system')),
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_notifications_user_unread_created
    ON public.notifications (user_id, is_read, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_notice_id ON public.notifications (notice_id);

-- -----------------------------------------------------------------------------
-- 9. Table: public.activity_logs
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.activity_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    actor_role VARCHAR(20),
    action VARCHAR(100) NOT NULL,
    entity_type VARCHAR(60) NOT NULL,
    entity_id UUID,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_address VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_actor_created ON public.activity_logs (actor_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_logs_entity ON public.activity_logs (entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_activity_logs_created_at ON public.activity_logs (created_at DESC);

-- -----------------------------------------------------------------------------
-- 10. Auth Signup Sync Trigger (Always defaults role to 'student')
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_full_name TEXT;
    v_phone TEXT;
    v_college TEXT;
BEGIN
    v_full_name := COALESCE(
        NULLIF(btrim(NEW.raw_user_meta_data ->> 'full_name'), ''),
        split_part(COALESCE(NEW.email, 'Student'), '@', 1)
    );
    v_phone := NULLIF(btrim(NEW.raw_user_meta_data ->> 'phone'), '');
    v_college := COALESCE(
        NULLIF(btrim(NEW.raw_user_meta_data ->> 'college_name'), ''),
        'SJC Institute of Technology'
    );

    INSERT INTO public.profiles (
        id,
        full_name,
        email,
        role,
        approval_status,
        is_active,
        must_change_password,
        phone,
        college_name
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
        left(v_college, 150)
    )
    ON CONFLICT (id) DO NOTHING;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_auth_user();
