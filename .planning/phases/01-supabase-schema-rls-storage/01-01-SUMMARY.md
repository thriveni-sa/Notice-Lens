# Phase 1 Plan 01 Summary: Supabase Schema, RLS, Storage & Seed Migrations

**Completed:** 2026-12-16
**Project:** `dgptjeqdiqztwxlptfwc` (`thriveni-sa's Project`, Postgres 17)

## What Was Built
- [001_initial_schema.sql](supabase/migrations/001_initial_schema.sql): Created `private` schema and UUID-based tables (`profiles`, `categories`, `notices`, `notice_documents`, `saved_notices`, `reminder_settings`, `notifications`, `activity_logs`), partial unique indexes (`student_id`, `phone`), `updated_at` triggers, and `auth.users` signup sync trigger.
- [002_rls_policies.sql](supabase/migrations/002_rls_policies.sql): Enabled RLS on all 8 tables, created `private.is_approved_admin()` and `private.is_active_approved_user()` (`SECURITY DEFINER` in unexposed `private` schema with `(SELECT auth.uid())` initplan caching), and added `protect_profile_privilege_columns()` trigger preventing self-escalation of `role`, `approval_status`, `is_active`, `must_change_password`, or `email`.
- [003_storage_bucket.sql](supabase/migrations/003_storage_bucket.sql): Created private bucket `notice-documents` (`public = false`, `16777216` bytes max, `application/pdf`, `image/png`, `image/jpeg`) and `storage.objects` RLS policies for Admins and active approved Students.
- [004_seed_categories.sql](supabase/migrations/004_seed_categories.sql): Seeded all 9 institutional categories idempotently.
- [005_harden_auth_trigger.sql](supabase/migrations/005_harden_auth_trigger.sql): Moved `handle_new_auth_user()` into `private` schema and revoked `PUBLIC`/`anon`/`authenticated` execute privileges to clear Supabase Security Advisor warnings.

## Verification
- Applied all 5 migrations via `supabase_mcp` `apply_migration`.
- Verified `categories` count = `9` and `storage.buckets` (`public: false`, `file_size_limit: 16777216`).
- Verified `get_advisors(type="security")` returned `0` lints (`{"result":{"lints":[]}}`).
