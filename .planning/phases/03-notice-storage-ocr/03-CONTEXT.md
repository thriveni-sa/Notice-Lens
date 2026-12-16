# Phase 3: Notice Lifecycle, Private Storage & OCR Migration - Context

**Gathered:** 2026-12-16
**Status:** Ready for execution

<domain>
## Phase Boundary

Migrate notice creation, OCR extraction, draft review, publishing, editing, archiving, deletion, category CRUD, and private document upload/download to Supabase (`notices`, `notice_documents`, `categories`, `activity_logs`, and private `notice-documents` Storage bucket) using authenticated user JWTs so Postgres and Storage RLS enforce Student vs Admin permissions.

</domain>

<decisions>
## Implementation Decisions

- **D-01:** Build `app/services/supabase_notices.py` exposing `CategoryProxy`, `NoticeProxy`, `NoticeDocumentProxy`, and `UploaderProxy` matching the attribute/method interface expected by all existing Jinja templates (`admin_dashboard.html`, `admin_all_notices.html`, `admin_notices.html`, `admin_review.html`, `admin_upload.html`, `admin_categories.html`, `notice_details.html`, `index.html`) without modifying UI design.
- **D-02:** All notice, category, `notice_documents`, and Storage operations in Phase 3 use `get_supabase_user_client(access_token)` (NEVER `service_role`) for authenticated users, so Postgres RLS and `storage.objects` RLS actively enforce permissions. Unauthenticated public landing/API previews (`/`, `/api/notices`, `/api/categories`, `/api/notices/search`, `/notices/<id>`) use `get_supabase_anon_client()`, which RLS restricts strictly to `published` notices and `categories`.
- **D-03:** Private document downloads (`/uploads/<filename>` and `/notices/<notice_id>/document`) require an authenticated session in Supabase mode and stream bytes via `get_supabase_user_client(access_token).storage.from_(bucket).download(storage_path)` (with `X-Content-Type-Options: nosniff` and safe `Content-Disposition`), ensuring `draft`/`archived` documents are blocked by both `notice_documents` RLS and `storage.objects` RLS.
- **D-04:** Update Flask route parameters for `notice_id` and `category_id` in `app/routes/main_routes.py` from `<int:...>` to string converters so both UUID primary keys (Supabase mode) and integer IDs (`TestingConfig` offline unit suite) work seamlessly.
- **D-05:** OCR pipeline (`OCRService` + `InformationExtractor` + `categorize_notice`) processes uploaded file bytes via a short-lived temporary file that is always unlinked in a `finally` block; only validated files (`pdf, png, jpg, jpeg` <= 16 MB, matching magic-byte header) are uploaded to `notices/<notice_id>/<stored_filename>` in Supabase Storage and recorded in `public.notice_documents`.

</decisions>

<canonical_refs>
- `.planning/ROADMAP.md`, `.planning/STATE.md`
- `.planning/phases/02-supabase-auth-rbac/02-VERIFICATION.md`
- `supabase/migrations/001_initial_schema.sql`, `002_rls_policies.sql`, `003_storage_bucket.sql`
- `app/routes/main_routes.py`, `app/services/ocr_service.py`, `app/services/categorizer.py`, `app/utils/__init__.py`
</canonical_refs>
