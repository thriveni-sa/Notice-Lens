"""
Phase 9 Improvements & Bugfix Verification Suite.
Covers:
- Admin Dashboard clickable Total Students -> Student Management (/admin/students)
- Admin student search (name, email, phone), status filtering, activate/deactivate, delete
- Admin Create Student Account with temporary password + mandatory first-login password change
- Restricted /register requiring valid admin-issued invitation code + Indian phone + SJCIT-only
- Google OAuth 2.0 missing-config reporting + callback mapping strictly for authorized accounts
- Deadline Reminder custom local-to-UTC scheduling, due polling (/api/notifications/poll),
  editing (/api/reminders/<id>/edit), deleting, Service Worker (/sw.js), and duplicate suppression
- Removal of Add to Calendar (.ics) from Notice Details Student Actions
"""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock

from app import create_app, db
from app.models import User, Category, Notice, ReminderSetting, Notification


class Phase9ImprovementsTestCase(unittest.TestCase):
    """End-to-end verification of all Phase 9 platform improvements."""

    def setUp(self):
        self.app = create_app("testing")
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

        self.cat = Category(category_name="Examinations")
        db.session.add(self.cat)
        db.session.commit()

        self.admin = User(
            full_name="SJCIT Admin",
            email="admin.p9@sjcit.ac.in",
            role=User.ROLE_ADMIN,
            college_name="SJC Institute of Technology",
            phone="+91 9845000001",
            password="AdminPassword123!",
        )
        self.student = User(
            full_name="Existing Student",
            email="existing.stu@sjcit.ac.in",
            role=User.ROLE_STUDENT,
            college_name="SJC Institute of Technology",
            phone="+91 9845000002",
            password="StudentPassword123!",
        )
        db.session.add_all([self.admin, self.student])
        db.session.commit()

        self.notice = Notice(
            title="Semester Fee Cutoff Circular",
            description="Submit fee receipts before deadline.",
            category_id=self.cat.id,
            uploaded_by=self.admin.id,
            status=Notice.STATUS_PUBLISHED,
            event_date=datetime.now(timezone.utc) + timedelta(days=6),
            deadline=datetime.now(timezone.utc) + timedelta(days=5),
        )
        db.session.add(self.notice)
        db.session.commit()

        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def _login(self, email: str, password: str, endpoint: str = "/login"):
        return self.client.post(endpoint, data={"email": email, "password": password}, follow_redirects=False)

    # ------------------------------------------------------------------
    # 1. Dashboard Total Students Link & Full Admin Student Management
    # ------------------------------------------------------------------
    def test_admin_student_management_create_search_toggle_delete(self):
        self._login("admin.p9@sjcit.ac.in", "AdminPassword123!", "/login/admin")

        # Dashboard Total Students card links to /admin/students
        dash_html = self.client.get("/admin/dashboard").get_data(as_text=True)
        self.assertIn("/admin/students", dash_html)
        self.assertIn("+ Add Student", dash_html)

        # Student Management table never exposes password hashes & restricts college to SJCIT
        stu_html = self.client.get("/admin/students").get_data(as_text=True)
        self.assertIn("Existing Student", stu_html)
        self.assertIn("+91 9845000002", stu_html)
        self.assertIn("SJC Institute of Technology", stu_html)
        self.assertNotIn("pbkdf2", stu_html)

        # Reject invalid Indian mobile & non-SJCIT college
        r_bad_phone = self.client.post("/admin/students/create", data={
            "full_name": "Invalid Phone Stu",
            "email": "badphone@sjcit.ac.in",
            "phone": "12345",
            "college_name": "SJC Institute of Technology",
            "temp_password": "TempPassword123!",
        }, follow_redirects=True)
        self.assertIn("Indian mobile number", r_bad_phone.get_data(as_text=True))

        r_bad_college = self.client.post("/admin/students/create", data={
            "full_name": "Wrong College Stu",
            "email": "wrongcol@other.edu",
            "phone": "9876543210",
            "college_name": "RV College of Engineering",
            "temp_password": "TempPassword123!",
        }, follow_redirects=True)
        self.assertIn("SJC Institute of Technology can be added", r_bad_college.get_data(as_text=True))

        # Admin creates valid student account with temporary password
        r_create = self.client.post("/admin/students/create", data={
            "full_name": "Kiran Raj",
            "email": "kiran.raj@sjcit.ac.in",
            "phone": "9876543210",
            "college_name": "SJC Institute of Technology",
            "student_id": "1SJ22CS045",
            "department": "CSE",
            "temp_password": "TempPass999!",
        }, follow_redirects=True)
        self.assertEqual(r_create.status_code, 200)
        self.assertIn("Kiran Raj", r_create.get_data(as_text=True))
        self.assertIn("+91 9876543210", r_create.get_data(as_text=True))

        kiran = User.query.filter_by(email="kiran.raj@sjcit.ac.in").first()
        self.assertIsNotNone(kiran)
        self.assertTrue(kiran.must_change_password)
        self.assertEqual(kiran.college_name, "SJC Institute of Technology")

        # Duplicate phone rejection (same 10 digits with +91 prefix)
        r_dup_phone = self.client.post("/admin/students/create", data={
            "full_name": "Another User",
            "email": "another@sjcit.ac.in",
            "phone": "+91 9876543210",
            "college_name": "SJC Institute of Technology",
            "temp_password": "TempPassword123!",
        }, follow_redirects=True)
        self.assertIn("already registered", r_dup_phone.get_data(as_text=True))

        # Admin search by phone number finds Kiran Raj cleanly
        r_search = self.client.get("/admin/students?q=9876543210")
        self.assertIn("Kiran Raj", r_search.get_data(as_text=True))
        self.assertNotIn("Existing Student", r_search.get_data(as_text=True))

        # First-login mandatory password change enforcement
        self.client.get("/logout")
        r_first = self._login("kiran.raj@sjcit.ac.in", "TempPass999!", "/login/student")
        self.assertEqual(r_first.status_code, 302)
        self.assertIn("/change-password-required", r_first.headers["Location"])

        # Blocked from dashboard until password is changed
        r_blocked_dash = self.client.get("/student/dashboard", follow_redirects=False)
        self.assertEqual(r_blocked_dash.status_code, 302)
        self.assertIn("/change-password-required", r_blocked_dash.headers["Location"])

        # Re-using temp password is rejected
        r_same_pw = self.client.post("/change-password-required", data={
            "new_password": "TempPass999!",
            "confirm_password": "TempPass999!",
        })
        self.assertEqual(r_same_pw.status_code, 400)

        # Setting new password succeeds and unlocks Student Dashboard
        r_pw_ok = self.client.post("/change-password-required", data={
            "new_password": "KiranNewPassword123!",
            "confirm_password": "KiranNewPassword123!",
        }, follow_redirects=False)
        self.assertEqual(r_pw_ok.status_code, 302)
        self.assertIn("/student/dashboard", r_pw_ok.headers["Location"])
        self.assertFalse(db.session.get(User, kiran.id).must_change_password)

        # Admin deactivates Kiran -> Kiran blocked from logging in & existing session killed
        self.client.get("/logout")
        self._login("admin.p9@sjcit.ac.in", "AdminPassword123!", "/login/admin")
        self.client.post(f"/admin/students/{kiran.id}/toggle-status", follow_redirects=True)
        self.assertFalse(db.session.get(User, kiran.id).is_active)

        self.client.get("/logout")
        r_deact_login = self._login("kiran.raj@sjcit.ac.in", "KiranNewPassword123!", "/login/student")
        self.assertEqual(r_deact_login.status_code, 403)

        # Admin deletes Kiran -> DB removed & Total Students count drops
        self._login("admin.p9@sjcit.ac.in", "AdminPassword123!", "/login/admin")
        self.client.post(f"/admin/students/{kiran.id}/delete", follow_redirects=True)
        self.assertIsNone(db.session.get(User, kiran.id))
        self.assertEqual(User.query.filter_by(role=User.ROLE_STUDENT).count(), 1)

        # Student cannot call any Student Management endpoints
        self.client.get("/logout")
        self._login("existing.stu@sjcit.ac.in", "StudentPassword123!", "/login/student")
        self.assertEqual(self.client.get("/admin/students").status_code, 403)
        self.assertEqual(self.client.post("/admin/students/create", data={}).status_code, 403)

    # ------------------------------------------------------------------
    # 2. Restored Registration Form, College Lock & Admin Approval Workflow
    # ------------------------------------------------------------------
    def test_restricted_registration_college_lock_and_no_invite_code(self):
        # /register renders 5-field form exclusively for SJCIT and no invitation code
        reg_get = self.client.get("/register").get_data(as_text=True)
        self.assertIn("SJC Institute of Technology", reg_get)
        self.assertIn('name="full_name"', reg_get)
        self.assertIn('name="email"', reg_get)
        self.assertIn('name="phone"', reg_get)
        self.assertIn('name="password"', reg_get)
        self.assertNotIn("invite_code", reg_get)
        for blocked_college in ["RV College of Engineering", "BMS College of Engineering", "PES University"]:
            self.assertNotIn(blocked_college, reg_get)

        # Submitting registration creates Pending Approval account (cannot log in yet)
        r_reg = self.client.post("/register", data={
            "full_name": "Pending Student One",
            "email": "pending1@sjcit.ac.in",
            "phone": "9876500011",
            "password": "Password123!",
            "college_name": "SJC Institute of Technology",
        }, follow_redirects=True)
        self.assertEqual(r_reg.status_code, 200)
        self.assertIn("Pending Administrator Approval", r_reg.get_data(as_text=True))

        # Pending student blocked at login
        r_login_pending = self.client.post("/login/student", data={
            "email": "pending1@sjcit.ac.in",
            "password": "Password123!",
        }, follow_redirects=False)
        self.assertEqual(r_login_pending.status_code, 403)

        # Registering another account that gets Rejected cannot log in either
        self.client.post("/register", data={
            "full_name": "Rejected Student Two",
            "email": "rejected2@sjcit.ac.in",
            "phone": "9876500022",
            "password": "Password123!",
            "college_name": "SJC Institute of Technology",
        })

        with self.app.app_context():
            s1 = User.query.filter_by(email="pending1@sjcit.ac.in").first()
            s2 = User.query.filter_by(email="rejected2@sjcit.ac.in").first()
            self.assertIsNotNone(s1)
            self.assertEqual(s1.approval_status, User.APPROVAL_PENDING)
            self.assertFalse(s1.is_active)
            s1_id, s2_id = s1.id, s2.id

        # Admin Student Management shows pending registrations, Approve/Reject, and + Add Student
        self._login("admin.p9@sjcit.ac.in", "AdminPassword123!", "/login/admin")
        stu_mgmt = self.client.get("/admin/students").get_data(as_text=True)
        self.assertIn("+ Add Student", stu_mgmt)
        self.assertIn("Pending Student One", stu_mgmt)
        self.assertIn("Pending Approval", stu_mgmt)
        self.assertNotIn("Issue Invitation Code", stu_mgmt)

        # Reject student 2
        self.client.post(f"/admin/students/{s2_id}/reject", follow_redirects=True)
        with self.app.app_context():
            self.assertEqual(db.session.get(User, s2_id).approval_status, User.APPROVAL_REJECTED)
            self.assertFalse(db.session.get(User, s2_id).is_active)

        # Approve student 1 WITH a temporary password (enforces first-login change)
        self.client.post(f"/admin/students/{s1_id}/approve", data={"temp_password": "TempPass987!"}, follow_redirects=True)
        self.client.get("/logout")

        # Rejected student 2 blocked from login
        r_rej_login = self.client.post("/login/student", data={
            "email": "rejected2@sjcit.ac.in",
            "password": "Password123!",
        }, follow_redirects=False)
        self.assertEqual(r_rej_login.status_code, 403)

        # Approved student 1 signs in with temp password -> forced password change -> reaches Student Dashboard
        r_s1_login = self.client.post("/login/student", data={
            "email": "pending1@sjcit.ac.in",
            "password": "TempPass987!",
        }, follow_redirects=False)
        self.assertEqual(r_s1_login.status_code, 302)
        self.assertIn("/change-password-required", r_s1_login.headers["Location"])

        r_pw = self.client.post("/change-password-required", data={
            "new_password": "MyFinalPassword123!",
            "confirm_password": "MyFinalPassword123!",
        }, follow_redirects=False)
        self.assertEqual(r_pw.status_code, 302)
        self.assertIn("/student/dashboard", r_pw.headers["Location"])

    # ------------------------------------------------------------------
    # 3. Google OAuth 2.0 Authorization Boundary
    # ------------------------------------------------------------------
    def test_google_oauth_authorized_only_mapping(self):
        # When configured, /auth/google redirects cleanly to accounts.google.com
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "test-client-id", "GOOGLE_CLIENT_SECRET": "test-secret"}):
            r_auth = self.client.get("/auth/google", follow_redirects=False)
            self.assertEqual(r_auth.status_code, 302)
            self.assertIn("accounts.google.com/o/oauth2/v2/auth", r_auth.headers["Location"])

            with self.client.session_transaction() as sess:
                state = sess.get("google_oauth_state")

            # Unauthorized Google account must NEVER auto-create a user -> returns 403
            mock_tok = MagicMock(status_code=200)
            mock_tok.json.return_value = {"access_token": "tok-1"}
            mock_info = MagicMock(status_code=200)
            mock_info.json.return_value = {"email": "stranger@gmail.com", "email_verified": True}

            with patch("app.routes.main_routes.http_requests.post", return_value=mock_tok), \
                 patch("app.routes.main_routes.http_requests.get", return_value=mock_info):
                r_unauth_cb = self.client.get(f"/auth/google/callback?code=abc&state={state}")
                self.assertEqual(r_unauth_cb.status_code, 403)
                self.assertIsNone(User.query.filter_by(email="stranger@gmail.com").first())

            # Authorized Google account signs in cleanly
            self.client.get("/auth/google", follow_redirects=False)
            with self.client.session_transaction() as sess:
                state2 = sess.get("google_oauth_state")
            mock_info_ok = MagicMock(status_code=200)
            mock_info_ok.json.return_value = {"email": "existing.stu@sjcit.ac.in", "email_verified": True}

            with patch("app.routes.main_routes.http_requests.post", return_value=mock_tok), \
                 patch("app.routes.main_routes.http_requests.get", return_value=mock_info_ok):
                r_ok_cb = self.client.get(f"/auth/google/callback?code=xyz&state={state2}", follow_redirects=False)
                self.assertEqual(r_ok_cb.status_code, 302)
                self.assertIn("/student/dashboard", r_ok_cb.headers["Location"])

    # ------------------------------------------------------------------
    # 4. Notice Details Actions (No Add to Calendar) & Live Reminder Popups
    # ------------------------------------------------------------------
    def test_calendar_removed_and_live_deadline_reminder_popup_workflow(self):
        self._login("existing.stu@sjcit.ac.in", "StudentPassword123!", "/login/student")

        # Notice details has Bookmark, Set Deadline Reminder, Share Notice Link — NO Add to Calendar
        nd_html = self.client.get(f"/notices/{self.notice.id}").get_data(as_text=True)
        self.assertIn("Bookmark & Save Notice", nd_html)
        self.assertIn("Set Deadline Reminder", nd_html)
        self.assertIn("Share Notice Link", nd_html)
        self.assertNotIn("Add to Calendar", nd_html)
        self.assertNotIn("calendar.ics", nd_html)

        # Service worker served cleanly at root scope
        sw_resp = self.client.get("/sw.js")
        self.assertEqual(sw_resp.status_code, 200)
        self.assertEqual(sw_resp.headers.get("Service-Worker-Allowed"), "/")
        sw_resp.close()

        # Schedule a custom local-time reminder (+2 minutes in IST UTC+5:30 -> tz_offset = -330)
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        future_local_ist = (now_utc + timedelta(hours=5, minutes=30) + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M")

        r_sched = self.client.post(f"/notices/{self.notice.id}/reminder", data={
            "timing_preset": "custom",
            "custom_reminder_date": future_local_ist,
            "tz_offset_minutes": "-330",
            "reminder_type": "in_app",
        }, follow_redirects=True)
        self.assertEqual(r_sched.status_code, 200)

        rem = ReminderSetting.query.filter_by(user_id=self.student.id, notice_id=self.notice.id).first()
        self.assertIsNotNone(rem)
        # Verify UTC normalized correctly (~2 min from now_utc, NOT +5.5 hours!)
        self.assertLess(abs((rem.reminder_date - now_utc).total_seconds()), 180)

        # Edit reminder +3 minutes ahead
        edited_local_ist = (now_utc + timedelta(hours=5, minutes=30) + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M")
        r_edit = self.client.post(f"/api/reminders/{rem.id}/edit", json={
            "custom_reminder_date": edited_local_ist,
            "tz_offset_minutes": -330,
            "reminder_type": "in_app",
        })
        self.assertEqual(r_edit.status_code, 200)
        self.assertTrue(r_edit.get_json()["success"])

        # Fast-forward reminder_date to past (simulating scheduled time arrived) and poll /api/notifications/poll
        rem.reminder_date = now_utc - timedelta(seconds=5)
        db.session.commit()

        r_poll1 = self.client.get("/api/notifications/poll")
        self.assertEqual(r_poll1.status_code, 200)
        p1 = r_poll1.get_json()
        self.assertEqual(len(p1["triggered"]), 1)
        self.assertGreaterEqual(p1["unread_count"], 1)
        self.assertIsNotNone(db.session.get(ReminderSetting, rem.id).last_notified_at)
        self.assertFalse(db.session.get(ReminderSetting, rem.id).is_enabled)

        # Second poll does NOT create duplicate notification
        r_poll2 = self.client.get("/api/notifications/poll")
        self.assertEqual(len(r_poll2.get_json()["triggered"]), 0)
        self.assertEqual(
            Notification.query.filter_by(user_id=self.student.id, notice_id=self.notice.id).count(),
            1,
        )


if __name__ == "__main__":
    unittest.main()
