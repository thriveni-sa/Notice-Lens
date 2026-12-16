# Phase 4 Context: Student Portal, Bookmarks, Reminders, Notifications & Admin Student Management

**Phase:** 04
**Milestone:** NoticeLens Supabase Integration
**Date:** 2026-12-16
**Status:** Discussed & Planned

---

## 1. Architectural Vision & Security Model

NoticeLens operates as a **strict, single-college private notice management portal** exclusively for **SJC Institute of Technology** (`ALLOWED_COLLEGE_NAME`). Having the application URL or even a valid Supabase Auth user account is insufficient for access:
- Every student must first exist on the administrator-maintained **college student roster** (`public.student_roster`) scoped to SJC Institute of Technology's canonical `institution_id` in `public.institutions`.
- Self-registration validates USN, registered email (if recorded on the roster entry), designated institution, and roster eligibility (`status = 'enrolled'`), creating a profile bound to `(institution_id, roster_id)` with `role = 'student'` and `approval_status = 'pending'`.
- Client-supplied `role`, `institution_id`, `college_name`, or email domains are **never trusted** for authorization decisions.
- Both Flask server-side verification (`authenticate_with_supabase`, `resolve_authenticated_profile`) and Postgres Row Level Security (`private.is_active_approved_college_member(institution_id)`, `private.is_approved_admin()`) enforce active approval, roster membership, and institutional isolation.

## 2. Database & Migration Strategy (Additive, Zero Data Loss)

Building on migrations `001`–`007`:
- **`008_institutions_and_student_roster.sql`**:
  - Create `public.institutions` (`id UUID PRIMARY KEY`, `name TEXT UNIQUE`, `code TEXT UNIQUE`, `is_active BOOLEAN`, timestamps) and seed `SJC Institute of Technology` (`SJCIT`).
  - Create `public.student_roster` (`id UUID PRIMARY KEY`, `institution_id UUID NOT NULL REFERENCES institutions`, `usn TEXT NOT NULL`, `full_name TEXT NOT NULL`, `email TEXT NOT NULL`, `phone TEXT`, `department TEXT`, `academic_year TEXT`, `semester TEXT`, `section TEXT`, `status TEXT CHECK (status IN ('enrolled','suspended','removed'))`, `enrolled_by UUID REFERENCES profiles(id)`, timestamps) with case-insensitive unique indexes per institution (`lower(usn)`, `lower(email)`).
  - Add `institution_id` + `roster_id` (nullable FK for non-breaking migration, backfilled for baseline rows) to `public.profiles`, and `institution_id` to `public.notices`, `public.notifications`, `public.saved_notices`, `public.reminder_settings` where helpful; backfill all existing baseline records (`admin@college.edu`, `student@college.edu` with USN `1SJ22CS001`, existing notices, categories, etc.) cleanly.
- **`009_strict_college_rls.sql`**:
  - Replace Phase 2/3 public `anon` notice policies with strict authenticated college-member policies:
    - `private.default_institution_id()`
    - `private.is_active_approved_college_member(target_institution_id UUID)` checking `profiles` (`id = auth.uid()`, `is_active = true`, `approval_status = 'approved'`, matching `institution_id`), plus for `role = 'student'`, verifying linked active/enrolled roster membership in `public.student_roster`.
    - `private.is_approved_admin()` checking `role = 'admin'`, `approval_status = 'approved'`, `is_active = true`, matching active institution.
  - Lock down `notices`, `notice_documents`, `categories`, `saved_notices`, `reminder_settings`, `notifications`, `student_roster`, `institutions`, `activity_logs`, and `storage.objects` so anonymous users and other-college / unapproved / suspended / rejected users have zero read/write access even via direct Supabase PostgREST or Storage API calls.

## 3. Module Breakdown

1. **Auth & Registration Hardening (`app/services/supabase_auth.py`, `app/templates/register.html`, `app/routes/main_routes.py`)**:
   - Add USN (`student_id`) input cleanly to `register.html` matching existing styling.
   - Verify roster membership, registered email match, college restriction, and suspended/rejected state during registration and on every login / session verification.
   - Protect `/notices/*`, `/api/notices*`, `/api/categories` in Supabase mode from anonymous leakage while preserving `/` landing page branding safely without leaking private notices.
2. **Admin Student Management (`app/services/supabase_students.py`, `app/routes/main_routes.py`, `app/templates/admin_students.html`)**:
   - Unified UUID + legacy int support across `/admin/students*`.
   - Search by name, USN, email, phone; filter by department, semester, approval status.
   - Roster enrollment + Auth user creation (`admin_create_student_action`), edit student details, approve pending, reject, suspend/deactivate, reactivate, permanent delete, full profile & activity modal, and validated CSV bulk import (blocking duplicate USNs/emails).
   - Full `activity_logs` auditing on all administrative actions.
3. **Student Portal, Bookmarks, Reminders, Notifications & Profiles (`app/services/supabase_portal.py`, templates & JS fixes)**:
   - User-JWT RLS-backed `saved_notices` (dashboard bookmark toggle, `/student/saved` search/sort/pagination, `/notices/<id>` save button).
   - User-JWT RLS-backed `reminder_settings` (`/notices/<id>/reminder`, `/student/reminders` upcoming + triggered view, edit/toggle/delete/cancel, future/published validation).
   - Idempotent due-reminder -> `notifications` generator (24h dedup + one-shot `is_enabled=false`, `last_notified_at` update), `/api/notifications`, `/api/notifications/poll`, mark read, mark all read.
   - Fix unquoted UUID arguments in inline template JS handlers (`'{{ n.id }}'`, `'{{ r.id }}'`).
   - Student & Admin Profile/Settings/Avatar updates (storing avatars in private `notice-documents` bucket under `avatars/<uid>/...` and serving safely via `/media/avatars/<path>`).

## 4. Compatibility & Constraints
- Existing `TestingConfig` (`USE_SUPABASE_BACKEND=False`) SQLAlchemy code paths and test suites remain intact and passing.
- `SUPABASE_SERVICE_ROLE_KEY` stays strictly server-side for privileged auth/admin operations (`auth.admin.*`, pre-login USN/roster lookup, initial signup roster linking) and is never sent to templates/JS.
- Existing UI layout, sidebars, color system, cards, and modals are preserved without redesign.
