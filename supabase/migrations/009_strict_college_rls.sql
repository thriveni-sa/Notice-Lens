-- Phase 4 Migration 009: Strict Single-College Row Level Security & Storage Policies
-- Closes anonymous access to private college circulars and enforces institution +
-- admin-approved roster membership at the PostgreSQL and Storage RLS layers.

CREATE OR REPLACE FUNCTION private.default_institution_id()
RETURNS UUID
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT id
    FROM public.institutions
    WHERE lower(name) = lower('SJC Institute of Technology')
      AND is_active = TRUE
    ORDER BY created_at ASC
    LIMIT 1;
$$;

CREATE OR REPLACE FUNCTION private.current_user_institution_id()
RETURNS UUID
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT p.institution_id
    FROM public.profiles p
    JOIN public.institutions i ON i.id = p.institution_id
    WHERE p.id = (SELECT auth.uid())
      AND p.approval_status = 'approved'
      AND p.is_active = TRUE
      AND i.is_active = TRUE
    LIMIT 1;
$$;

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
        JOIN public.institutions i ON i.id = p.institution_id
        WHERE p.id = (SELECT auth.uid())
          AND p.role = 'admin'
          AND p.approval_status = 'approved'
          AND p.is_active = TRUE
          AND i.is_active = TRUE
    );
$$;

CREATE OR REPLACE FUNCTION private.is_active_approved_college_member(target_institution_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.profiles p
        JOIN public.institutions i ON i.id = p.institution_id
        WHERE target_institution_id IS NOT NULL
          AND p.id = (SELECT auth.uid())
          AND p.institution_id = target_institution_id
          AND p.approval_status = 'approved'
          AND p.is_active = TRUE
          AND i.is_active = TRUE
          AND (
              p.role = 'admin'
              OR (
                  p.role = 'student'
                  AND p.roster_id IS NOT NULL
                  AND EXISTS (
                      SELECT 1
                      FROM public.student_roster r
                      WHERE r.id = p.roster_id
                        AND r.institution_id = target_institution_id
                        AND r.status = 'enrolled'
                  )
              )
          )
    );
$$;

CREATE OR REPLACE FUNCTION private.is_active_approved_user()
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())));
$$;

REVOKE ALL ON FUNCTION private.default_institution_id() FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION private.current_user_institution_id() FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION private.is_approved_admin() FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION private.is_active_approved_college_member(UUID) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION private.is_active_approved_user() FROM PUBLIC, anon;

GRANT EXECUTE ON FUNCTION private.default_institution_id() TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION private.current_user_institution_id() TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION private.is_approved_admin() TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION private.is_active_approved_college_member(UUID) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION private.is_active_approved_user() TO authenticated, service_role;

-- Harden profile protection trigger against role / institution / roster / USN tampering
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
           OR NEW.email IS DISTINCT FROM OLD.email
           OR NEW.institution_id IS DISTINCT FROM OLD.institution_id
           OR NEW.roster_id IS DISTINCT FROM OLD.roster_id
           OR NEW.student_id IS DISTINCT FROM OLD.student_id
           OR NEW.college_name IS DISTINCT FROM OLD.college_name THEN
            RAISE EXCEPTION 'Insufficient privileges to modify protected profile or institution attributes'
                USING ERRCODE = '42501';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

-- RLS on institutions & student_roster
ALTER TABLE public.institutions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.student_roster ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS institutions_select_member ON public.institutions;
CREATE POLICY institutions_select_member
    ON public.institutions FOR SELECT
    TO authenticated
    USING (
        is_active = TRUE
        AND id = (SELECT private.current_user_institution_id())
    );

DROP POLICY IF EXISTS student_roster_select_own_or_admin ON public.student_roster;
CREATE POLICY student_roster_select_own_or_admin
    ON public.student_roster FOR SELECT
    TO authenticated
    USING (
        (
            (SELECT private.is_approved_admin())
            AND institution_id = (SELECT private.current_user_institution_id())
        )
        OR EXISTS (
            SELECT 1
            FROM public.profiles p
            WHERE p.id = (SELECT auth.uid())
              AND p.roster_id = student_roster.id
              AND p.institution_id = student_roster.institution_id
              AND p.approval_status = 'approved'
              AND p.is_active = TRUE
        )
    );

