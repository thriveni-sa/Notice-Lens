# Phase 2: Supabase Authentication, Sessions & RBAC - Context

**Gathered:** 2026-12-16
**Status:** Ready for planning

<domain>
## Phase Boundary

Migrate NoticeLens authentication, session persistence, token verification, password reset, email verification handling, and role-based access control to Supabase Auth + `public.profiles` while preserving the existing UI, routes (`/login`, `/login/student`, `/login/admin`, `/register`, `/logout`, `/change-password-required`), and `TestingConfig` compatibility.

</domain>

<decisions>
## Implementation Decisions

- **D-01:** Store `sb_access_token`, `sb_refresh_token`, and `user_id` (UUID) in Flask's HTTPOnly/SameSite=Lax signed session cookie; verify `sb_access_token` server-side via `supabase.auth.get_user(jwt)` (refreshing via `sb_refresh_token` if expired) in `@app.before_request` and resolve `role`, `approval_status`, `is_active`, and `must_change_password` strictly from `public.profiles`.
- **D-02:** Support login via email OR Student ID/USN (`profiles.student_id`) by resolving USN -> email server-side using the backend `service_role` client before calling `supabase.auth.sign_in_with_password(...)`.
- **D-03:** Student self-registration (`/register`) calls `supabase.auth.sign_up(...)` with `email_redirect_to` pointing to `/auth/confirm`, leaving `profiles.role = 'student'`, `approval_status = 'pending'`, and `is_active = False` until admin approval.
- **D-04:** Replace the static `Forgot Password` guidance modal content in `login.html` (and `login_student.html` / `login_admin.html` if applicable) with a working email reset request form (`/forgot-password`) calling `supabase.auth.reset_password_for_email(...)`, plus `/auth/confirm` (`verify_otp`) and `/reset-password` update handler while preserving the existing modal/card design.
- **D-05:** When `USE_SUPABASE_BACKEND=False` (e.g., `TestingConfig`), keep existing SQLAlchemy auth tests working without network dependencies.

</decisions>

<canonical_refs>
- `app/__init__.py` — `load_logged_in_user()` and security hooks
- `app/utils/security.py` — `@login_required`, `@admin_required`, CSRF verification
- `app/routes/main_routes.py` — `_process_login`, `handle_register`, `force_change_password_page`, `logout`, `google_oauth_callback`
- `app/templates/login.html`, `app/templates/login_student.html`, `app/templates/login_admin.html`, `app/templates/register.html`
- `app/services/supabase_client.py` — Anon, User-JWT, and Service-Role clients
</canonical_refs>
