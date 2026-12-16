"""
Phase 2 Tests: Supabase Authentication, Server-Side JWT Verification & RBAC.
Covers both isolated Flask route/session unit tests and live Supabase Auth + RLS checks.
"""
import os
import unittest
import uuid
from unittest.mock import patch
from app import create_app, db
from app.services.supabase_auth import (
    SupabaseUserProxy,
    authenticate_with_supabase,
    register_student_account,
    sign_out_supabase,
)
from app.services.supabase_client import (
    get_supabase_admin_client,
    get_supabase_user_client,
    is_supabase_configured,
)


def _make_proxy(role="student", approval_status="approved", is_active=True, must_change=False):
    uid = str(uuid.uuid4())
    return SupabaseUserProxy(
        {
            "id": uid,
            "full_name": "Test Admin" if role == "admin" else "Test Student",
            "email": f"{role}@college.edu",
            "role": role,
            "approval_status": approval_status,
            "is_active": is_active,
            "must_change_password": must_change,
            "college_name": "SJC Institute of Technology",
            "department": "Computer Science",
        },
        access_token="mock.jwt.token",
    )


class SupabaseAuthUnitTestCase(unittest.TestCase):
    """Isolated Flask auth & RBAC tests with Supabase backend mode enabled via mocks."""

    def setUp(self):
        self.app = create_app("testing")
        self.app.config["USE_SUPABASE_BACKEND"] = True
        self.app.config["SUPABASE_URL"] = "https://example.supabase.co"
        self.app.config["SUPABASE_PUBLISHABLE_KEY"] = "sb_publishable_test"
        self.app.config["SUPABASE_SERVICE_ROLE_KEY"] = "sb_secret_test"
        with self.app.app_context():
            db.create_all()
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    @patch("app.routes.main_routes.register_student_account")
    def test_student_registration_ignores_client_role_and_enters_pending(self, mock_reg):
        mock_reg.return_value = (True, None, {"role": "student", "approval_status": "pending"}, 201)
        resp = self.client.post(
            "/register",
            data={
                "full_name": "Ravi Kumar",
                "email": "ravi@sjcit.ac.in",
                "phone": "9876543210",
                "college_name": "SJC Institute of Technology",
                "password": "Password123!",
                "role": "admin",  # Attempted privilege escalation from form
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("submitted=1", resp.location)
        mock_reg.assert_called_once()
        cleaned_arg = mock_reg.call_args[0][0]
        self.assertNotIn("role", cleaned_arg)

    @patch("app.routes.main_routes.supabase_portal")
    @patch("app.routes.main_routes.supabase_notices")
    @patch("app.services.supabase_auth.resolve_authenticated_profile")
    @patch("app.routes.main_routes.authenticate_with_supabase")
    def test_student_login_and_admin_route_blocked(self, mock_auth, mock_resolve, mock_notices, mock_portal):
        mock_notices.list_categories.return_value = []
        mock_notices.search_and_filter_notices.return_value = []
        mock_notices.list_notices.return_value = []
        mock_portal.list_saved_notices.return_value = []
        mock_portal.list_student_reminders.return_value = []
        mock_portal.list_notifications.return_value = []
        mock_portal.generate_due_reminders_and_alerts.return_value = []

        student = _make_proxy(role="student")
        mock_auth.return_value = (student, "stu.jwt", "stu.refresh", None, 200)
        mock_resolve.return_value = (student, "stu.jwt", "stu.refresh")

        resp = self.client.post(
            "/login/student",
            data={"email": "student@college.edu", "password": "StudentPassword123!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/student/dashboard", resp.location)

        stu_dash = self.client.get("/student/dashboard")
        self.assertEqual(stu_dash.status_code, 200)

        adm_dash = self.client.get("/admin/dashboard")
        self.assertEqual(adm_dash.status_code, 403)

    @patch("app.routes.main_routes.supabase_notices")
    @patch("app.services.supabase_auth.resolve_authenticated_profile")
    @patch("app.routes.main_routes.authenticate_with_supabase")
    def test_admin_login_allows_admin_dashboard(self, mock_auth, mock_resolve, mock_notices):
        mock_notices.list_notices.return_value = []
        mock_notices.list_categories.return_value = []
        mock_notices.count_students_admin.return_value = 0

        admin = _make_proxy(role="admin")
        mock_auth.return_value = (admin, "adm.jwt", "adm.refresh", None, 200)
        mock_resolve.return_value = (admin, "adm.jwt", "adm.refresh")

        resp = self.client.post(
            "/login/admin",
            data={"email": "admin@college.edu", "password": "AdminPassword123!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin/dashboard", resp.location)

        adm_dash = self.client.get("/admin/dashboard")
        self.assertEqual(adm_dash.status_code, 200)

    @patch("app.routes.main_routes.authenticate_with_supabase")
    def test_invalid_login_rejected(self, mock_auth):
        mock_auth.return_value = (None, None, None, "Invalid email address or password.", 401)
        resp = self.client.post(
            "/login",
            data={"email": "wrong@college.edu", "password": "badpassword"},
        )
        self.assertEqual(resp.status_code, 401)
        self.assertIn(b"Invalid email address or password", resp.data)

    @patch("app.services.supabase_auth.resolve_authenticated_profile")
    def test_invalid_jwt_terminates_session_and_blocks_protected_routes(self, mock_resolve):
        with self.client.session_transaction() as sess:
            sess["sb_access_token"] = "tampered.jwt"
            sess["user_id"] = "fake-id"
            sess["user_role"] = "admin"

        mock_resolve.return_value = (None, None, None)
        resp = self.client.get("/admin/dashboard", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.location)

    @patch("app.routes.main_routes.sign_out_supabase")
    @patch("app.services.supabase_auth.resolve_authenticated_profile")
    def test_logout_revokes_supabase_session(self, mock_resolve, mock_signout):
        student = _make_proxy(role="student")
        mock_resolve.return_value = (student, "stu.jwt", "stu.refresh")
        with self.client.session_transaction() as sess:
            sess["sb_access_token"] = "stu.jwt"
            sess["user_id"] = student.id

        resp = self.client.get("/logout", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.location)
        mock_signout.assert_called_once_with("stu.jwt")

    @patch("app.routes.main_routes.send_password_reset")
    def test_forgot_password_endpoint_calls_supabase_reset(self, mock_reset):
        mock_reset.return_value = (True, None)
        resp = self.client.post(
            "/forgot-password",
            data={"email": "student@college.edu"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        mock_reset.assert_called_once()

    @patch("app.routes.main_routes.update_authenticated_password")
    @patch("app.routes.main_routes.verify_otp_token")
    def test_auth_confirm_recovery_and_reset_password(self, mock_verify, mock_update):
        uid = str(uuid.uuid4())
        mock_verify.return_value = (uid, "rec.jwt", "rec.refresh", None)
        mock_update.return_value = (True, None)

        resp = self.client.get("/auth/confirm?token_hash=abc123&type=recovery&next=/reset-password", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/reset-password", resp.location)

        page = self.client.get("/reset-password")
        self.assertEqual(page.status_code, 200)

        post_resp = self.client.post(
            "/reset-password",
            data={"new_password": "NewSecurePassword123!", "confirm_password": "NewSecurePassword123!"},
            follow_redirects=False,
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertIn("/login", post_resp.location)
        mock_update.assert_called_once()


class SupabaseAuthLiveIntegrationTestCase(unittest.TestCase):
    """Live Supabase Auth + RLS verification against configured cloud project."""

    @classmethod
    def setUpClass(cls):
        from dotenv import load_dotenv
        load_dotenv()
        cls.app = create_app("development")
        with cls.app.app_context():
            cls.live_ready = bool(
                os.getenv("SUPABASE_URL")
                and os.getenv("SUPABASE_PUBLISHABLE_KEY")
                and is_supabase_configured(require_service_role=True)
            )

    def test_live_registration_pending_block_login_and_rls_role_protection(self):
        if not self.live_ready:
            self.skipTest("Live Supabase service_role credentials not configured.")

        unique_tag = uuid.uuid4().hex[:8]
        test_email = f"nl.test.{unique_tag}@sjcit.ac.in"
        test_phone = f"+91 98{int(unique_tag[:8], 16) % 100000000:08d}"
        test_usn = f"1SJ24CS{unique_tag[:4].upper()}"
        created_uid = None
        roster_id = None

        with self.app.app_context():
            admin_client = get_supabase_admin_client()
            try:
                # 0. Unregistered USN must be rejected before enrollment
                ok_unreg, err_unreg, _, st_unreg = register_student_account(
                    {
                        "full_name": "Live Test Student",
                        "email": test_email,
                        "phone": test_phone,
                        "password": "TestPassword123!",
                        "college_name": "SJC Institute of Technology",
                        "department": "Computer Science",
                        "academic_year": "2nd Year",
                        "student_id": test_usn,
                    }
                )
                self.assertFalse(ok_unreg)
                self.assertEqual(st_unreg, 403)
                self.assertIn("roster", (err_unreg or "").lower())

                # Enroll test USN on SJCIT student roster
                inst_row = (
                    admin_client.table("institutions")
                    .select("id")
                    .ilike("name", "SJC Institute of Technology")
                    .single()
                    .execute()
                    .data
                )
                r_ins = admin_client.table("student_roster").insert(
                    {
                        "institution_id": inst_row["id"],
                        "usn": test_usn,
                        "full_name": "Live Test Student",
                        "email": test_email,
                        "phone": test_phone,
                        "department": "Computer Science",
                        "academic_year": "2nd Year",
                        "status": "enrolled",
                    }
                ).execute().data
                roster_id = r_ins[0]["id"]

                # 1. Self-register enrolled student -> enters pending status
                ok, err, prof, status = register_student_account(
                    {
                        "full_name": "Live Test Student",
                        "email": test_email,
                        "phone": test_phone,
                        "password": "TestPassword123!",
                        "college_name": "SJC Institute of Technology",
                        "department": "Computer Science",
                        "academic_year": "2nd Year",
                        "student_id": test_usn,
                    }
                )
                if not ok and status == 429:
                    u_tmp = admin_client.auth.admin.create_user(
                        {"email": test_email, "password": "TestPassword123!", "email_confirm": False}
                    )
                    created_uid = str(u_tmp.user.id)
                    admin_client.table("profiles").upsert(
                        {
                            "id": created_uid,
                            "full_name": "Live Test Student",
                            "email": test_email,
                            "role": "student",
                            "approval_status": "pending",
                            "is_active": False,
                            "phone": test_phone,
                            "college_name": "SJC Institute of Technology",
                            "institution_id": inst_row["id"],
                            "roster_id": roster_id,
                            "department": "Computer Science",
                            "academic_year": "2nd Year",
                            "student_id": test_usn,
                        },
                        on_conflict="id",
                    ).execute()
                else:
                    self.assertTrue(ok, f"Registration failed: {err}")
                    self.assertEqual(status, 201)
                    created_uid = prof["id"]

                # Confirm email via admin so we specifically test pending-approval gate
                admin_client.auth.admin.update_user_by_id(created_uid, {"email_confirm": True})

                # 2. Pending student MUST be blocked from logging in
                usr, tok, _, login_err, login_code = authenticate_with_supabase(test_email, "TestPassword123!")
                self.assertIsNone(usr)
                self.assertEqual(login_code, 403)
                self.assertIn("pending administrator approval", (login_err or "").lower())

                # 3. Approve student via admin service_role
                admin_client.table("profiles").update(
                    {"approval_status": "approved", "is_active": True}
                ).eq("id", created_uid).execute()

                # 4. Approved student can log in via USN
                usr2, tok2, _, err2, code2 = authenticate_with_supabase(test_usn, "TestPassword123!")
                self.assertEqual(code2, 200, f"Approved USN login failed: {err2}")
                self.assertIsNotNone(usr2)
                self.assertEqual(usr2.role, "student")

                # 5. RLS & trigger MUST prevent student from escalating own role to admin
                stu_client = get_supabase_user_client(tok2)
                with self.assertRaises(Exception):
                    stu_client.table("profiles").update({"role": "admin"}).eq("id", created_uid).execute()

                # Verify role remained student in DB
                check_row = admin_client.table("profiles").select("role").eq("id", created_uid).single().execute().data
                self.assertEqual(check_row["role"], "student")

                sign_out_supabase(tok2)
            finally:
                if created_uid:
                    try:
                        get_supabase_admin_client().auth.admin.delete_user(created_uid)
                    except Exception:
                        pass
                if roster_id:
                    try:
                        get_supabase_admin_client().table("student_roster").delete().eq("id", roster_id).execute()
                    except Exception:
                        pass


if __name__ == "__main__":
    unittest.main()