DROP POLICY IF EXISTS student_roster_admin_insert ON public.student_roster;
CREATE POLICY student_roster_admin_insert
    ON public.student_roster FOR INSERT
    TO authenticated
    WITH CHECK (
        (SELECT private.is_approved_admin())
        AND institution_id = (SELECT private.current_user_institution_id())
    );

DROP POLICY IF EXISTS student_roster_admin_update ON public.student_roster;
CREATE POLICY student_roster_admin_update
    ON public.student_roster FOR UPDATE
    TO authenticated
    USING (
        (SELECT private.is_approved_admin())
        AND institution_id = (SELECT private.current_user_institution_id())
    )
    WITH CHECK (
        (SELECT private.is_approved_admin())
        AND institution_id = (SELECT private.current_user_institution_id())
    );

DROP POLICY IF EXISTS student_roster_admin_delete ON public.student_roster;
CREATE POLICY student_roster_admin_delete
    ON public.student_roster FOR DELETE
    TO authenticated
    USING (
        (SELECT private.is_approved_admin())
        AND institution_id = (SELECT private.current_user_institution_id())
    );

-- Tighten categories: authenticated approved college members only
DROP POLICY IF EXISTS categories_select_all ON public.categories;
DROP POLICY IF EXISTS categories_select_college_member ON public.categories;
CREATE POLICY categories_select_college_member
    ON public.categories FOR SELECT
    TO authenticated
    USING (
        (SELECT private.is_approved_admin())
        OR (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    );

-- Tighten notices: remove anon SELECT; scope reads/writes strictly by institution + roster approval
DROP POLICY IF EXISTS notices_select_published_or_admin ON public.notices;
DROP POLICY IF EXISTS notices_admin_insert ON public.notices;
DROP POLICY IF EXISTS notices_admin_update ON public.notices;
DROP POLICY IF EXISTS notices_admin_delete ON public.notices;

CREATE POLICY notices_select_published_or_admin
    ON public.notices FOR SELECT
    TO authenticated
    USING (
        institution_id IS NOT NULL
        AND (
            (
                (SELECT private.is_approved_admin())
                AND institution_id = (SELECT private.current_user_institution_id())
            )
            OR (
                status = 'published'
                AND (SELECT private.is_active_approved_college_member(institution_id))
            )
        )
    );

CREATE POLICY notices_admin_insert
    ON public.notices FOR INSERT
    TO authenticated
    WITH CHECK (
        (SELECT private.is_approved_admin())
        AND COALESCE(institution_id, (SELECT private.current_user_institution_id())) = (SELECT private.current_user_institution_id())
    );

CREATE POLICY notices_admin_update
    ON public.notices FOR UPDATE
    TO authenticated
    USING (
        (SELECT private.is_approved_admin())
        AND institution_id = (SELECT private.current_user_institution_id())
    )
    WITH CHECK (
        (SELECT private.is_approved_admin())
        AND institution_id = (SELECT private.current_user_institution_id())
    );

CREATE POLICY notices_admin_delete
    ON public.notices FOR DELETE
    TO authenticated
    USING (
        (SELECT private.is_approved_admin())
        AND institution_id = (SELECT private.current_user_institution_id())
    );

-- Tighten notice_documents: institution-scoped published notices for approved members or admin
DROP POLICY IF EXISTS notice_documents_select_published_or_admin ON public.notice_documents;
CREATE POLICY notice_documents_select_published_or_admin
    ON public.notice_documents FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.notices n
            WHERE n.id = notice_documents.notice_id
              AND n.institution_id IS NOT NULL
              AND (
                  (
                      (SELECT private.is_approved_admin())
                      AND n.institution_id = (SELECT private.current_user_institution_id())
                  )
                  OR (
                      n.status = 'published'
                      AND (SELECT private.is_active_approved_college_member(n.institution_id))
                  )
              )
        )
    );

-- Tighten saved_notices: own active approved college member + published notice in same institution
DROP POLICY IF EXISTS saved_notices_select_own ON public.saved_notices;
DROP POLICY IF EXISTS saved_notices_insert_own ON public.saved_notices;
DROP POLICY IF EXISTS saved_notices_delete_own ON public.saved_notices;

CREATE POLICY saved_notices_select_own
    ON public.saved_notices FOR SELECT
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
        AND EXISTS (
            SELECT 1
            FROM public.notices n
            WHERE n.id = saved_notices.notice_id
              AND (SELECT private.is_active_approved_college_member(n.institution_id))
        )
    );

