# Phase 1: Supabase Schema, RLS, Storage & Config Foundation - Context

**Gathered:** 2026-12-16
**Status:** Ready for planning

<domain>
## Phase Boundary

Deliver the foundational Supabase cloud schema, Row Level Security (RLS) policies, private Storage bucket SQL/policies, environment template updates, and Python Supabase client configuration without altering existing NoticeLens UI templates or breaking current app startup.

</domain>

<decisions>
## Implementation Decisions

### Database & RLS Architecture
- **D-01:** Use the official `supabase` Python SDK (`supabase-py`) with **per-request user JWTs** on authenticated routes so Postgres RLS policies enforce Student vs Admin boundaries at the database layer; use `SUPABASE_SERVICE_ROLE_KEY` exclusively on the backend for privileged admin operations (e.g. admin student provisioning, pre-login USN-to-email lookup, account deletion). — **Reversibility:** `costly` — changing between SDK+JWT and direct SQLAlchemy Postgres touches all DAL/service calls.
- **D-02:** All core Supabase tables (`profiles`, `categories`, `notices`, `notice_documents`, `saved_notices`, `reminder_settings`, `notifications`, `activity_logs`) use `UUID` primary keys (`gen_random_uuid()`), `timestamptz` timestamps, foreign keys with appropriate `ON DELETE` rules, and explicit indexes/unique constraints. — **Reversibility:** `one-way` — UUID primary keys are foundational to Postgres schema and FK/RLS definitions.

### Auth & Approval Model (Schema Alignment)
- **D-03:** `profiles.id` references `auth.users(id) ON DELETE CASCADE`, stores `role` (`'student'` | `'admin'`, default `'student'`), `approval_status` (`'pending'` | `'approved'` | `'rejected'`), `is_active`, `must_change_password`, and institutional profile fields (`full_name`, `email`, `student_id`, `college_name`, `department`, `academic_year`, `phone`, `designation`, `avatar_path`, `section`, `current_semester`, `interests`, notification/theme preferences, `last_login_at`).
- **D-04:** RLS helper functions (`public.is_approved_admin()`, `public.is_approved_student()`) use `SECURITY DEFINER` with `SET search_path = public` to avoid recursive RLS lookups on `profiles`.

### Private Storage Configuration
- **D-05:** Create a private Supabase Storage bucket `notice-documents` (`public = false`, `file_size_limit = 16777216` / 16 MB) allowing PDF (`application/pdf`) and scanned circular images (`image/png`, `image/jpeg`) so the existing OCR pipeline remains functional.
- **D-06:** Store notice attachments under `notices/<notice_uuid>/<stored_filename>` and user avatars under `avatars/<user_uuid>/<stored_filename>` inside the private bucket, governed by `storage.objects` RLS policies.

### Environment & Secrets
- **D-07:** Use `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` (with optional backward-compatible `SUPABASE_ANON_KEY` fallback), and backend-only `SUPABASE_SERVICE_ROLE_KEY` in `.env` (git-ignored) and `.env.example`. Never pass `SUPABASE_SERVICE_ROLE_KEY` to Jinja templates or static JS.

</decisions>

<canonical_refs>
## Canonical References

- `config.py` — Existing Flask environment/configuration loader
- `schema.sql` — Existing MySQL relational schema (baseline columns, constraints, and seed categories)
- `app/models/user.py`, `app/models/notice.py`, `app/models/category.py`, `app/models/saved_notice.py`, `app/models/reminder.py`, `app/models/notification.py` — Existing ORM fields and constraints to preserve in Postgres
- `.env.example`, `.gitignore` — Current environment variable template and git ignore rules

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `schema.sql` already defines the 9 canonical institutional categories (`Examinations`, `Workshops`, `Internships`, `Hackathons`, `College Events`, `Placements`, `Scholarships`, `Academic Announcements`, `Other`).
- `app/utils/__init__.py` already validates file extensions (`pdf`, `png`, `jpg`, `jpeg`), MIME types, and magic-byte signatures.

### Established Patterns
- `config.py` loads `.env` via `python-dotenv` and exposes `Config`, `DevelopmentConfig`, `TestingConfig`, `ProductionConfig`.
- `app/__init__.py` uses Flask Application Factory (`create_app`).

### Integration Points
- New `supabase/migrations/` SQL scripts will initialize the Supabase project.
- New `app/services/supabase_client.py` will provide anon, user-JWT, and service-role clients configured via `config.py`.

</code_context>
