# Summary 04-01: Single-College Schema, Student Roster, Strict RLS & Auth Hardening

**Plan:** 04-01
**Phase:** 04 — Student Portal, Bookmarks, Reminders, Notifications & Admin Student Management
**Status:** Complete & Verified
**Date:** 2026-12-16

## Changes Implemented
- **Database Migrations (`supabase/migrations/`)**:
  - `008_institutions_and_student_roster.sql`: Created `public.institutions` (seeded with `SJC Institute of Technology`, code `SJCIT`) and `public.student_roster` (UUID PK, `institution_id` FK, `usn`, `full_name`, `email`, `phone`, `department`, `academic_year`, `semester`, `section`, `status` in `enrolled`/`suspended`/`removed`, unique `(institution_id, lower(usn))` & `(institution_id, lower(email))` indexes). Added `institution_id` & `roster_id` to `public.profiles` and `institution_id` to `public.notices`, `public.notifications`, `public.activity_logs`. Backfilled baseline `admin@college.edu` & `student@college.edu` (`1SJ22CS001`) non-destructively. Hardened `private.handle_new_auth_user()` so direct signups start unlinked (`institution_id=NULL`, `roster_id=NULL`, `role='student'`, `approval_status='pending'`, `is_active=FALSE`).
  - `009_strict_college_rls.sql`: Added `private.default_institution_id()`, `private.current_user_institution_id()`, updated `private.is_approved_admin()`, `private.is_active_approved_college_member(UUID)`, and `private.is_active_approved_user()`. Revoked `anon` read policies on `notices` and `categories`. Tightened RLS on `institutions`, `student_roster`, `categories`, `notices`, `notice_documents`, `saved_notices`, `reminder_settings`, `notifications`, and `storage.objects`. Updated `public.protect_profile_privilege_columns()` to also block student/client modifications to `institution_id`, `roster_id`, `student_id`, and `college_name`.
  - `010_expand_notification_types.sql`: Expanded `chk_notification_type` on `public.notifications` to support `reminder`, `notice_published`, `important_notice`, `notice_updated`, and `admin_announcement`.
- **Auth & Route Security (`app/services/supabase_auth.py`, `app/templates/register.html`, `app/routes/main_routes.py`, `app/services/supabase_notices.py`)**:
  - Added Register Number / USN (`student_id`) field to `app/templates/register.html`.
  - Enforced server-side `student_roster` + canonical `institution_id` validation in `register_student_account`, `authenticate_with_supabase`, `resolve_authenticated_profile`, and `resolve_authorized_oauth_profile`.
  - Gated `/`, `/notices/<id>`, `/notices/<id>/calendar.ics`, `/api/notices`, `/api/notices/search`, `/api/categories`, and `/api/status` in Supabase mode against anonymous leakage.
  - Stamped `institution_id` in `supabase_notices.create_notice_record` and added `deadline`, `event_date`, and `title` sort modes.
