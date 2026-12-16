# Summary 04-03: Student Portal, Bookmarks, Reminders, Notifications & Profiles

**Plan:** 04-03
**Phase:** 04 — Student Portal, Bookmarks, Reminders, Notifications & Admin Student Management
**Status:** Complete & Verified
**Date:** 2026-12-16

## Changes Implemented
- **`app/services/supabase_portal.py`**:
  - Implemented user-JWT RLS-backed `saved_notices` bookmarks (`get_saved_notice_ids`, `list_saved_notices`, `toggle_saved_notice` preventing duplicates).
  - Implemented user-JWT RLS-backed `reminder_settings` (`list_student_reminders`, `create_or_update_reminder`, `toggle_reminder`, `edit_reminder`, `delete_reminder`).
  - Implemented idempotent `generate_due_reminders_and_alerts` (atomically claims `is_enabled=True` reminders with `last_notified_at` before emitting 24-hour deduplicated in-app notifications, plus urgent 48h bookmarked notice alerts), `notify_college_students_on_notice` broadcast hook on publish/restore, `list_notifications`, `count_unread_notifications`, `mark_notification_read`, and `mark_all_notifications_read`.
  - Implemented permitted student profile updates (`update_student_profile_sb` excluding protected role/institution/roster/USN columns), interest personalization (`update_student_interests_sb`), alert/theme preferences (`update_user_preferences_sb`), and private Storage avatars (`upload_avatar_to_storage`, `download_avatar_from_storage`, `remove_avatar_from_storage`).
- **Flask Routes & Templates (`app/routes/main_routes.py`, `student_dashboard.html`, `student_saved.html`, `student_reminders.html`, `student_profile.html`)**:
  - Migrated `/student/dashboard`, `/student/notices`, `/student/saved`, `/student/categories`, `/student/reminders`, `/student/calendar`, `/student/profile`, `/student/settings`, `/admin/profile`, `/admin/settings`, `/media/avatars/<path>`, `/notices/<id>/reminder`, `/api/reminders/<id>/*`, `/api/notifications*`, `/api/notices/<id>/toggle-save`, and `/api/student/interests` to Supabase in `sb_mode` while keeping SQLite mode intact.
  - Quoted UUID arguments in inline JS handlers (`'{{ n.id }}'`, `'{{ r.id }}'`) across `student_dashboard.html`, `student_saved.html`, and `student_reminders.html`.
  - Added `Completed / Triggered Reminders` section in `student_reminders.html` and read-only guard on roster-bound USN in `student_profile.html`.
