# Roadmap: NoticeLens Supabase Integration

## Overview

Incremental 5-phase migration of NoticeLens from local SQLAlchemy/disk storage to Supabase Auth, PostgreSQL (with RLS), and private Supabase Storage, preserving all existing UI templates, OCR workflows, and test guarantees.

## Phases

- [x] **Phase 1: Supabase Schema, RLS, Storage & Config Foundation** - SQL migrations (UUID schema, indexes, constraints, RLS, private bucket), `.env.example`, `supabase` SDK dependency, and Flask Supabase client configuration.
- [x] **Phase 2: Supabase Authentication, Sessions & RBAC** - Supabase Auth signup/login/logout/password-reset/email-verification, server-side JWT verification, `profiles` role resolution, and protected route guards.
- [x] **Phase 3: Notice Lifecycle, Private Storage & OCR Migration** - Admin upload -> OCR -> draft -> review -> publish/archive/delete backed by `notices`, `notice_documents`, private Supabase Storage, and `activity_logs`.
- [x] **Phase 4: Student Portal, Bookmarks, Reminders, Notifications & Admin Student Management** - Single-college `institutions` & `student_roster` enforcement, strict college RLS, Admin Student Management (CRUD + CSV import), Student Dashboard, Search/Filter, Bookmarks, Reminders + Idempotent Due Notifications, and Profiles/Avatars on Supabase.
- [ ] **Phase 5: Full End-to-End Verification, Security Audit & Deliverables** - Execute all 13 test scenarios (unit + live Supabase RLS/persistence checks), security audit, and final documentation deliverables.

## Phase Details

### Phase 1: Supabase Schema, RLS, Storage & Config Foundation
**Goal**: Establish the complete Supabase PostgreSQL schema, RLS policies, private Storage bucket SQL/config, environment template, and Python Supabase client layer without breaking existing app startup.
**Depends on**: Nothing (first phase)
**Requirements**: [REQ-05, REQ-06, REQ-07, REQ-08, REQ-12]
**Plans**: 2 plans

Plans:
- [x] 01-01: Create and apply SQL migration scripts (`supabase/migrations/001..005`) for tables, indexes, RLS policies, seed data, and private storage bucket.
- [x] 01-02: Add `supabase` Python dependency, update `config.py` / `.env.example`, and build `app/services/supabase_client.py` with connectivity & config tests.

### Phase 2: Supabase Authentication, Sessions & RBAC
**Goal**: Integrate Supabase Auth across Student registration, Student/Admin login (email + USN lookup), logout, session token verification/refresh, email verification, and password reset while enforcing `profiles` roles and `pending` approval.
**Depends on**: Phase 1
**Requirements**: [REQ-01, REQ-02, REQ-03, REQ-04]
**Plans**: 2 plans

Plans:
- [x] 02-01: Build `app/services/supabase_auth.py` (signup, login, USN lookup, server-side `get_user(jwt)` verification, refresh, logout, password reset, initial account seeding) and wire `app/__init__.py` + `app/utils/security.py`.
- [x] 02-02: Wire `/login`, `/login/student`, `/login/admin`, `/register`, `/logout`, `/change-password-required`, `/forgot-password`, `/reset-password`, and `/auth/confirm` in `app/routes/main_routes.py` + `login.html` recovery form, with auth & RBAC tests.

### Phase 3: Notice Lifecycle, Private Storage & OCR Migration
**Goal**: Connect notice ingestion, OCR extraction, draft review, publishing, editing, archiving, deletion, and secure document preview/download to Supabase `notices`, `notice_documents`, private `notice-documents` Storage, and `activity_logs`.
**Depends on**: Phase 2
**Requirements**: [REQ-08, REQ-09, REQ-10, REQ-11]
**Plans**: 2 plans

Plans:
- [x] 03-01: Add Phase 3 indexes (`007_notice_storage_lifecycle_indexes.sql`) and build `app/services/supabase_notices.py` (user-JWT Notice/Category CRUD, OCR ingestion, private Storage, search, and `activity_logs`).
- [x] 03-02: Wire Notice, Category, Review, Publish, Archive, Delete, and Private Download routes in `app/routes/main_routes.py`, with unit & live Supabase RLS/Storage tests.

### Phase 4: Student Portal, Bookmarks, Reminders, Notifications & Admin Student Management
**Goal**: Enforce single-college privacy (`SJC Institute of Technology` via `student_roster` + strict RLS) and migrate Admin Student Management plus all Student Portal workflows—bookmarks, reminders, due-reminder notifications, profiles, and private storage avatars—to Supabase.
**Depends on**: Phase 3
**Requirements**: [REQ-07, REQ-09, REQ-10, REQ-11]
**Plans**: 3 plans

Plans:
- [x] 04-01: Apply `008_institutions_and_student_roster.sql`, `009_strict_college_rls.sql`, `010_expand_notification_types.sql` and harden registration, login, session checks, and private routes for single-college enforcement.
- [x] 04-02: Build `app/services/supabase_students.py`, wire `/admin/students*` CRUD/approve/reject/suspend/reactivate/details/CSV import, and update `app/templates/admin_students.html`.
- [x] 04-03: Build `app/services/supabase_portal.py`, wire Student Portal bookmarks/reminders/notifications/profiles/avatars, quote template UUID handlers, and pass 30 security/RLS/functional tests.

### Phase 5: Vercel Deployment Preparation & Final Verification
**Goal**: Configure NoticeLens for native Vercel Python 3.13 / Flask serverless deployment (`index.py`, `vercel.json`, `pyproject.toml`, `public/` CDN static mirror, `ProxyFix`, HTTPS cookies, `/tmp` upload handling, clean `requirements.txt`, `.vercelignore`, complete `.env.example`) and pass full verification suites.
**Depends on**: Phase 4
**Requirements**: [REQ-13]
**Plans**: 2 plans

Plans:
- [x] 05-01: Update `config.py`, `app/__init__.py` (`ProxyFix`, HTTPS cookie defaults, `/tmp` uploads, Supabase DB skip), and `app/routes/main_routes.py` (`_external_url` with `APP_BASE_URL`).
- [x] 05-02: Add root `index.py`, `pyproject.toml`, `.python-version`, `vercel.json`, `.vercelignore`, clean `requirements.txt` / `requirements-dev.txt`, `public/` static mirror, `.env.example`, and pass `tests/test_vercel_deployment.py` + regression suites.

## Progress

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Supabase Schema, RLS, Storage & Config Foundation | 2/2 | Complete | 2026-12-16 |
| 2. Supabase Authentication, Sessions & RBAC | 2/2 | Complete | 2026-12-16 |
| 3. Notice Lifecycle, Private Storage & OCR Migration | 2/2 | Complete | 2026-12-16 |
| 4. Student Portal, Bookmarks, Reminders, Notifications & Admin Student Management | 3/3 | Complete | 2026-12-16 |
| 5. Vercel Deployment Preparation & Final Verification | 2/2 | Complete | 2026-12-16 |