CREATE POLICY saved_notices_insert_own
    ON public.saved_notices FOR INSERT
    TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (
            SELECT 1
            FROM public.notices n
            WHERE n.id = saved_notices.notice_id
              AND n.status = 'published'
              AND (SELECT private.is_active_approved_college_member(n.institution_id))
        )
    );

CREATE POLICY saved_notices_delete_own
    ON public.saved_notices FOR DELETE
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    );

-- Tighten reminder_settings: strictly own approved college member + published notice in same institution
DROP POLICY IF EXISTS reminder_settings_select_own_or_admin ON public.reminder_settings;
DROP POLICY IF EXISTS reminder_settings_insert_own ON public.reminder_settings;
DROP POLICY IF EXISTS reminder_settings_update_own ON public.reminder_settings;
DROP POLICY IF EXISTS reminder_settings_delete_own ON public.reminder_settings;

CREATE POLICY reminder_settings_select_own
    ON public.reminder_settings FOR SELECT
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    );

CREATE POLICY reminder_settings_insert_own
    ON public.reminder_settings FOR INSERT
    TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (
            SELECT 1
            FROM public.notices n
            WHERE n.id = reminder_settings.notice_id
              AND n.status = 'published'
              AND (SELECT private.is_active_approved_college_member(n.institution_id))
        )
    );

CREATE POLICY reminder_settings_update_own
    ON public.reminder_settings FOR UPDATE
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    )
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    );

CREATE POLICY reminder_settings_delete_own
    ON public.reminder_settings FOR DELETE
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    );

-- Tighten notifications: strictly own approved member (or admin for institution-scoped inserts/audit)
DROP POLICY IF EXISTS notifications_select_own_or_admin ON public.notifications;
DROP POLICY IF EXISTS notifications_insert_own_or_admin ON public.notifications;
DROP POLICY IF EXISTS notifications_update_own_or_admin ON public.notifications;
DROP POLICY IF EXISTS notifications_admin_delete ON public.notifications;

CREATE POLICY notifications_select_own
    ON public.notifications FOR SELECT
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
        AND (
            institution_id IS NULL
            OR institution_id = (SELECT private.current_user_institution_id())
        )
    );

CREATE POLICY notifications_insert_own_or_admin
    ON public.notifications FOR INSERT
    TO authenticated
    WITH CHECK (
        (
            user_id = (SELECT auth.uid())
            AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
            AND COALESCE(institution_id, (SELECT private.current_user_institution_id())) = (SELECT private.current_user_institution_id())
        )
        OR (
            (SELECT private.is_approved_admin())
            AND COALESCE(institution_id, (SELECT private.current_user_institution_id())) = (SELECT private.current_user_institution_id())
            AND EXISTS (
                SELECT 1
                FROM public.profiles tp
                WHERE tp.id = notifications.user_id
                  AND tp.institution_id = (SELECT private.current_user_institution_id())
            )
        )
    );

CREATE POLICY notifications_update_own
    ON public.notifications FOR UPDATE
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    )
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    );

CREATE POLICY notifications_admin_delete
    ON public.notifications FOR DELETE
    TO authenticated
    USING (
        (SELECT private.is_approved_admin())
        AND COALESCE(institution_id, (SELECT private.current_user_institution_id())) = (SELECT private.current_user_institution_id())
    );

-- Tighten storage policies so only active approved college members read published notice PDFs/images
DROP POLICY IF EXISTS storage_student_read_published_documents ON storage.objects;
CREATE POLICY storage_student_read_published_documents
    ON storage.objects FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'notice-documents'
        AND (storage.foldername(name))[1] = 'notices'
        AND EXISTS (
            SELECT 1
            FROM public.notice_documents nd
            JOIN public.notices n ON n.id = nd.notice_id
            WHERE nd.storage_path = storage.objects.name
              AND n.status = 'published'
              AND (SELECT private.is_active_approved_college_member(n.institution_id))
        )
    );

DROP POLICY IF EXISTS storage_user_select_own_avatar ON storage.objects;
CREATE POLICY storage_user_select_own_avatar
    ON storage.objects FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'notice-documents'
        AND (storage.foldername(name))[1] = 'avatars'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::TEXT
        AND (SELECT private.is_active_approved_college_member((SELECT private.current_user_institution_id())))
    );
