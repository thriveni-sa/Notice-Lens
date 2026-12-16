# Requirements: NoticeLens Supabase Integration

## Authentication & Session Security
- [x] **REQ-01**: Integrate Supabase Auth (`sign_up`, `sign_in_with_password`, `sign_out`, `get_user(jwt)`, token refresh) with Flask server-side session persistence.
- [x] **REQ-02**: Support Student registration (entering `pending` approval status + optional email verification), Student login (email or Student ID/USN), Admin login, and secure logout.
- [x] **REQ-03**: Implement self-service password reset (`reset_password_for_email` + recovery callback/reset form) and first-login temporary password change (`must_change_password`).
- [x] **REQ-04**: Verify Supabase access tokens server-side on protected routes; derive user role strictly from `profiles` table (never from client-supplied fields).

## Database Schema & Row Level Security
- [x] **REQ-05**: Create SQL migration scripts for Supabase PostgreSQL with UUID primary keys, foreign keys, timestamps, indexes, and constraints for `profiles`, `categories`, `notices`, `notice_documents`, `saved_notices`, `reminder_settings`, `notifications`, and `activity_logs`.
- [x] **REQ-06**: Enable and configure Postgres Row Level Security (RLS) policies on every table enforcing Student vs Admin privileges and preventing privilege escalation (`role` / `approval_status` immutable by students).
- [x] **REQ-07**: Prevent duplicate records (unique email/student_id/roster USN, unique category name, unique `(user_id, notice_id)` bookmark, 24h notification deduplication) and ensure full persistence across server restarts.

## Private Storage & Document Pipeline
- [x] **REQ-08**: Configure private Supabase Storage bucket (`notice-documents`) with RLS storage policies for Admins (upload/delete/read) and Students (read published notice documents only) + size/MIME validation (PDF, PNG, JPG, JPEG <= 16 MB).
- [x] **REQ-09**: Connect admin upload, OCR extraction, review/publish, notice download/full-view, profile avatars, and notice deletion (cleaning up storage objects + `notice_documents` rows).

## Application & Frontend Integration
- [x] **REQ-10**: Preserve existing Flask routes, Jinja2 templates, CSS, and vanilla JS interactions; update ID handling for UUIDs and connect password reset, notices, filters, bookmarks, reminders, notifications, and admin student management to Supabase.
- [x] **REQ-11**: Record key administrative and security actions in `activity_logs` with actor UUID, action type, entity metadata, and timestamp.
- [x] **REQ-12**: Configure `.env.example` with `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, and backend-only `SUPABASE_SERVICE_ROLE_KEY`, ensuring `.env` is git-ignored and zero secrets leak to frontend.

## Verification
- [ ] **REQ-13**: Pass automated and E2E tests covering all 13 required scenarios (registration, student/admin login, invalid login, logout, RBAC dashboards, notice CRUD, upload/download, notifications, persistence, unauthorized access prevention, and RLS policies).
