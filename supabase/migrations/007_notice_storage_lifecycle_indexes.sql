-- =============================================================================
-- NoticeLens – Supabase Migration 007: Phase 3 Notice & Document Indexes
-- =============================================================================

CREATE INDEX IF NOT EXISTS idx_notices_category_status_created
    ON public.notices (category_id, status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_notice_documents_notice_created
    ON public.notice_documents (notice_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_notices_fts
    ON public.notices
    USING GIN (
        to_tsvector(
            'english',
            coalesce(title, '') || ' ' || coalesce(description, '') || ' ' || coalesce(extracted_text, '')
        )
    );
