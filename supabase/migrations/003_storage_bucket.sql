-- =============================================================================
-- NoticeLens – Supabase Migration 003: Private Storage Bucket & Storage RLS
-- =============================================================================

INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'notice-documents',
    'notice-documents',
    FALSE,
    16777216,
    ARRAY['application/pdf', 'image/png', 'image/jpeg']
)
ON CONFLICT (id) DO UPDATE
SET
    public = FALSE,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

-- Admins: full read/upload/upsert/delete control over notice-documents bucket
DROP POLICY IF EXISTS "storage_admin_select_notice_documents" ON storage.objects;
CREATE POLICY "storage_admin_select_notice_documents"
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "storage_admin_insert_notice_documents" ON storage.objects;
CREATE POLICY "storage_admin_insert_notice_documents"
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "storage_admin_update_notice_documents" ON storage.objects;
CREATE POLICY "storage_admin_update_notice_documents"
    ON storage.objects
    FOR UPDATE
    TO authenticated
    USING (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_approved_admin())
    )
    WITH CHECK (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_approved_admin())
    );

DROP POLICY IF EXISTS "storage_admin_delete_notice_documents" ON storage.objects;
CREATE POLICY "storage_admin_delete_notice_documents"
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_approved_admin())
    );

-- Approved active students: read published notice documents and manage own avatar folder
DROP POLICY IF EXISTS "storage_student_read_published_documents" ON storage.objects;
CREATE POLICY "storage_student_read_published_documents"
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_active_approved_user())
        AND (
            (
                (storage.foldername(name))[1] = 'notices'
                AND EXISTS (
                    SELECT 1
                    FROM public.notice_documents nd
                    JOIN public.notices n ON n.id = nd.notice_id
                    WHERE nd.storage_path = name
                      AND n.status = 'published'
                )
            )
            OR (
                (storage.foldername(name))[1] = 'avatars'
                AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
            )
        )
    );

DROP POLICY IF EXISTS "storage_user_insert_own_avatar" ON storage.objects;
CREATE POLICY "storage_user_insert_own_avatar"
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_active_approved_user())
        AND (storage.foldername(name))[1] = 'avatars'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    );

DROP POLICY IF EXISTS "storage_user_update_own_avatar" ON storage.objects;
CREATE POLICY "storage_user_update_own_avatar"
    ON storage.objects
    FOR UPDATE
    TO authenticated
    USING (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_active_approved_user())
        AND (storage.foldername(name))[1] = 'avatars'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    )
    WITH CHECK (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_active_approved_user())
        AND (storage.foldername(name))[1] = 'avatars'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    );

DROP POLICY IF EXISTS "storage_user_delete_own_avatar" ON storage.objects;
CREATE POLICY "storage_user_delete_own_avatar"
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'notice-documents'
        AND (SELECT private.is_active_approved_user())
        AND (storage.foldername(name))[1] = 'avatars'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    );
