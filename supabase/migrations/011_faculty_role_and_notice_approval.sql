-- =============================================================================
-- NoticeLens – Supabase Migration 011: Faculty Role & Notice Approval Workflow
-- Adds 'faculty' role to public.profiles, approval workflow columns to
-- public.notices, private RLS helper updates, defense-in-depth trigger, and
-- strict three-role Row Level Security policies across tables & storage.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Expand public.profiles.role constraint to support ('admin', 'faculty', 'student')
-- -----------------------------------------------------------------------------
ALTER TABLE public.profiles
    DROP CONSTRAINT IF EXISTS chk_profiles_role;

ALTER TABLE public.profiles
    ADD CONSTRAINT chk_profiles_role
    CHECK (role IN ('admin', 'faculty', 'student'));

-- -----------------------------------------------------------------------------
-- 2. Add notice approval workflow columns to public.notices
-- Existing admin-created notices default to 'approved' to preserve live access.
-- -----------------------------------------------------------------------------
ALTER TABLE public.notices
    ADD COLUMN IF NOT EXISTS approval_status VARCHAR(20) NOT NULL DEFAULT 'approved'
        CONSTRAINT chk_notices_approval_status CHECK (approval_status IN ('pending', 'approved', 'rejected')),
    ADD COLUMN IF NOT EXISTS rejection_reason TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_notices_approval_status_created
    ON public.notices (approval_status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_notices_uploaded_by_approval
    ON public.notices (uploaded_by, approval_status);

-- -----------------------------------------------------------------------------
-- 3. Update private schema RLS helper functions for the 'faculty' role
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION private.is_approved_faculty()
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
          AND p.role = 'faculty'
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
              p.role IN ('admin', 'faculty')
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

REVOKE ALL ON FUNCTION private.is_approved_faculty() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION private.is_approved_faculty() TO authenticated, service_role;

-- -----------------------------------------------------------------------------
-- 4. Defense-in-depth trigger preventing faculty/students from approving or
--    directly publishing notices or altering reviewer metadata.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.protect_notice_approval_columns()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF current_user IN ('anon', 'authenticated') AND NOT (SELECT private.is_approved_admin()) THEN
        IF TG_OP = 'INSERT' THEN
            IF NEW.approval_status IS DISTINCT FROM 'pending'
               OR NEW.status IS DISTINCT FROM 'draft'
               OR NEW.reviewed_by IS NOT NULL
               OR NEW.reviewed_at IS NOT NULL
               OR NEW.rejection_reason IS NOT NULL
               OR NEW.uploaded_by IS DISTINCT FROM (SELECT auth.uid()) THEN
                RAISE EXCEPTION 'Faculty notices must be submitted as draft and pending admin approval'
                    USING ERRCODE = '42501';
            END IF;
        ELSIF TG_OP = 'UPDATE' THEN
            IF OLD.uploaded_by IS DISTINCT FROM (SELECT auth.uid())
               OR OLD.approval_status IS DISTINCT FROM 'pending'
               OR NEW.approval_status IS DISTINCT FROM 'pending'
               OR NEW.status IS DISTINCT FROM 'draft'
               OR NEW.uploaded_by IS DISTINCT FROM OLD.uploaded_by
               OR NEW.reviewed_by IS DISTINCT FROM OLD.reviewed_by
               OR NEW.reviewed_at IS DISTINCT FROM OLD.reviewed_at
               OR NEW.rejection_reason IS DISTINCT FROM OLD.rejection_reason THEN
                RAISE EXCEPTION 'Only Main Admin can approve, reject, publish, or modify reviewed notices'
                    USING ERRCODE = '42501';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_notices_protect_approval ON public.notices;
CREATE TRIGGER trg_notices_protect_approval
    BEFORE INSERT OR UPDATE ON public.notices
    FOR EACH ROW
    EXECUTE FUNCTION public.protect_notice_approval_columns();

-- -----------------------------------------------------------------------------
-- 5. Update public.notices RLS policies for Admin / Faculty / Student
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS notices_select_published_or_admin ON public.notices;
DROP POLICY IF EXISTS notices_admin_insert ON public.notices;
DROP POLICY IF EXISTS notices_admin_update ON public.notices;
DROP POLICY IF EXISTS notices_admin_delete ON public.notices;
DROP POLICY IF EXISTS notices_select_by_role ON public.notices;
DROP POLICY IF EXISTS notices_insert_admin_or_faculty ON public.notices;
DROP POLICY IF EXISTS notices_update_admin_or_faculty_pending ON public.notices;
DROP POLICY IF EXISTS notices_delete_admin_or_faculty_pending ON public.notices;

CREATE POLICY notices_select_by_role
    ON public.notices FOR SELECT
    TO authenticated
    USING (
        institution_id IS NOT NULL
        AND (
            -- Main Admin: all notices within their institution
            (
                (SELECT private.is_approved_admin())
                AND institution_id = (SELECT private.current_user_institution_id())
            )
            -- Faculty: their own submitted notices (any status)
            OR (
                (SELECT private.is_approved_faculty())
                AND uploaded_by = (SELECT auth.uid())
                AND institution_id = (SELECT private.current_user_institution_id())
            )
            -- Active approved college members (Students & Faculty): approved + published only
            OR (
                status = 'published'
                AND approval_status = 'approved'
                AND (SELECT private.is_active_approved_college_member(institution_id))
            )
        )
    );

CREATE POLICY notices_insert_admin_or_faculty
    ON public.notices FOR INSERT
    TO authenticated
    WITH CHECK (
        (
            (SELECT private.is_approved_admin())
            AND COALESCE(institution_id, (SELECT private.current_user_institution_id())) = (SELECT private.current_user_institution_id())
        )
        OR (
            (SELECT private.is_approved_faculty())
            AND uploaded_by = (SELECT auth.uid())
            AND status = 'draft'
            AND approval_status = 'pending'
            AND reviewed_by IS NULL
            AND reviewed_at IS NULL
            AND rejection_reason IS NULL
            AND COALESCE(institution_id, (SELECT private.current_user_institution_id())) = (SELECT private.current_user_institution_id())
        )
    );

CREATE POLICY notices_update_admin_or_faculty_pending
    ON public.notices FOR UPDATE
    TO authenticated
    USING (
        (
            (SELECT private.is_approved_admin())
            AND institution_id = (SELECT private.current_user_institution_id())
        )
        OR (
            (SELECT private.is_approved_faculty())
            AND uploaded_by = (SELECT auth.uid())
            AND approval_status = 'pending'
            AND status = 'draft'
            AND institution_id = (SELECT private.current_user_institution_id())
        )
    )
    WITH CHECK (
        (
            (SELECT private.is_approved_admin())
            AND institution_id = (SELECT private.current_user_institution_id())
        )
        OR (
            (SELECT private.is_approved_faculty())
            AND uploaded_by = (SELECT auth.uid())
            AND approval_status = 'pending'
            AND status = 'draft'
            AND reviewed_by IS NULL
            AND reviewed_at IS NULL
            AND institution_id = (SELECT private.current_user_institution_id())
        )
    );

CREATE POLICY notices_delete_admin_or_faculty_pending
    ON public.notices FOR DELETE
    TO authenticated
    USING (
        (
            (SELECT private.is_approved_admin())
            AND institution_id = (SELECT private.current_user_institution_id())
        )
        OR (
            (SELECT private.is_approved_faculty())
            AND uploaded_by = (SELECT auth.uid())
            AND approval_status = 'pending'
            AND institution_id = (SELECT private.current_user_institution_id())
        )
    );

-- -----------------------------------------------------------------------------
-- 6. Update public.notice_documents RLS policies
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS notice_documents_select_published_or_admin ON public.notice_documents;
DROP POLICY IF EXISTS notice_documents_admin_insert ON public.notice_documents;
DROP POLICY IF EXISTS notice_documents_admin_update ON public.notice_documents;
DROP POLICY IF EXISTS notice_documents_admin_delete ON public.notice_documents;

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
                      (SELECT private.is_approved_faculty())
                      AND n.uploaded_by = (SELECT auth.uid())
                      AND n.institution_id = (SELECT private.current_user_institution_id())
                  )
                  OR (
                      n.status = 'published'
                      AND n.approval_status = 'approved'
                      AND (SELECT private.is_active_approved_college_member(n.institution_id))
                  )
              )
        )
    );

