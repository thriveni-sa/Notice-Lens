-- =============================================================================
-- NoticeLens – Supabase Migration 002: Row Level Security (RLS) & Access Policies
-- =============================================================================

-- Ensure PostgREST / Data API roles have schema & table privileges (RLS enforces row access)
GRANT USAGE ON SCHEMA public TO anon, authenticated;
GRANT USAGE ON SCHEMA private TO authenticated;

GRANT SELECT ON public.categories TO anon, authenticated;
GRANT SELECT ON public.notices TO anon, authenticated;

GRANT SELECT, UPDATE ON public.profiles TO authenticated;
GRANT INSERT, UPDATE, DELETE ON public.categories TO authenticated;
GRANT INSERT, UPDATE, DELETE ON public.notices TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.notice_documents TO authenticated;
GRANT SELECT, INSERT, DELETE ON public.saved_notices TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.reminder_settings TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.notifications TO authenticated;
GRANT SELECT, INSERT ON public.activity_logs TO authenticated;

-- -----------------------------------------------------------------------------
-- Internal RLS Helper Functions (placed in unexposed `private` schema)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION private.is_approved_admin()
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.profiles p
        WHERE p.id = (SELECT auth.uid())
          AND p.role = 'admin'
          AND p.approval_status = 'approved'
          AND p.is_active = TRUE
    );
$$;

CREATE OR REPLACE FUNCTION private.is_active_approved_user()
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.profiles p
        WHERE p.id = (SELECT auth.uid())
          AND p.approval_status = 'approved'
          AND p.is_active = TRUE
    );
$$;

REVOKE ALL ON FUNCTION private.is_approved_admin() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION private.is_approved_admin() TO authenticated, service_role;

REVOKE ALL ON FUNCTION private.is_active_approved_user() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION private.is_active_approved_user() TO authenticated, service_role;

-- Prevent non-admin authenticated/anon callers from mutating role, approval_status, is_active, or email
CREATE OR REPLACE FUNCTION public.protect_profile_privilege_columns()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF current_user IN ('anon', 'authenticated') AND NOT (SELECT private.is_approved_admin()) THEN
        IF NEW.role IS DISTINCT FROM OLD.role
           OR NEW.approval_status IS DISTINCT FROM OLD.approval_status
           OR NEW.is_active IS DISTINCT FROM OLD.is_active
           OR NEW.must_change_password IS DISTINCT FROM OLD.must_change_password
           OR NEW.email IS DISTINCT FROM OLD.email THEN
            RAISE EXCEPTION 'Insufficient privileges to modify protected profile attributes'
                USING ERRCODE = '42501';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_profiles_protect_privileges ON public.profiles;
CREATE TRIGGER trg_profiles_protect_privileges
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.protect_profile_privilege_columns();

-- -----------------------------------------------------------------------------
-- Enable Row Level Security on all public tables
-- -----------------------------------------------------------------------------
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notices ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.saved_notices ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.reminder_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.activity_logs ENABLE ROW LEVEL SECURITY;

