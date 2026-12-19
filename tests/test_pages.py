"""
NoticeLens Phase 3 - Frontend SaaS Pages and Layouts Test Suite.
Validates HTTP 200 responses, layout components, navigation, and interactions
for all 6 required pages.
"""
import unittest
from datetime import datetime, timezone, timedelta
from app import create_app, db
from app.models import User, Category, Notice, SavedNotice


class FrontendPagesTestCase(unittest.TestCase):
    """Test suite verifying all 6 SaaS frontend pages load and render properly."""

    def setUp(self):
        """Set up test client with in-memory database and baseline records."""
        self.app = create_app("testing")
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

        # Seed baseline records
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
        self.category = Category(
            category_name="Examinations",
            description="Semester Exam Timetables and Circulars"
        )
        db.session.add_all([self.admin, self.student, self.category])
        db.session.commit()

        self.notice = Notice(
            title="Semester End Examination Nov 2026 Timetable",
            description="Official timetable for undergraduate students.",
            original_filename="timetable.pdf",
            stored_filename="timetable.pdf",
            file_type="pdf",
            extracted_text="OFFICE OF CONTROLLER OF EXAMINATIONS: Timetable commences Nov 20.",
            event_date=datetime.now(timezone.utc) + timedelta(days=10),
            deadline=datetime.now(timezone.utc) + timedelta(days=4),
            venue="Exam Hall Block B",
            department="Computer Science",
            eligibility="All registered students",
            category_id=self.category.id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin.id
        )
        db.session.add(self.notice)
        db.session.commit()

        self.client = self.app.test_client()

    def tearDown(self):
        """Tear down database session and drop all tables."""
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    def test_page_1_landing_page(self):
        """Verify Page 1: Landing Page renders with branding, hero, and navigation."""
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("NoticeLens", html)
        self.assertIn("Transform College Circulars into", html)
        self.assertIn("Actionable Intelligence", html)
        self.assertIn("Student &amp; Faculty Portal", html)
        self.assertIn("Admin Command Center", html)
        self.assertIn("How NoticeLens Works", html)

    def test_page_2_login_page(self):
        """Verify Page 2: Login Page renders with form inputs and demo buttons."""
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Welcome Back", html)
        self.assertIn('name="email"', html)
        self.assertIn('name="password"', html)
        self.assertIn("Sign In to NoticeLens", html)
        self.assertIn("Quick Demo Autofill", html)

    def test_login_form_submission(self):
        """Verify login submission redirects appropriately."""
        # Student login -> redirects to student dashboard
        resp = self.client.post("/login", data={
            "email": "student@college.edu",
            "password": "StudentPassword123!"
        }, follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue("/student/dashboard" in resp.headers["Location"] or "/dashboard" in resp.headers["Location"])

        # Admin login -> redirects to admin dashboard
        resp_admin = self.client.post("/login", data={
            "email": "admin@college.edu",
            "password": "AdminPassword123!"
        }, follow_redirects=False)
        self.assertEqual(resp_admin.status_code, 302)
        self.assertIn("/admin/dashboard", resp_admin.headers["Location"])

    def test_page_3_registration_page(self):
        """Verify Page 3: /register renders student registration form exclusively for SJCIT."""
        response = self.client.get("/register")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Create Student Account", html)
        self.assertIn('name="full_name"', html)
        self.assertIn('name="email"', html)
        self.assertIn('name="phone"', html)
        self.assertIn('name="password"', html)
        self.assertIn("SJC Institute of Technology", html)
        self.assertNotIn("RV College of Engineering", html)
        self.assertNotIn('name="invite_code"', html)
        self.assertIn("Pending Approval", html)
        self.assertIn("Continue with Google", html)
        self.assertIn("Terms of Service", html)
        self.assertIn("Privacy Policy", html)
        self.assertIn("Login", html)

    def test_public_legal_and_google_placeholder_routes(self):
        """Verify Terms, Privacy, and Google OAuth missing-credential disclosure work cleanly."""
        terms_resp = self.client.get("/terms")
        self.assertEqual(terms_resp.status_code, 200)
        self.assertIn("Terms of Service", terms_resp.get_data(as_text=True))

        privacy_resp = self.client.get("/privacy")
        self.assertEqual(privacy_resp.status_code, 200)
        self.assertIn("Privacy Policy", privacy_resp.get_data(as_text=True))

        google_resp = self.client.get("/auth/google", follow_redirects=True)
        self.assertEqual(google_resp.status_code, 200)
        self.assertIn("GOOGLE_CLIENT_ID", google_resp.get_data(as_text=True))

    def test_page_4_student_dashboard(self):
        """Verify Page 4: Student Dashboard renders welcome, metrics, notices, and search."""
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.student.id
            sess["user_role"] = self.student.role

        response = self.client.get("/student/dashboard")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Student Notice Stream", html)
        self.assertIn("Welcome back", html)
        self.assertIn("Active Notices", html)
        self.assertIn("Urgent Deadlines", html)
        self.assertIn("noticeSearchInput", html)
        self.assertIn("Semester End Examination Nov 2026 Timetable", html)
        self.assertIn("My Saved Notices", html)

    def test_page_5_admin_dashboard(self):
        """Verify Page 5: Admin Dashboard renders metric cards, table, and upload button."""
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.admin.id
            sess["user_role"] = self.admin.role

        response = self.client.get("/admin/dashboard")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Administrative Portal", html)
        self.assertIn("Notice Ingestion & Management Console", html)
        self.assertIn("Total Circulars", html)
        self.assertIn("Published Live", html)
        self.assertIn("openUploadModalBtn", html)
        self.assertIn("Manage College Circulars", html)
        self.assertIn("Category Taxonomy Management", html)

    def test_page_6_notice_details_page(self):
        """Verify Page 6: Notice Details renders document canvas, OCR text, and actions."""
        response = self.client.get(f"/notices/{self.notice.id}")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn(self.notice.title, html)
        self.assertIn("Document Preview", html)
        self.assertIn("pdf-mock-page", html)
        self.assertIn("Extracted OCR Text Intelligence", html)
        self.assertIn("Key Notice Details", html)
        self.assertIn("Submission Deadline", html)
        self.assertIn("Bookmark & Save Notice", html)

    def test_bookmark_toggle_api(self):
        """Verify interactive bookmark toggle API works asynchronously."""
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.student.id
            sess["user_role"] = self.student.role

        # First save
        resp1 = self.client.post(f"/api/notices/{self.notice.id}/toggle-save")
        self.assertEqual(resp1.status_code, 200)
        data1 = resp1.get_json()
        self.assertTrue(data1["success"])
        self.assertTrue(data1["saved"])

        # Second save (toggles to unsaved)
        resp2 = self.client.post(f"/api/notices/{self.notice.id}/toggle-save")
        self.assertEqual(resp2.status_code, 200)
        data2 = resp2.get_json()
        self.assertTrue(data2["success"])
        self.assertFalse(data2["saved"])

    def test_admin_dashboard_audit_layout_and_sidebar(self):
        """Verify Admin Dashboard shows only 3 cards, removes Category Management & Settings sidebar, and suppresses login popup."""
        resp = self.client.post("/login/admin", data={
            "email": "admin@college.edu",
            "password": "AdminPassword123!"
        }, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # No login flash popup
        self.assertNotIn("dash-flash-container", html)
        # Exactly 3 main dashboard cards
        self.assertIn("Upload New Notice", html)
        self.assertIn("Notice Analytics", html)
        self.assertIn("Recent Uploads", html)
        self.assertNotIn("Category Management", html)

        # Sidebar must not contain Settings link below Manage Notices
        sidebar_segment = html.split('<nav class="sidebar-nav">')[1].split("</nav>")[0]
        self.assertIn("Dashboard", sidebar_segment)
        self.assertIn("All Notices", sidebar_segment)
        self.assertIn("Manage Notices", sidebar_segment)
        self.assertNotIn("Settings", sidebar_segment)

    def test_student_portal_entry_and_dashboard_audit(self):
        """Verify Student Portal entry page, Admin Login Back-to-Home nav, branding without Campus badge, and clean dashboard."""
        portal_resp = self.client.get("/login/student")
        self.assertEqual(portal_resp.status_code, 200)
        portal_html = portal_resp.get_data(as_text=True)
        self.assertIn("Student &amp; Faculty Login", portal_html)
        self.assertIn("Back to Home", portal_html)
        self.assertNotIn('<nav class="nav-links">', portal_html)
        self.assertNotIn("Register Account", portal_html)
        self.assertNotIn("Sign In", portal_html)
        self.assertNotIn("Admin Dashboard", portal_html)
        self.assertNotIn('<span class="badge badge-primary">Campus</span>', portal_html)

        admin_login_resp = self.client.get("/login/admin")
        self.assertEqual(admin_login_resp.status_code, 200)
        admin_login_html = admin_login_resp.get_data(as_text=True)
        self.assertIn("Back to Home", admin_login_html)
        self.assertNotIn('<nav class="nav-links">', admin_login_html)
        self.assertNotIn("Student Portal", admin_login_html)
        self.assertNotIn("Sign In", admin_login_html)
        self.assertNotIn("Register", admin_login_html)
        self.assertNotIn('<span class="badge badge-primary">Campus</span>', admin_login_html)

        # Login directly to Student Dashboard without popup message
        login_resp = self.client.post("/login/student", data={
            "email": "student@college.edu",
            "password": "StudentPassword123!"
        }, follow_redirects=True)
        self.assertEqual(login_resp.status_code, 200)
        dash_html = login_resp.get_data(as_text=True)
        self.assertNotIn("dash-flash-container", dash_html)
        self.assertNotIn("Academic Calendar", dash_html)
        self.assertNotIn("/student/calendar", dash_html)
        self.assertNotIn("dash-stats-grid-4", dash_html)
        self.assertIn("dash-stats-grid-3", dash_html)
        self.assertNotIn("Admin Dashboard", dash_html)

        # Notice details page when logged in as student does not show Student Portal / Admin Dashboard nav links or Campus badge
        details_html = self.client.get(f"/notices/{self.notice.id}").get_data(as_text=True)
        self.assertNotIn('<span class="badge badge-primary">Campus</span>', details_html)
        nav_segment = details_html.split('<nav class="nav-links">')[1].split("</nav>")[0]
        self.assertNotIn("Student Portal", nav_segment)
        self.assertNotIn("Admin Dashboard", nav_segment)

    def test_student_profile_email_and_removed_sections(self):
        """Verify Student Profile has dedicated Student Email field and removes Quick Actions & Logout."""
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.student.id
            sess["user_role"] = self.student.role

        prof_resp = self.client.get("/student/profile")
        self.assertEqual(prof_resp.status_code, 200)
        html = prof_resp.get_data(as_text=True)

        self.assertIn("Student Email Address", html)
        self.assertIn('id="studentEmailField"', html)
        self.assertNotIn("Quick Actions", html)
        profile_cards = html.split("profile-cards-grid-2")[1].split("editProfileModal")[0]
        self.assertNotIn("Logout", profile_cards)

        # Test updating student email via dedicated endpoint
        upd_resp = self.client.post("/student/profile/email", data={
            "email": "updated.student@sjcit.ac.in"
        }, follow_redirects=True)
        self.assertEqual(upd_resp.status_code, 200)
        upd_html = upd_resp.get_data(as_text=True)
        self.assertIn("updated.student@sjcit.ac.in", upd_html)


if __name__ == "__main__":
    unittest.main()
