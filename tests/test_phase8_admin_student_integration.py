"""
Phase 8 Cross-Role Integration Test Suite: Admin Module + Student Module.
Verifies authentication separation, RBAC boundaries, dynamic publishing,
edits, archiving/deletion visibility rules, shared categories, bookmarks,
reminders/notifications, preferences isolation, and live Admin analytics.
"""
import io
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import create_app, db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting, Notification


class Phase8AdminStudentIntegrationTestCase(unittest.TestCase):
    """Comprehensive cross-role Admin <-> Student integration test suite."""

    def setUp(self):
        self.app = create_app("testing")
        self.upload_dir = Path(tempfile.mkdtemp(prefix="noticelens_p8_"))
        self.app.config["UPLOAD_FOLDER"] = str(self.upload_dir)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

        self.cat_exam = Category(category_name="Examinations")
        self.cat_events = Category(category_name="College Events")
        db.session.add_all([self.cat_exam, self.cat_events])
        db.session.commit()

        self.admin = User(
            full_name="Phase8 Admin",
            email="admin.p8@college.edu",
            role=User.ROLE_ADMIN,
            department="Academic Affairs",
            designation="Dean",
            password="AdminPass123!",
        )
        self.student = User(
            full_name="Phase8 Student",
            email="student.p8@college.edu",
            role=User.ROLE_STUDENT,
            student_id="1SJ22CS099",
            department="CSE",
            academic_year="3rd Year",
            interests="Examinations",
            password="StudentPass123!",
        )
        db.session.add_all([self.admin, self.student])
        db.session.commit()

        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        shutil.rmtree(self.upload_dir, ignore_errors=True)

    def _login(self, email: str, password: str, endpoint: str = "/login"):
        return self.client.post(
            endpoint,
            data={"email": email, "password": password},
            follow_redirects=False,
        )

    def _logout(self):
        return self.client.get("/logout", follow_redirects=False)

    # ------------------------------------------------------------------
    # 1. Role-Based Auth, Session Isolation & Access Control (Req 1, 2, 3, 11)
    # ------------------------------------------------------------------
    def test_role_based_login_logout_and_strict_rbac(self):
        # Student cannot log into /login/admin
        r_wrong_portal = self._login("student.p8@college.edu", "StudentPass123!", "/login/admin")
        self.assertEqual(r_wrong_portal.status_code, 403)

        # Student logs into /login/student -> student dashboard
        r_stu = self._login("student.p8@college.edu", "StudentPass123!", "/login/student")
        self.assertEqual(r_stu.status_code, 302)
        self.assertIn("/student/dashboard", r_stu.headers["Location"])

        # All Admin GET & API & POST endpoints reject Student with 403
        for path in [
            "/admin/dashboard",
            "/admin/notices/all",
            "/admin/notices",
            "/admin/categories",
            "/admin/profile",
            "/admin/settings",
            "/admin/settings/export",
            "/api/admin/analytics",
        ]:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 403, f"Expected 403 on GET {path} for student")

        for post_path, payload in [
            ("/admin/notices/manual", {"title": "Unauthorized"}),
            ("/admin/categories/create", {"category_name": "Rogue"}),
            ("/admin/profile", {"full_name": "Hacked"}),
            ("/admin/settings/preferences", {"theme_preference": "dark"}),
            ("/admin/settings/clear-cache", {}),
        ]:
            resp = self.client.post(post_path, data=payload)
            self.assertEqual(resp.status_code, 403, f"Expected 403 on POST {post_path} for student")

        # Student logout redirects to standard /login
        r_stu_out = self._logout()
        self.assertEqual(r_stu_out.status_code, 302)
        self.assertTrue(r_stu_out.headers["Location"].endswith("/login"))

        # Admin logs into /login/admin -> records last_login_at & reaches admin dashboard
        r_adm = self._login("admin.p8@college.edu", "AdminPass123!", "/login/admin")
        self.assertEqual(r_adm.status_code, 302)
        self.assertIn("/admin/dashboard", r_adm.headers["Location"])
        refreshed_admin = db.session.get(User, self.admin.id)
        self.assertIsNotNone(refreshed_admin.last_login_at)

        # Student-only interest action rejects Admin with 403
        r_int = self.client.post("/api/student/interests", json={"interests": ["Examinations"]})
        self.assertEqual(r_int.status_code, 403)

        # Admin logout redirects to /login/admin and terminates session
        r_adm_out = self._logout()
        self.assertEqual(r_adm_out.status_code, 302)
        self.assertIn("/login/admin", r_adm_out.headers["Location"])
        self.assertEqual(self.client.get("/admin/dashboard", follow_redirects=False).status_code, 302)

    # ------------------------------------------------------------------
    # 2. End-to-End Notice Lifecycle Across Admin & Student (Req 4, 5, 6, 8, 9, 10, 12)
    # ------------------------------------------------------------------
    def test_admin_publish_edit_archive_and_delete_propagate_to_student_and_analytics(self):
        self._login("admin.p8@college.edu", "AdminPass123!", "/login/admin")

        future_date_str = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%d")

        # Admin publishes notice via Manage Notices
        r_create = self.client.post("/admin/notices/manual", data={
            "title": "Integration Exam Circular",
            "category_id": self.cat_exam.id,
            "status": "published",
            "publish_date": future_date_str,
            "description": "Report to Main Exam Hall with hall ticket.",
        }, follow_redirects=True)
        self.assertEqual(r_create.status_code, 200)

        notice = Notice.query.filter_by(title="Integration Exam Circular").first()
        self.assertIsNotNone(notice)
        notice_id = notice.id

        # Admin dashboard stats & analytics API reflect real DB counts
        r_dash = self.client.get("/admin/dashboard")
        self.assertEqual(r_dash.status_code, 200)
        r_ana = self.client.get("/api/admin/analytics")
        self.assertEqual(r_ana.status_code, 200)
        ana_json = r_ana.get_json()
        self.assertTrue(ana_json["success"])
        self.assertEqual(ana_json["analytics"]["total"], 1)
        self.assertEqual(ana_json["analytics"]["top_category"], "Examinations")

        # Switch to Student: notice appears dynamically across dashboard, list, details, ICS, and API
        self._logout()
        self._login("student.p8@college.edu", "StudentPass123!", "/login/student")

        self.assertIn("Integration Exam Circular", self.client.get("/student/dashboard").get_data(as_text=True))
        self.assertIn("Integration Exam Circular", self.client.get("/student/notices").get_data(as_text=True))
        self.assertEqual(self.client.get(f"/notices/{notice_id}").status_code, 200)
        ics_resp = self.client.get(f"/notices/{notice_id}/calendar.ics")
        self.assertEqual(ics_resp.status_code, 200)
        ics_resp.close()
        api_titles = [n["title"] for n in self.client.get("/api/notices").get_json()["data"]]
        self.assertIn("Integration Exam Circular", api_titles)

        # Student bookmarks notice and sets a reminder
        r_save = self.client.post(f"/api/notices/{notice_id}/toggle-save")
        self.assertTrue(r_save.get_json()["saved"])

        r_rem = self.client.post(f"/notices/{notice_id}/reminder", data={
            "timing_preset": "1d",
            "reminder_type": "in_app",
        }, follow_redirects=True)
        self.assertEqual(r_rem.status_code, 200)
        self.assertIn("Integration Exam Circular", self.client.get("/student/saved").get_data(as_text=True))
        self.assertIn("Integration Exam Circular", self.client.get("/student/reminders").get_data(as_text=True))

        # Admin edits notice title & category -> updates reflect immediately on Student side
        self._logout()
        self._login("admin.p8@college.edu", "AdminPass123!", "/login/admin")
        r_edit = self.client.post(f"/admin/notices/{notice_id}/manage-update", data={
            "title": "Updated Integration Circular",
            "category_id": self.cat_events.id,
            "status": "published",
            "publish_date": future_date_str,
            "description": "Venue shifted to Auditorium.",
        }, follow_redirects=True)
        self.assertEqual(r_edit.status_code, 200)

        self._logout()
        self._login("student.p8@college.edu", "StudentPass123!", "/login/student")
        self.assertIn("Updated Integration Circular", self.client.get("/student/notices").get_data(as_text=True))
        self.assertIn("Updated Integration Circular", self.client.get("/student/saved").get_data(as_text=True))
        self.assertIn("Updated Integration Circular", self.client.get("/student/reminders").get_data(as_text=True))
        self.assertIn("Venue shifted to Auditorium.", self.client.get(f"/notices/{notice_id}").get_data(as_text=True))

        # Admin archives notice -> retained in DB & admin All Notices, hidden from ALL student endpoints
        self._logout()
        self._login("admin.p8@college.edu", "AdminPass123!", "/login/admin")
        self.client.post(f"/admin/notices/{notice_id}/archive", follow_redirects=True)
        self.assertEqual(db.session.get(Notice, notice_id).status, Notice.STATUS_ARCHIVED)
        self.assertIn("Updated Integration Circular", self.client.get("/admin/notices/all?status=archived").get_data(as_text=True))

        self._logout()
        self._login("student.p8@college.edu", "StudentPass123!", "/login/student")
        self.assertEqual(self.client.get(f"/notices/{notice_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/notices/{notice_id}/calendar.ics").status_code, 404)
        self.assertEqual(self.client.post(f"/api/notices/{notice_id}/toggle-save").status_code, 404)
        self.assertNotIn("Updated Integration Circular", self.client.get("/student/notices").get_data(as_text=True))
        self.assertNotIn("Updated Integration Circular", self.client.get("/student/saved").get_data(as_text=True))
        self.assertNotIn("Updated Integration Circular", self.client.get("/student/reminders").get_data(as_text=True))
        self.assertNotIn("Updated Integration Circular", self.client.get("/student/dashboard").get_data(as_text=True))

        # Admin unarchives -> intact bookmark & reminder reappear cleanly without duplicates
        self._logout()
        self._login("admin.p8@college.edu", "AdminPass123!", "/login/admin")
        self.client.post(f"/admin/notices/{notice_id}/archive", follow_redirects=True)
        self.assertEqual(db.session.get(Notice, notice_id).status, Notice.STATUS_PUBLISHED)

        self._logout()
        self._login("student.p8@college.edu", "StudentPass123!", "/login/student")
        self.assertIn("Updated Integration Circular", self.client.get("/student/saved").get_data(as_text=True))
        self.assertIn("Updated Integration Circular", self.client.get("/student/reminders").get_data(as_text=True))
        self.assertEqual(SavedNotice.query.filter_by(user_id=self.student.id, notice_id=notice_id).count(), 1)

        # Admin permanently deletes notice -> cascades bookmarks & reminders cleanly
        self._logout()
        self._login("admin.p8@college.edu", "AdminPass123!", "/login/admin")
        self.client.post(f"/admin/notices/{notice_id}/delete", follow_redirects=True)
        self.assertIsNone(db.session.get(Notice, notice_id))
        self.assertEqual(SavedNotice.query.filter_by(notice_id=notice_id).count(), 0)
        self.assertEqual(ReminderSetting.query.filter_by(notice_id=notice_id).count(), 0)
        self.assertEqual(Notification.query.filter_by(notice_id=notice_id).count(), 0)

    # ------------------------------------------------------------------
    # 3. Category Consistency & Settings Isolation (Req 7, 8, 12)
    # ------------------------------------------------------------------
    def test_shared_categories_and_role_preference_isolation(self):
        self._login("admin.p8@college.edu", "AdminPass123!", "/login/admin")

        # Admin enables dark mode & mutes alerts, creates new shared category + publishes notice in it
        self.client.post("/admin/settings/preferences", json={
            "notifications_enabled": False,
            "theme_preference": "dark",
        })
        self.client.post("/admin/categories/create", data={
            "category_name": "Research Grants",
            "description": "Faculty and student R&D funding circulars.",
        }, follow_redirects=True)

        grant_cat = Category.query.filter_by(category_name="Research Grants").first()
        self.assertIsNotNone(grant_cat)

        self.client.post("/admin/notices/manual", data={
            "title": "Undergraduate Research Grant 2026",
            "category_id": grant_cat.id,
            "status": "published",
            "publish_date": "2026-11-30",
            "description": "Apply before closing window.",
        }, follow_redirects=True)

        # Student sees shared new category + notice, keeps Light UI & independent preferences
        self._logout()
        self._login("student.p8@college.edu", "StudentPass123!", "/login/student")

        cat_html = self.client.get("/student/categories").get_data(as_text=True)
        self.assertIn("Research Grants", cat_html)
        self.assertNotIn("admin-dark-theme", cat_html)

        filtered_html = self.client.get("/student/notices?category=Research+Grants").get_data(as_text=True)
        self.assertIn("Undergraduate Research Grant 2026", filtered_html)

        # Student updates own settings -> does not overwrite Admin preferences
        self.client.post("/student/settings", data={"in_app_alerts_enabled": "on"}, follow_redirects=True)
        self.assertTrue(db.session.get(User, self.student.id).in_app_alerts_enabled)
        self.assertFalse(db.session.get(User, self.admin.id).in_app_alerts_enabled)
        self.assertEqual(db.session.get(User, self.admin.id).theme_preference, "dark")


if __name__ == "__main__":
    unittest.main()