-- -----------------------------------------------------------------------------
-- Policies: public.profiles
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "profiles_select_own_or_admin" ON public.profiles;
CREATE POLICY "profiles_select_own_or_admin"
    ON public.profiles
    FOR SELECT
    TO authenticated
    USING (
        (SELECT auth.uid()) = id
        OR (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "profiles_update_own_or_admin" ON public.profiles;
CREATE POLICY "profiles_update_own_or_admin"
    ON public.profiles
    FOR UPDATE
    TO authenticated
    USING (
        (
            (SELECT auth.uid()) = id
            AND (SELECT private.is_active_approved_user())
        )
        OR (SELECT private.is_approved_admin())
    )
    WITH CHECK (
        (
            (SELECT auth.uid()) = id
            AND (SELECT private.is_active_approved_user())
        )
        OR (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "profiles_admin_insert" ON public.profiles;
CREATE POLICY "profiles_admin_insert"
    ON public.profiles
    FOR INSERT
    TO authenticated
    WITH CHECK ((SELECT private.is_approved_admin()));

DROP POLICY IF EXISTS "profiles_admin_delete" ON public.profiles;
CREATE POLICY "profiles_admin_delete"
    ON public.profiles
    FOR DELETE
    TO authenticated
    USING ((SELECT private.is_approved_admin()));

-- -----------------------------------------------------------------------------
-- Policies: public.categories
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "categories_select_all" ON public.categories;
CREATE POLICY "categories_select_all"
    ON public.categories
    FOR SELECT
    TO anon, authenticated
    USING (TRUE);

DROP POLICY IF EXISTS "categories_admin_insert" ON public.categories;
CREATE POLICY "categories_admin_insert"
    ON public.categories
    FOR INSERT
    TO authenticated
    WITH CHECK ((SELECT private.is_approved_admin()));

DROP POLICY IF EXISTS "categories_admin_update" ON public.categories;
CREATE POLICY "categories_admin_update"
    ON public.categories
    FOR UPDATE
    TO authenticated
    USING ((SELECT private.is_approved_admin()))
    WITH CHECK ((SELECT private.is_approved_admin()));

DROP POLICY IF EXISTS "categories_admin_delete" ON public.categories;
CREATE POLICY "categories_admin_delete"
    ON public.categories
    FOR DELETE
    TO authenticated
    USING ((SELECT private.is_approved_admin()));

-- -----------------------------------------------------------------------------
-- Policies: public.notices
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "notices_select_published_or_admin" ON public.notices;
CREATE POLICY "notices_select_published_or_admin"
    ON public.notices
    FOR SELECT
    TO anon, authenticated
    USING (
        status = 'published'
        OR (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "notices_admin_insert" ON public.notices;
CREATE POLICY "notices_admin_insert"
    ON public.notices
    FOR INSERT
    TO authenticated
    WITH CHECK ((SELECT private.is_approved_admin()));

DROP POLICY IF EXISTS "notices_admin_update" ON public.notices;
CREATE POLICY "notices_admin_update"
    ON public.notices
    FOR UPDATE
    TO authenticated
    USING ((SELECT private.is_approved_admin()))
    WITH CHECK ((SELECT private.is_approved_admin()));

DROP POLICY IF EXISTS "notices_admin_delete" ON public.notices;
CREATE POLICY "notices_admin_delete"
    ON public.notices
    FOR DELETE
    TO authenticated
    USING ((SELECT private.is_approved_admin()));

-- -----------------------------------------------------------------------------
-- Policies: public.notice_documents
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "notice_documents_select_published_or_admin" ON public.notice_documents;
CREATE POLICY "notice_documents_select_published_or_admin"
    ON public.notice_documents
    FOR SELECT
    TO authenticated
    USING (
        (SELECT private.is_approved_admin())
        OR (
            (SELECT private.is_active_approved_user())
            AND EXISTS (
                SELECT 1
                FROM public.notices n
                WHERE n.id = notice_documents.notice_id
                  AND n.status = 'published'
            )
        )
    );

DROP POLICY IF EXISTS "notice_documents_admin_insert" ON public.notice_documents;
CREATE POLICY "notice_documents_admin_insert"
    ON public.notice_documents
    FOR INSERT
    TO authenticated
    WITH CHECK ((SELECT private.is_approved_admin()));

DROP POLICY IF EXISTS "notice_documents_admin_update" ON public.notice_documents;
CREATE POLICY "notice_documents_admin_update"
    ON public.notice_documents
    FOR UPDATE
    TO authenticated
    USING ((SELECT private.is_approved_admin()))
    WITH CHECK ((SELECT private.is_approved_admin()));

DROP POLICY IF EXISTS "notice_documents_admin_delete" ON public.notice_documents;
CREATE POLICY "notice_documents_admin_delete"
    ON public.notice_documents
    FOR DELETE
    TO authenticated
    USING ((SELECT private.is_approved_admin()));

-- -----------------------------------------------------------------------------
-- Policies: public.saved_notices
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "saved_notices_select_own" ON public.saved_notices;
CREATE POLICY "saved_notices_select_own"
    ON public.saved_notices
    FOR SELECT
    TO authenticated
    USING (
        (
            (SELECT auth.uid()) = user_id
            AND (SELECT private.is_active_approved_user())
        )
        OR (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "saved_notices_insert_own" ON public.saved_notices;
CREATE POLICY "saved_notices_insert_own"
    ON public.saved_notices
    FOR INSERT
    TO authenticated
    WITH CHECK (
        (SELECT auth.uid()) = user_id
        AND (SELECT private.is_active_approved_user())
        AND EXISTS (
            SELECT 1
            FROM public.notices n
            WHERE n.id = saved_notices.notice_id
              AND n.status = 'published'
        )
    );

DROP POLICY IF EXISTS "saved_notices_delete_own" ON public.saved_notices;
CREATE POLICY "saved_notices_delete_own"
    ON public.saved_notices
    FOR DELETE
    TO authenticated
    USING (
        (SELECT auth.uid()) = user_id
        AND (SELECT private.is_active_approved_user())
    );

-- -----------------------------------------------------------------------------
-- Policies: public.reminder_settings
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "reminder_settings_select_own_or_admin" ON public.reminder_settings;
CREATE POLICY "reminder_settings_select_own_or_admin"
    ON public.reminder_settings
    FOR SELECT
    TO authenticated
    USING (
        (
            (SELECT auth.uid()) = user_id
            AND (SELECT private.is_active_approved_user())
        )
        OR (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "reminder_settings_insert_own" ON public.reminder_settings;
CREATE POLICY "reminder_settings_insert_own"
    ON public.reminder_settings
    FOR INSERT
    TO authenticated
    WITH CHECK (
        (SELECT auth.uid()) = user_id
        AND (SELECT private.is_active_approved_user())
        AND EXISTS (
            SELECT 1
            FROM public.notices n
            WHERE n.id = reminder_settings.notice_id
              AND n.status = 'published'
        )
    );

DROP POLICY IF EXISTS "reminder_settings_update_own" ON public.reminder_settings;
CREATE POLICY "reminder_settings_update_own"
    ON public.reminder_settings
    FOR UPDATE
    TO authenticated
    USING (
        (SELECT auth.uid()) = user_id
        AND (SELECT private.is_active_approved_user())
    )
    WITH CHECK (
        (SELECT auth.uid()) = user_id
        AND (SELECT private.is_active_approved_user())
    );

DROP POLICY IF EXISTS "reminder_settings_delete_own" ON public.reminder_settings;
CREATE POLICY "reminder_settings_delete_own"
    ON public.reminder_settings
    FOR DELETE
    TO authenticated
    USING (
        (SELECT auth.uid()) = user_id
        AND (SELECT private.is_active_approved_user())
    );

-- -----------------------------------------------------------------------------
-- Policies: public.notifications
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "notifications_select_own_or_admin" ON public.notifications;
CREATE POLICY "notifications_select_own_or_admin"
    ON public.notifications
    FOR SELECT
    TO authenticated
    USING (
        (
            (SELECT auth.uid()) = user_id
            AND (SELECT private.is_active_approved_user())
        )
        OR (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "notifications_insert_own_or_admin" ON public.notifications;
CREATE POLICY "notifications_insert_own_or_admin"
    ON public.notifications
    FOR INSERT
    TO authenticated
    WITH CHECK (
        (
            (SELECT auth.uid()) = user_id
            AND (SELECT private.is_active_approved_user())
        )
        OR (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "notifications_update_own_or_admin" ON public.notifications;
CREATE POLICY "notifications_update_own_or_admin"
    ON public.notifications
    FOR UPDATE
    TO authenticated
    USING (
        (
            (SELECT auth.uid()) = user_id
            AND (SELECT private.is_active_approved_user())
        )
        OR (SELECT private.is_approved_admin())
    )
    WITH CHECK (
        (
            (SELECT auth.uid()) = user_id
            AND (SELECT private.is_active_approved_user())
        )
        OR (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "notifications_admin_delete" ON public.notifications;
CREATE POLICY "notifications_admin_delete"
    ON public.notifications
    FOR DELETE
    TO authenticated
    USING ((SELECT private.is_approved_admin()));

-- -----------------------------------------------------------------------------
-- Policies: public.activity_logs (Append-only for admins; readable only by admins)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "activity_logs_admin_select" ON public.activity_logs;
CREATE POLICY "activity_logs_admin_select"
    ON public.activity_logs
    FOR SELECT
    TO authenticated
    USING ((SELECT private.is_approved_admin()));

DROP POLICY IF EXISTS "activity_logs_admin_insert" ON public.activity_logs;
CREATE POLICY "activity_logs_admin_insert"
    ON public.activity_logs
    FOR INSERT
    TO authenticated
    WITH CHECK (
        (SELECT private.is_approved_admin())
        AND (actor_id IS NULL OR actor_id = (SELECT auth.uid()))
    );
