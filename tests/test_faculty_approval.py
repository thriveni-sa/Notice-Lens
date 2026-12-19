import unittest
from pathlib import Path

from app import create_app, db
from app.models import User, Category, Notice

BASE_DIR = Path(__file__).resolve().parent.parent


class FacultyAndApprovalWorkflowTests(unittest.TestCase):
    """End-to-end verification of Admin, Faculty, and Student RBAC + Notice Approval workflow."""

    def setUp(self):
        self.app = create_app("testing")
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

        self.admin = User(
            full_name="Main Admin",
            email="admin@sjcit.ac.in",
            role=User.ROLE_ADMIN,
            college_name="SJC Institute of Technology",
            password="AdminPassword123!",
            is_active=True,
            approval_status=User.APPROVAL_APPROVED,
        )
        self.student = User(
            full_name="Test Student",
            email="student@sjcit.ac.in",
            role=User.ROLE_STUDENT,
            student_id="1SJ22CS001",
            college_name="SJC Institute of Technology",
            department="CSE",
            password="StudentPassword123!",
            is_active=True,
            approval_status=User.APPROVAL_APPROVED,
        )
        self.cat = Category(category_name="Exams", description="Examination schedules")
        db.session.add_all([self.admin, self.student, self.cat])
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def _login(self, email: str, password: str, path: str = "/login"):
        return self.client.post(path, data={"email": email, "password": password}, follow_redirects=False)

    def _logout(self):
        self.client.get("/logout")

    def test_admin_faculty_lifecycle_and_login(self):
        self._login("admin@sjcit.ac.in", "AdminPassword123!")

        # Admin creates faculty account
        resp = self.client.post(
            "/admin/faculty/create",
            data={
                "full_name": "Prof. Kavitha Rao",
                "email": "kavitha@sjcit.ac.in",
                "department": "CSE",
                "designation": "Assistant Professor",
                "temp_password": "TempPassword123!",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        fac = User.query.filter_by(email="kavitha@sjcit.ac.in").first()
        self.assertIsNotNone(fac)
        self.assertTrue(fac.is_faculty)
        self.assertTrue(fac.must_change_password)

        # Admin edits faculty
        edit_resp = self.client.post(
            f"/admin/faculty/{fac.id}/edit",
            data={
                "full_name": "Dr. Kavitha Rao",
                "department": "ISE",
                "designation": "Associate Professor",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        db.session.refresh(fac)
        self.assertEqual(fac.full_name, "Dr. Kavitha Rao")
        self.assertEqual(fac.department, "ISE")

        # Admin deactivates faculty -> faculty cannot log in
        self.client.post(f"/admin/faculty/{fac.id}/toggle-status", follow_redirects=True)
        db.session.refresh(fac)
        self.assertFalse(fac.is_active)
        self._logout()

        blocked = self._login("kavitha@sjcit.ac.in", "TempPassword123!")
        self.assertEqual(blocked.status_code, 403)

        # Admin reactivates faculty
        self._login("admin@sjcit.ac.in", "AdminPassword123!")
        self.client.post(f"/admin/faculty/{fac.id}/toggle-status", follow_redirects=True)
        db.session.refresh(fac)
        self.assertTrue(fac.is_active)
        # Clear must_change_password for login routing test
        fac.must_change_password = False
        db.session.commit()
        self._logout()

        fac_login = self._login("kavitha@sjcit.ac.in", "TempPassword123!")
        self.assertEqual(fac_login.status_code, 302)
        self.assertIn("/faculty/dashboard", fac_login.headers["Location"])
        self._logout()

        # Shared /login/student page redirects faculty -> /faculty/dashboard and student -> /student/dashboard
        shared_fac = self._login("kavitha@sjcit.ac.in", "TempPassword123!", path="/login/student")
        self.assertEqual(shared_fac.status_code, 302)
        self.assertIn("/faculty/dashboard", shared_fac.headers["Location"])
        self._logout()

        shared_stu = self._login("student@sjcit.ac.in", "StudentPassword123!", path="/login/student")
        self.assertEqual(shared_stu.status_code, 302)
        self.assertIn("/student/dashboard", shared_stu.headers["Location"])

        # Admin deletes faculty
        self._logout()
        self._login("admin@sjcit.ac.in", "AdminPassword123!")
        self.client.post(f"/admin/faculty/{fac.id}/delete", follow_redirects=True)
        self.assertIsNone(User.query.filter_by(email="kavitha@sjcit.ac.in").first())

    def test_faculty_submission_approval_and_rejection_workflow(self):
        fac1 = User(
            full_name="Prof. One",
            email="fac1@sjcit.ac.in",
            role=User.ROLE_FACULTY,
            department="CSE",
            password="FacPassword123!",
            is_active=True,
            approval_status=User.APPROVAL_APPROVED,
        )
        fac2 = User(
            full_name="Prof. Two",
            email="fac2@sjcit.ac.in",
            role=User.ROLE_FACULTY,
            department="ECE",
            password="FacPassword123!",
            is_active=True,
            approval_status=User.APPROVAL_APPROVED,
        )
        db.session.add_all([fac1, fac2])
        db.session.commit()

        # Faculty 1 submits a notice trying to sneak status=published & approval_status=approved
        self._login("fac1@sjcit.ac.in", "FacPassword123!")
        sub = self.client.post(
            "/faculty/notices/create",
            data={
                "title": "Internal Assessment 2 Schedule",
                "description": "IA-2 starts next Monday.",
                "department": "CSE",
                "category_id": str(self.cat.id),
                "status": "published",
                "approval_status": "approved",
            },
            follow_redirects=True,
        )
        self.assertEqual(sub.status_code, 200)
        notice = Notice.query.filter_by(title="Internal Assessment 2 Schedule").first()
        self.assertIsNotNone(notice)
        self.assertEqual(notice.status, Notice.STATUS_DRAFT)
        self.assertEqual(notice.approval_status, Notice.APPROVAL_PENDING)
        self.assertEqual(notice.uploaded_by, fac1.id)

        # Faculty 1 can edit own pending notice
        edit_own = self.client.post(
            f"/faculty/notices/{notice.id}/edit",
            data={"title": "Internal Assessment 2 Updated", "description": "Revised room list", "department": "CSE"},
            follow_redirects=True,
        )
        self.assertEqual(edit_own.status_code, 200)
        db.session.refresh(notice)
        self.assertEqual(notice.title, "Internal Assessment 2 Updated")

        # Faculty 1 cannot access admin routes or approve notices
        self.assertEqual(self.client.get("/admin/faculty").status_code, 403)
        self.assertEqual(self.client.get("/admin/approvals").status_code, 403)
        self.assertEqual(self.client.post(f"/admin/approvals/{notice.id}/approve").status_code, 403)

        # Faculty 2 cannot edit or delete Faculty 1's notice
        self._logout()
        self._login("fac2@sjcit.ac.in", "FacPassword123!")
        self.assertEqual(self.client.get(f"/faculty/notices/{notice.id}/edit").status_code, 403)
        self.assertEqual(self.client.post(f"/faculty/notices/{notice.id}/delete").status_code, 403)

        # Student cannot see pending notice or access faculty/admin portals
        self._logout()
        self._login("student@sjcit.ac.in", "StudentPassword123!")
        self.assertEqual(self.client.get("/faculty/dashboard").status_code, 403)
        self.assertEqual(self.client.get("/admin/faculty").status_code, 403)
        self.assertEqual(self.client.get("/admin/approvals").status_code, 403)
        self.assertEqual(self.client.get(f"/notices/{notice.id}").status_code, 404)
        api_notices = self.client.get("/api/notices").get_json()["data"]
        self.assertFalse(any(n["id"] == notice.id for n in api_notices))

        # Main Admin rejects notice with reason -> still hidden from students
        self._logout()
        self._login("admin@sjcit.ac.in", "AdminPassword123!")
        rej = self.client.post(
            f"/admin/approvals/{notice.id}/reject",
            data={"rejection_reason": "Please attach signed timetable PDF."},
            follow_redirects=True,
        )
        self.assertEqual(rej.status_code, 200)
        db.session.refresh(notice)
        self.assertEqual(notice.approval_status, Notice.APPROVAL_REJECTED)
        self.assertEqual(notice.status, Notice.STATUS_DRAFT)
        self.assertIn("signed timetable", notice.rejection_reason)

        # Main Admin approves notice -> now published & visible to students
        app_resp = self.client.post(f"/admin/approvals/{notice.id}/approve", follow_redirects=True)
        self.assertEqual(app_resp.status_code, 200)
        db.session.refresh(notice)
        self.assertEqual(notice.approval_status, Notice.APPROVAL_APPROVED)
        self.assertEqual(notice.status, Notice.STATUS_PUBLISHED)
        self.assertIsNone(notice.rejection_reason)

        # Faculty 1 can no longer delete an approved notice
        self._logout()
        self._login("fac1@sjcit.ac.in", "FacPassword123!")
        self.client.post(f"/faculty/notices/{notice.id}/delete", follow_redirects=True)
        self.assertIsNotNone(db.session.get(Notice, notice.id))

        # Student CAN now see the approved & published notice
        self._logout()
        self._login("student@sjcit.ac.in", "StudentPassword123!")
        self.assertEqual(self.client.get(f"/notices/{notice.id}").status_code, 200)
        api_notices_after = self.client.get("/api/notices").get_json()["data"]
        self.assertTrue(any(n["id"] == notice.id for n in api_notices_after))

    def test_supabase_migration_011_contains_rls_and_approval_schema(self):
        sql = (BASE_DIR / "supabase" / "migrations" / "011_faculty_role_and_notice_approval.sql").read_text(encoding="utf-8")
        for expected in (
            "CHECK (role IN ('admin', 'faculty', 'student'))",
            "approval_status VARCHAR(20) NOT NULL DEFAULT 'approved'",
            "rejection_reason TEXT",
            "reviewed_by UUID",
            "private.is_approved_faculty()",
            "protect_notice_approval_columns()",
            "notices_select_by_role",
            "notices_insert_admin_or_faculty",
            "notices_update_admin_or_faculty_pending",
            "notices_delete_admin_or_faculty_pending",
            "storage_faculty_upload_documents",
        ):
            self.assertIn(expected, sql)

        # Ensure PostgREST uploader embed is disambiguated against reviewed_by FK (prevents PGRST201 500)
        notices_svc = (BASE_DIR / "app" / "services" / "supabase_notices.py").read_text(encoding="utf-8")
        self.assertIn("uploader:profiles!notices_uploaded_by_fkey(id, full_name, role)", notices_svc)


if __name__ == "__main__":
    unittest.main()
