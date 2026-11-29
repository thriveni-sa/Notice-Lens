"""
Phase 7 Verification Suite for NoticeLens:
Tests complete frontend-backend integration, real analytics, category CRUD,
student & admin settings/profiles, and security isolation for unpublished notices & uploads.
"""
import io
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from PIL import Image

from app import create_app, db
from app.models import User, Category, Notice, ReminderSetting, Notification
from app.services import notification_service


class Phase7IntegrationAndSecurityTestCase(unittest.TestCase):
    """Comprehensive tests for Phase 7 fixes and security requirements."""

    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp(prefix="noticelens_p7_")
        cls.upload_dir = Path(cls.test_dir) / "uploads"
        cls.upload_dir.mkdir(parents=True, exist_ok=True)
        os.environ["UPLOAD_FOLDER"] = str(cls.upload_dir)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.test_dir, ignore_errors=True)

    def setUp(self):
        self.app = create_app("testing")
        self.app.config["UPLOAD_FOLDER"] = str(self.upload_dir)
        self.app_ctx = self.app.app_context()
        self.app_ctx.push()
        db.create_all()

        self.admin = User(
            full_name="Chief Admin",
            email="admin.p7@college.edu",
            password="AdminPass123!",
            role=User.ROLE_ADMIN,
            department="Administration",
        )
        self.student = User(
            full_name="Test Student",
            email="student.p7@college.edu",
            password="StudentPass123!",
            role=User.ROLE_STUDENT,
            student_id="23SJC777",
            department="Computer Science",
            academic_year="3rd Year",
        )
        self.cat_exam = Category(category_name="Examinations", description="Exam notices")
        self.cat_event = Category(category_name="College Events", description="Campus events")
        db.session.add_all([self.admin, self.student, self.cat_exam, self.cat_event])
        db.session.flush()

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        self.pub_notice = Notice(
            title="Published Exam Circular",
            description="Exam schedule released",
            category_id=self.cat_exam.id,
            department="CSE",
            event_date=now + timedelta(days=5),
            deadline=now + timedelta(days=3),
            stored_filename="pub_notice.png",
            file_type="png",
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin.id,
        )
        self.draft_notice = Notice(
            title="Confidential Draft Circular",
            description="Draft content not yet approved",
            category_id=self.cat_event.id,
            department="ECE",
            event_date=now + timedelta(days=8),
            deadline=now + timedelta(days=6),
            stored_filename="secret_draft.png",
            file_type="png",
            status=Notice.STATUS_DRAFT,
            uploaded_by=self.admin.id,
        )
        db.session.add_all([self.pub_notice, self.draft_notice])
        db.session.commit()

        # Write real PNG files to upload_dir
        for fname in ("pub_notice.png", "secret_draft.png"):
            img = Image.new("RGB", (60, 40), color="white")
            img.save(self.upload_dir / fname, format="PNG")

        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_ctx.pop()

    def _login(self, email, password):
        return self.client.post("/login", data={"email": email, "password": password}, follow_redirects=True)

    def test_admin_dashboard_uses_real_db_stats_and_analytics(self):
        """Admin dashboard must display real DB counts and real category analytics."""
        self._login("admin.p7@college.edu", "AdminPass123!")
        resp = self.client.get("/admin/dashboard?range=all")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertNotIn("2,340", html)
        self.assertNotIn("32% of total notices", html)
        self.assertIn("Published Exam Circular", html)
        self.assertIn("Confidential Draft Circular", html)
        self.assertIn("50% (1)", html)

    def test_admin_category_management_and_crud(self):
        """GET /admin/categories renders counts safely; create, edit, and delete work end-to-end."""
        self._login("admin.p7@college.edu", "AdminPass123!")

        r_list = self.client.get("/admin/categories")
        self.assertEqual(r_list.status_code, 200)
        self.assertIn("Examinations", r_list.get_data(as_text=True))

        r_create = self.client.post("/admin/categories/create", data={
            "category_name": "Scholarships",
            "description": "Merit and need-based scholarships"
        }, follow_redirects=True)
        self.assertEqual(r_create.status_code, 200)
        self.assertIn("Scholarships", r_create.get_data(as_text=True))

        created = Category.query.filter_by(category_name="Scholarships").first()
        self.assertIsNotNone(created)

        r_edit = self.client.post(f"/admin/categories/{created.id}/edit", data={
            "category_name": "Fellowships",
            "description": "Updated description"
        }, follow_redirects=True)
        self.assertEqual(r_edit.status_code, 200)
        self.assertEqual(db.session.get(Category, created.id).category_name, "Fellowships")

        r_del = self.client.post(f"/admin/categories/{created.id}/delete", follow_redirects=True)
        self.assertEqual(r_del.status_code, 200)
        self.assertIsNone(db.session.get(Category, created.id))

    def test_admin_notices_category_filter_and_settings_diagnostics(self):
        """Admin notices category filter and live admin settings diagnostics work cleanly."""
        self._login("admin.p7@college.edu", "AdminPass123!")

        r_filt = self.client.get("/admin/notices?category=Events")
        self.assertEqual(r_filt.status_code, 200)
        html_f = r_filt.get_data(as_text=True)
        self.assertIn("Confidential Draft Circular", html_f)
        self.assertNotIn("Published Exam Circular", html_f)

        # Create orphan file and verify diagnostics + cleanup
        orphan = self.upload_dir / "orphan_leftover.pdf"
        orphan.write_bytes(b"%PDF-1.4\n%%EOF\n")
        r_set = self.client.get("/admin/settings")
        self.assertEqual(r_set.status_code, 200)
        html_s = r_set.get_data(as_text=True)
        self.assertIn("1 orphaned", html_s)
        self.assertNotIn(self.app.config["SECRET_KEY"], html_s)

        r_clean = self.client.post("/admin/settings/cleanup-orphans", follow_redirects=True)
        self.assertEqual(r_clean.status_code, 200)
        self.assertFalse(orphan.exists())

    def test_student_and_admin_profile_settings_and_password_change(self):
        """Student settings, alert opt-out, and student/admin password changes persist cleanly."""
        self._login("student.p7@college.edu", "StudentPass123!")

        # Opt out of in-app alerts
        r_pref = self.client.post("/student/settings", data={
            "email_notifications_enabled": "on"
        }, follow_redirects=True)
        self.assertEqual(r_pref.status_code, 200)
        refreshed = db.session.get(User, self.student.id)
        self.assertFalse(refreshed.in_app_alerts_enabled)
        self.assertTrue(refreshed.email_notifications_enabled)

        # Verify opt-out suppresses new in-app deadline notification creation
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        db.session.add(ReminderSetting(
            user_id=self.student.id,
            notice_id=self.pub_notice.id,
            reminder_date=now - timedelta(minutes=5),
            reminder_type="in_app",
            is_enabled=True,
        ))
        db.session.commit()
        created = notification_service.generate_reminders_and_alerts(user_id=self.student.id, now=now)
        self.assertEqual(len(created), 0)

        # Wrong current password rejected
        r_bad_pw = self.client.post("/student/settings/password", data={
            "current_password": "WrongPassword!",
            "new_password": "NewPassword123!",
            "confirm_password": "NewPassword123!",
        }, follow_redirects=True)
        self.assertIn("Current password is incorrect", r_bad_pw.get_data(as_text=True))

        # Valid password update succeeds
        r_ok_pw = self.client.post("/student/settings/password", data={
            "current_password": "StudentPass123!",
            "new_password": "NewStudentPass456!",
            "confirm_password": "NewStudentPass456!",
        }, follow_redirects=True)
        self.assertIn("updated securely", r_ok_pw.get_data(as_text=True))
        self.assertTrue(db.session.get(User, self.student.id).check_password("NewStudentPass456!"))

        # Admin profile update
        self.client.get("/logout")
        self._login("admin.p7@college.edu", "AdminPass123!")
        r_adm = self.client.post("/admin/profile", data={
            "full_name": "Updated Admin Name",
            "department": "Registrar Office",
            "phone": "+91 98765 11111",
        }, follow_redirects=True)
        self.assertEqual(r_adm.status_code, 200)
        adm = db.session.get(User, self.admin.id)
        self.assertEqual(adm.full_name, "Updated Admin Name")
        self.assertEqual(adm.department, "Registrar Office")

    def test_unpublished_notice_and_spoofed_upload_security(self):
        """Students/public cannot view unpublished drafts or upload spoofed file bytes."""
        # Unauthenticated cannot access draft details, draft attachment, or draft ICS
        self.assertEqual(self.client.get(f"/notices/{self.draft_notice.id}").status_code, 404)
        self.assertEqual(self.client.get(f"/notices/{self.draft_notice.id}/calendar.ics").status_code, 404)
        self.assertEqual(self.client.get("/uploads/secret_draft.png").status_code, 404)

        # Student also blocked from unpublished notice & bookmarking draft
        self._login("student.p7@college.edu", "StudentPass123!")
        self.assertEqual(self.client.get(f"/notices/{self.draft_notice.id}").status_code, 404)
        self.assertEqual(self.client.get("/uploads/secret_draft.png").status_code, 404)
        r_save = self.client.post(f"/api/notices/{self.draft_notice.id}/toggle-save")
        self.assertEqual(r_save.status_code, 404)

        # Public CAN view published attachment and notice + baseline security headers exist
        pub_resp = self.client.get(f"/notices/{self.pub_notice.id}")
        self.assertEqual(pub_resp.status_code, 200)
        self.assertEqual(pub_resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(pub_resp.headers.get("X-Frame-Options"), "SAMEORIGIN")
        pub_file = self.client.get("/uploads/pub_notice.png")
        self.assertEqual(pub_file.status_code, 200)
        pub_file.close()

        # Admin CAN view draft attachment and notice
        self.client.get("/logout")
        self._login("admin.p7@college.edu", "AdminPass123!")
        self.assertEqual(self.client.get(f"/notices/{self.draft_notice.id}").status_code, 200)
        draft_file = self.client.get("/uploads/secret_draft.png")
        self.assertEqual(draft_file.status_code, 200)
        draft_file.close()

        # Spoofed HTML payload renamed as .png must be rejected
        spoofed = io.BytesIO(b"<html><script>alert(1)</script></html>")
        r_bad_upload = self.client.post("/admin/notices/create", data={
            "title": "Spoofed Image",
            "notice_file": (spoofed, "evil.png"),
        }, content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("do not match", r_bad_upload.get_data(as_text=True))
        self.assertIsNone(Notice.query.filter_by(title="Spoofed Image").first())


if __name__ == "__main__":
    unittest.main()