CREATE POLICY notice_documents_admin_insert
    ON public.notice_documents FOR INSERT
    TO authenticated
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.notices n
            WHERE n.id = notice_documents.notice_id
              AND n.institution_id = (SELECT private.current_user_institution_id())
              AND (
                  (SELECT private.is_approved_admin())
                  OR (
                      (SELECT private.is_approved_faculty())
                      AND n.uploaded_by = (SELECT auth.uid())
                      AND n.approval_status = 'pending'
                      AND n.status = 'draft'
                  )
              )
        )
    );

CREATE POLICY notice_documents_admin_delete
    ON public.notice_documents FOR DELETE
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.notices n
            WHERE n.id = notice_documents.notice_id
              AND n.institution_id = (SELECT private.current_user_institution_id())
              AND (
                  (SELECT private.is_approved_admin())
                  OR (
                      (SELECT private.is_approved_faculty())
                      AND n.uploaded_by = (SELECT auth.uid())
                      AND n.approval_status = 'pending'
                  )
              )
        )
    );

-- -----------------------------------------------------------------------------
-- 7. Update storage.objects policies for faculty uploads & approved reads
-- -----------------------------------------------------------------------------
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
              AND (
                  (
                      n.status = 'published'
                      AND n.approval_status = 'approved'
                      AND (SELECT private.is_active_approved_college_member(n.institution_id))
                  )
                  OR (
                      (SELECT private.is_approved_faculty())
                      AND n.uploaded_by = (SELECT auth.uid())
                      AND n.institution_id = (SELECT private.current_user_institution_id())
                  )
              )
        )
    );

DROP POLICY IF EXISTS storage_faculty_upload_documents ON storage.objects;
CREATE POLICY storage_faculty_upload_documents
    ON storage.objects FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'notice-documents'
        AND (storage.foldername(name))[1] = 'notices'
        AND (SELECT private.is_approved_faculty())
    );
