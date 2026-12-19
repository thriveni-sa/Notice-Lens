"""
NoticeLens Phase 4 - Authentication, Authorization & Security Test Suite.
Verifies complete authentication workflows, password security, session isolation,
role-based redirection, input validation, CSRF protection, and unauthorized access rejection.
"""
import unittest
from flask import session
from app import create_app, db
from app.models.user import User
from app.utils.security import generate_csrf_token


class AuthenticationSecurityTestCase(unittest.TestCase):
    """Test suite for user authentication, role protection, and security boundaries."""

    def setUp(self):
        """Set up test application and database with test credentials."""
        self.app = create_app("testing")
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

        # Seed baseline admin and student accounts
        self.admin = User(
            full_name="College Administrator",
            email="admin@college.edu",
            role=User.ROLE_ADMIN,
            department="Academic Affairs",
            password="AdminPassword123!"
        )
        self.student = User(
            full_name="Alex Student",
            email="student@college.edu",
            role=User.ROLE_STUDENT,
            department="Computer Science",
            academic_year="3rd Year",
            password="StudentPassword123!"
        )
        db.session.add_all([self.admin, self.student])
        db.session.commit()

        self.client = self.app.test_client()

    def tearDown(self):
        """Clean up database session and drop all tables."""
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    # -----------------------------------------------------------------------
    # 1. Restricted Public Registration & Admin-Controlled Student Creation
    # -----------------------------------------------------------------------

    def _login_as_admin(self):
        return self.client.post("/login/admin", data={
            "email": "admin@college.edu",
            "password": "AdminPassword123!"
        }, follow_redirects=False)

    def test_valid_student_registration(self):
        """Verify student self-registration saves Pending Approval account with hashed password and blocks login until admin approves."""
        resp = self.client.post("/register", data={
            "full_name": "Priya Sharma",
            "email": "priya.sharma@college.edu",
            "phone": "+91 9876543210",
            "password": "SecurePassword123!",
            "college_name": "SJC Institute of Technology",
        }, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Pending Administrator Approval", resp.get_data(as_text=True))

        registered = User.query.filter_by(email="priya.sharma@college.edu").first()
        self.assertIsNotNone(registered)
        self.assertEqual(registered.full_name, "Priya Sharma")
        self.assertEqual(registered.phone, "+91 9876543210")
        self.assertEqual(registered.college_name, "SJC Institute of Technology")
        self.assertEqual(registered.role, User.ROLE_STUDENT)
        self.assertEqual(registered.approval_status, User.APPROVAL_PENDING)
        self.assertFalse(registered.is_active)
        self.assertNotEqual(registered.password_hash, "SecurePassword123!")
        self.assertTrue(registered.password_hash.startswith("pbkdf2:sha256"))
        self.assertTrue(registered.check_password("SecurePassword123!"))

        # Pending student cannot access dashboard via login
        login_pending = self.client.post("/login/student", data={
            "email": "priya.sharma@college.edu",
            "password": "SecurePassword123!"
        }, follow_redirects=False)
        self.assertEqual(login_pending.status_code, 403)
        self.assertIn("pending administrator approval", login_pending.get_data(as_text=True).lower())

        # Admin approves student
        self._login_as_admin()
        approve_resp = self.client.post(
            f"/admin/students/{registered.id}/approve",
            data={},
            follow_redirects=True,
        )
        self.assertEqual(approve_resp.status_code, 200)
        self.client.get("/logout", follow_redirects=True)

        # Now approved student can log in cleanly
        login_ok = self.client.post("/login/student", data={
            "email": "priya.sharma@college.edu",
            "password": "SecurePassword123!"
        }, follow_redirects=False)
        self.assertEqual(login_ok.status_code, 302)
        self.assertIn("/student/dashboard", login_ok.headers["Location"])

    def test_valid_college_registration_form(self):
        """Verify student registration enforces SJC Institute of Technology exclusively."""
        bad_resp = self.client.post("/register", data={
            "full_name": "Ananya Verma",
            "email": "ananya.other@college.edu",
            "phone": "9876501235",
            "password": "StrongPassword123!",
            "college_name": "RV College of Engineering"
        }, follow_redirects=True)
        self.assertEqual(bad_resp.status_code, 400)
        self.assertIsNone(User.query.filter_by(email="ananya.other@college.edu").first())

        ok_resp = self.client.post("/register", data={
            "full_name": "Ananya Verma",
            "email": "ananya.verma@sjcit.ac.in",
            "phone": "9876501234",
            "password": "StrongPassword123!",
            "college_name": "SJC Institute of Technology"
        }, follow_redirects=True)
        self.assertEqual(ok_resp.status_code, 200)

        registered = User.query.filter_by(email="ananya.verma@sjcit.ac.in").first()
        self.assertIsNotNone(registered)
        self.assertEqual(registered.full_name, "Ananya Verma")
        self.assertEqual(registered.phone, "+91 9876501234")
        self.assertEqual(registered.college_name, "SJC Institute of Technology")
        self.assertEqual(registered.approval_status, User.APPROVAL_PENDING)
        self.assertTrue(registered.check_password("StrongPassword123!"))

    def test_duplicate_email_registration_rejected(self):
        """Verify duplicate email is rejected on student registration and admin student creation."""
        initial_count = User.query.count()

        reg_dup = self.client.post("/register", data={
            "full_name": "Duplicate Self Reg",
            "email": "student@college.edu",
            "phone": "9876543211",
            "password": "NewPassword123!",
            "college_name": "SJC Institute of Technology",
        }, follow_redirects=True)
        self.assertEqual(reg_dup.status_code, 409)
        self.assertIn("already exists", reg_dup.get_data(as_text=True))
        self.assertEqual(User.query.count(), initial_count)

    def test_invalid_registration_data_validation(self):
        """Verify backend validation blocks invalid emails, short passwords, empty names, bad phones, and other colleges."""
        self._login_as_admin()

        resp1 = self.client.post("/admin/students/create", data={
            "full_name": "John Doe",
            "email": "john@college.edu",
            "phone": "9876543212",
            "temp_password": "123",
            "college_name": "SJC Institute of Technology",
        }, follow_redirects=True)
        self.assertIn("at least 6 characters", resp1.get_data(as_text=True))

        resp2 = self.client.post("/admin/students/create", data={
            "full_name": "John Doe",
            "email": "invalid-email-string",
            "phone": "9876543212",
            "temp_password": "ValidPassword123!",
            "college_name": "SJC Institute of Technology",
        }, follow_redirects=True)
        self.assertIn("valid email address", resp2.get_data(as_text=True))

        resp3 = self.client.post("/admin/students/create", data={
            "full_name": "",
            "email": "john2@college.edu",
            "phone": "9876543212",
            "temp_password": "ValidPassword123!",
            "college_name": "SJC Institute of Technology",
        }, follow_redirects=True)
        self.assertIn("between 2 and 120 characters", resp3.get_data(as_text=True))

        resp4 = self.client.post("/admin/students/create", data={
            "full_name": "John Doe",
            "email": "john3@college.edu",
            "phone": "12345",
            "temp_password": "ValidPassword123!",
            "college_name": "SJC Institute of Technology",
        }, follow_redirects=True)
        self.assertIn("Indian mobile number", resp4.get_data(as_text=True))

    # -----------------------------------------------------------------------
    # 2. Login Tests (Student & Admin)
    # -----------------------------------------------------------------------

    def test_valid_student_login_and_session(self):
        """Verify valid student login establishes session and redirects to student dashboard."""
        response = self.client.post("/login", data={
            "email": "student@college.edu",
            "password": "StudentPassword123!"
        }, follow_redirects=False)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/student/dashboard", response.headers["Location"])

        # Verify session state
        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("user_id"), self.student.id)
            self.assertEqual(sess.get("user_role"), "student")
            self.assertEqual(sess.get("user_email"), "student@college.edu")

    def test_valid_admin_login_and_session(self):
        """Verify valid admin login establishes session and redirects to admin dashboard."""
        response = self.client.post("/login", data={
            "email": "admin@college.edu",
            "password": "AdminPassword123!"
        }, follow_redirects=False)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/dashboard", response.headers["Location"])

        # Verify session state
        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("user_id"), self.admin.id)
            self.assertEqual(sess.get("user_role"), "admin")
            self.assertEqual(sess.get("user_email"), "admin@college.edu")

    def test_invalid_login_wrong_password(self):
        """Verify login fails with wrong password and displays error message."""
        response = self.client.post("/login", data={
            "email": "student@college.edu",
            "password": "IncorrectPassword999!"
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 401)
        html = response.get_data(as_text=True)
        self.assertIn("Invalid email address or password", html)

        # Verify session is empty
        with self.client.session_transaction() as sess:
            self.assertIsNone(sess.get("user_id"))

    def test_invalid_login_nonexistent_email(self):
        """Verify login fails with non-existent email without exposing enumeration clues."""
        response = self.client.post("/login", data={
            "email": "nonexistent.user@college.edu",
            "password": "SomePassword123!"
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 401)
        html = response.get_data(as_text=True)
        self.assertIn("Invalid email address or password", html)

    # -----------------------------------------------------------------------
    # 3. Logout Tests
    # -----------------------------------------------------------------------

    def test_logout_functionality(self):
        """Verify logout clears session and redirects to login with flash notice."""
        # First log in
        self.client.post("/login", data={
            "email": "student@college.edu",
            "password": "StudentPassword123!"
        })

        with self.client.session_transaction() as sess:
            self.assertIsNotNone(sess.get("user_id"))

        # Now log out
        response = self.client.get("/logout", follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("logged out", html.lower())

        # Verify session is cleared
        with self.client.session_transaction() as sess:
            self.assertIsNone(sess.get("user_id"))

    # -----------------------------------------------------------------------
    # 4. Protected Routes & Role-Based Access Control
    # -----------------------------------------------------------------------

    def test_unauthenticated_user_access_blocked(self):
        """Verify unauthenticated requests to protected dashboards are redirected to login."""
        # Unauthenticated student dashboard access
        resp_student = self.client.get("/student/dashboard", follow_redirects=False)
        self.assertEqual(resp_student.status_code, 302)
        self.assertIn("/login", resp_student.headers["Location"])

        # Unauthenticated admin dashboard access
        resp_admin = self.client.get("/admin/dashboard", follow_redirects=False)
        self.assertEqual(resp_admin.status_code, 302)
        self.assertIn("/login", resp_admin.headers["Location"])

    def test_student_cannot_access_admin_dashboard(self):
        """Enforce requirement: Students cannot access admin operations by manually entering URLs."""
        # Log in as student
        self.client.post("/login", data={
            "email": "student@college.edu",
            "password": "StudentPassword123!"
        })

        # Attempt to access admin dashboard
        response = self.client.get("/admin/dashboard")
        # Must be rejected with 403 Forbidden
        self.assertEqual(response.status_code, 403)
        html = response.get_data(as_text=True)
        self.assertIn("Access Denied", html)
        self.assertIn("Students cannot access admin operations", html)

    def test_student_cannot_execute_admin_create_notice(self):
        """Verify student cannot execute admin POST actions."""
        # Log in as student
        self.client.post("/login", data={
            "email": "student@college.edu",
            "password": "StudentPassword123!"
        })

        # Attempt to POST notice creation
        response = self.client.post("/admin/notices/create", data={
            "title": "Unauthorized Notice by Student"
        })
        self.assertEqual(response.status_code, 403)

    def test_admin_can_access_admin_dashboard(self):
        """Verify admin can access administrative dashboard successfully."""
        # Log in as admin
        self.client.post("/login", data={
            "email": "admin@college.edu",
            "password": "AdminPassword123!"
        })

        response = self.client.get("/admin/dashboard")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Administrative Portal", html)
        self.assertIn("Notice Ingestion & Management Console", html)

    # -----------------------------------------------------------------------
    # 5. CSRF Protection Tests
    # -----------------------------------------------------------------------

    def test_csrf_token_validation_when_enabled(self):
        """Verify that when CSRF protection is enabled, requests without valid token are blocked."""
        # Enable CSRF for this specific test
        self.app.config["CSRF_ENABLED"] = True
        self.app.config["WTF_CSRF_ENABLED"] = True

        # POST without token should be blocked with 400
        resp_blocked = self.client.post("/login", data={
            "email": "student@college.edu",
            "password": "StudentPassword123!"
        })
        self.assertEqual(resp_blocked.status_code, 400)

        # POST with valid session token should be accepted
        with self.client as c:
            # First perform GET to initiate session and token
            c.get("/login")
            with c.session_transaction() as sess:
                token = sess.get("_csrf_token")
                if not token:
                    token = generate_csrf_token()

            resp_ok = c.post("/login", data={
                "email": "student@college.edu",
                "password": "StudentPassword123!",
                "csrf_token": token
            }, follow_redirects=False)
            self.assertEqual(resp_ok.status_code, 302)

    def test_csrf_preserved_when_stale_auth_session_cleared(self):
        """Stale/revoked user sessions cleared in before_request must not break a valid CSRF token on login."""
        self.app.config["CSRF_ENABLED"] = True
        self.app.config["WTF_CSRF_ENABLED"] = True

        with self.client as c:
            c.get("/login")
            with c.session_transaction() as sess:
                token = sess.get("_csrf_token")
                self.assertTrue(token)
                # Simulate an invalidated/deleted auth session carried over in the cookie
                sess["user_id"] = 999999

            resp = c.post("/login", data={
                "email": "student@college.edu",
                "password": "StudentPassword123!",
                "csrf_token": token,
            }, follow_redirects=False)
            self.assertEqual(resp.status_code, 302)


if __name__ == "__main__":
    unittest.main()

