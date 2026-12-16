"""
Comprehensive End-to-End Integration and System Verification Test Suite
Phase 8: Final Integration, Testing, and Deployment Readiness Verification.
Tests the complete NoticeLens platform across Phases 1 through 7.
"""
import io
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from PIL import Image
from pypdf import PdfWriter

from app import create_app, db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting, Notification
from app.services.categorizer import STANDARD_CATEGORIES
from app.services import notification_service, calendar_service, email_service


class NoticeLensE2EIntegrationTestCase(unittest.TestCase):
    """End-to-End integration test covering the complete student and administrator lifecycle."""

    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp(prefix="noticelens_e2e_test_")
        cls.upload_dir = Path(cls.test_dir) / "uploads"
        cls.upload_dir.mkdir(parents=True, exist_ok=True)

        os.environ["SECRET_KEY"] = "noticelens-e2e-super-secret-key-phase8"
        os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        os.environ["UPLOAD_FOLDER"] = str(cls.upload_dir)
        os.environ["WTF_CSRF_ENABLED"] = "false"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.test_dir, ignore_errors=True)

    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["WTF_CSRF_ENABLED"] = False
        self.app.config["UPLOAD_FOLDER"] = str(self.upload_dir)
        self.client = self.app.test_client()

        with self.app.app_context():
            db.create_all()
            self._seed_taxonomy_and_accounts()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _seed_taxonomy_and_accounts(self):
        """Seed categories and baseline accounts."""
        for name in STANDARD_CATEGORIES:
            cat = Category(category_name=name, description=f"{name} official circulars")
            db.session.add(cat)
        db.session.commit()

        # Admin
        admin = User(
            full_name="Dean of Academics",
            email="dean.admin@college.edu",
            role=User.ROLE_ADMIN,
            department="Dean Office"
        )
        admin.set_password("AdminSecurePassword123!")

        # Student 1 (Computer Science, 3rd Year)
        s1 = User(
            full_name="Vikram Rao",
            email="vikram.cs@college.edu",
            role=User.ROLE_STUDENT,
            department="Computer Science",
            academic_year="3rd Year",
            interests="Hackathons,Placements"
        )
        s1.set_password("StudentSecurePassword123!")

        # Student 2 (Mechanical, 1st Year)
        s2 = User(
            full_name="Ananya Sen",
            email="ananya.mech@college.edu",
            role=User.ROLE_STUDENT,
            department="Mechanical Engineering",
            academic_year="1st Year",
            interests="Workshops,Scholarships"
        )
        s2.set_password("StudentSecurePassword123!")

        db.session.add_all([admin, s1, s2])
        db.session.commit()

        self.admin_id = admin.id
        self.student1_id = s1.id
        self.student2_id = s2.id

    def _create_mock_pdf_stream(self, title: str, content: str) -> io.BytesIO:
        """Generate a valid PDF in memory with metadata and text."""
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        # Note: In-memory PDF structure
        writer.add_metadata({
            "/Title": title,
            "/Subject": content
        })
        stream = io.BytesIO()
        writer.write(stream)
        stream.seek(0)
        return stream

    def _login(self, email, password):
        """Helper to log in a user."""
        return self.client.post("/login", data={
            "email": email,
            "password": password
        }, follow_redirects=True)

    def _logout(self):
        """Helper to log out."""
        return self.client.get("/logout", follow_redirects=True)

    # -----------------------------------------------------------------------
    # 1. Landing Page & Public Navigation Verification
    # -----------------------------------------------------------------------
    def test_e2e_landing_page_and_public_views(self):
        """Verify landing page, brand identity, navigation, and features render cleanly."""
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn("NoticeLens", html)
        self.assertIn("College Notice Intelligence Platform", html)
        self.assertIn("Enter Student Portal", html)
        self.assertIn("Admin Command Center", html)
        self.assertIn("Register", html)
        self.assertIn("Examinations", html)
        self.assertIn("Placements", html)

    # -----------------------------------------------------------------------
    # 2. Student Registration, Validation & Duplicate Prevention
    # -----------------------------------------------------------------------
    def test_e2e_student_registration_and_validation(self):
        """Verify student registration -> Pending Approval -> Admin Approval -> Student Login workflow."""
        reg_resp = self.client.post("/register", data={
            "full_name": "Kavya Nair",
            "email": "kavya.nair@college.edu",
            "phone": "9876543299",
            "password": "Password123!",
            "college_name": "SJC Institute of Technology",
        }, follow_redirects=True)
        self.assertEqual(reg_resp.status_code, 200)
        self.assertIn("Pending Administrator Approval", reg_resp.get_data(as_text=True))

        with self.app.app_context():
            user = User.query.filter_by(email="kavya.nair@college.edu").first()
            self.assertIsNotNone(user)
            self.assertEqual(user.role, User.ROLE_STUDENT)
            self.assertEqual(user.phone, "+91 9876543299")
            self.assertEqual(user.college_name, "SJC Institute of Technology")
            self.assertEqual(user.approval_status, User.APPROVAL_PENDING)
            self.assertFalse(user.is_active)
            user_id = user.id

        # Pending student blocked from logging in
        blocked_login = self._login("kavya.nair@college.edu", "Password123!")
        self.assertIn("pending administrator approval", blocked_login.get_data(as_text=True).lower())

        # Admin views Student Management and approves student
        self._login("dean.admin@college.edu", "AdminSecurePassword123!")
        mgmt_html = self.client.get("/admin/students").get_data(as_text=True)
        self.assertIn("Kavya Nair", mgmt_html)
        self.assertIn("Pending Approval", mgmt_html)

        app_resp = self.client.post(f"/admin/students/{user_id}/approve", data={}, follow_redirects=True)
        self.assertEqual(app_resp.status_code, 200)
        self._logout()

        # Duplicate email & duplicate phone rejected on public registration
        dup_email_resp = self.client.post("/register", data={
            "full_name": "Kavya Nair Duplicate",
            "email": "kavya.nair@college.edu",
            "phone": "9876543298",
            "password": "Password123!",
            "college_name": "SJC Institute of Technology",
        })
        self.assertEqual(dup_email_resp.status_code, 409)

        dup_phone_resp = self.client.post("/register", data={
            "full_name": "Another Student Same Phone",
            "email": "unique.email@college.edu",
            "phone": "9876543299",
            "password": "Password123!",
            "college_name": "SJC Institute of Technology",
        })
        self.assertEqual(dup_phone_resp.status_code, 409)

        # Approved student logs in and reaches Student Dashboard
        ok_login = self._login("kavya.nair@college.edu", "Password123!")
        self.assertIn("Student Dashboard", ok_login.get_data(as_text=True))
        self._logout()

    # -----------------------------------------------------------------------
    # 3. Authentication, Role Redirection & Access Control
    # -----------------------------------------------------------------------
    def test_e2e_authentication_and_rbac_guards(self):
        """Verify login redirection, session security, and role-based access guards."""
        # 1. Student login redirects to /student/dashboard
        resp_student = self._login("vikram.cs@college.edu", "StudentSecurePassword123!")
        self.assertEqual(resp_student.status_code, 200)
        self.assertIn("Student Notice Stream", resp_student.get_data(as_text=True))
        self.assertIn("Vikram Rao", resp_student.get_data(as_text=True))

        # 2. Student accessing admin dashboard is forbidden (403)
        resp_forbidden = self.client.get("/admin/dashboard")
        self.assertEqual(resp_forbidden.status_code, 403)

        # 3. Student accessing admin upload route is forbidden (403)
        resp_forbidden_upload = self.client.post("/admin/notices/upload")
        self.assertEqual(resp_forbidden_upload.status_code, 403)

        # 4. Logout
        resp_logout = self._logout()
        self.assertEqual(resp_logout.status_code, 200)

        # 5. Unauthenticated user accessing student dashboard is redirected to login
        resp_unauth = self.client.get("/student/dashboard", follow_redirects=False)
        self.assertEqual(resp_unauth.status_code, 302)
        self.assertIn("/login", resp_unauth.headers["Location"])

        # 6. Admin login redirects to /admin/dashboard
        resp_admin = self._login("dean.admin@college.edu", "AdminSecurePassword123!")
        self.assertEqual(resp_admin.status_code, 200)
        self.assertIn("Admin Command Center", resp_admin.get_data(as_text=True))
        self.assertIn("Dean of Academics", resp_admin.get_data(as_text=True))

    # -----------------------------------------------------------------------
    # 4. Admin Document Ingestion, OCR & Draft Verification Workflow
    # -----------------------------------------------------------------------
    def test_e2e_admin_notice_upload_review_publish_workflow(self):
        """
        Verify the complete ingestion pipeline:
        Admin uploads notice -> OCR extracts text & metadata -> Notice created in DRAFT ->
        Admin reviews candidate metadata -> Admin edits & publishes notice live.
        """
        self._login("dean.admin@college.edu", "AdminSecurePassword123!")

        # 1. Admin uploads an official exam notice document
        doc_content = (
            "OFFICE OF THE CONTROLLER OF EXAMINATIONS\n"
            "CIRCULAR NO: COE-2026-FINAL\n"
            "SUBJECT: FINAL SEMESTER THEORY EXAMINATIONS NOVEMBER 2026\n\n"
            "All B.Tech students are notified that semester examinations will commence on 25-11-2026.\n"
            "The final registration and fee payment deadline is 18-11-2026.\n"
            "Venue: Main Examination Hall and Block C Labs.\n"
            "Department: Computer Science and Information Technology.\n"
            "Eligibility: Minimum 75 percent attendance required."
        )
        pdf_stream = self._create_mock_pdf_stream("Semester Final Exams", doc_content)

        upload_resp = self.client.post("/admin/notices/upload", data={
            "title": "Semester Final Examinations Nov 2026",
            "department": "Computer Science",
            "file": (pdf_stream, "semester_exams_nov2026.pdf")
        }, follow_redirects=False)

        # Should redirect to review page
        self.assertEqual(upload_resp.status_code, 302)
        self.assertIn("/review", upload_resp.headers["Location"])

        # Extract notice ID from redirect URL
        redirect_url = upload_resp.headers["Location"]
        notice_id = int(redirect_url.split("/notices/")[1].split("/review")[0])

        with self.app.app_context():
            notice = db.session.get(Notice, notice_id)
            self.assertIsNotNone(notice)
            # Enforce: must initially be in DRAFT status!
            self.assertEqual(notice.status, Notice.STATUS_DRAFT)
            self.assertEqual(notice.title, "Semester Final Examinations Nov 2026")
            self.assertEqual(notice.uploaded_by, self.admin_id)

        # 2. Admin opens review page
        review_resp = self.client.get(f"/admin/notices/{notice_id}/review")
        self.assertEqual(review_resp.status_code, 200)
        self.assertIn("Review Extracted Document Intelligence", review_resp.get_data(as_text=True))

        # 3. Admin verifies dates, assigns category, and publishes notice
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        verified_event_date = (now + timedelta(days=16)).strftime("%Y-%m-%d")
        verified_deadline = (now + timedelta(days=5)).strftime("%Y-%m-%d")

        with self.app.app_context():
            exam_cat = Category.query.filter_by(category_name="Examinations").first()
            exam_cat_id = exam_cat.id

        publish_resp = self.client.post(f"/admin/notices/{notice_id}/publish", data={
            "action": "publish",
            "title": "Verified Semester Final Theory Examinations Nov 2026",
            "category_id": exam_cat_id,
            "department": "Computer Science",
            "event_date": verified_event_date,
            "deadline": verified_deadline,
            "venue": "Main Examination Hall and Block C Labs",
            "eligibility": "Minimum 75% attendance required",
            "description": "Official circular for theory semester examinations."
        }, follow_redirects=True)

        self.assertEqual(publish_resp.status_code, 200)

        with self.app.app_context():
            pub_notice = db.session.get(Notice, notice_id)
            # Verified: Notice is now published!
            self.assertEqual(pub_notice.status, Notice.STATUS_PUBLISHED)
            self.assertEqual(pub_notice.title, "Verified Semester Final Theory Examinations Nov 2026")
            self.assertEqual(pub_notice.category_id, exam_cat_id)
            self.assertIsNotNone(pub_notice.deadline)
            self.assertIsNotNone(pub_notice.event_date)

        # 4. Admin edits notice via /edit endpoint
        edit_view_resp = self.client.get(f"/admin/notices/{notice_id}/edit")
        self.assertEqual(edit_view_resp.status_code, 200)

        # 5. Admin archives notice
        archive_resp = self.client.post(f"/admin/notices/{notice_id}/archive", follow_redirects=True)
        self.assertEqual(archive_resp.status_code, 200)
        with self.app.app_context():
            arch_notice = db.session.get(Notice, notice_id)
            self.assertEqual(arch_notice.status, Notice.STATUS_ARCHIVED)

        # 6. Admin restores/unarchives notice
        restore_resp = self.client.post(f"/admin/notices/{notice_id}/archive", follow_redirects=True)
        self.assertEqual(restore_resp.status_code, 200)
        with self.app.app_context():
            restored_notice = db.session.get(Notice, notice_id)
            self.assertEqual(restored_notice.status, Notice.STATUS_PUBLISHED)

        # 7. Admin deletes notice and cleans up attachment
        del_resp = self.client.post(f"/admin/notices/{notice_id}/delete", follow_redirects=True)
        self.assertEqual(del_resp.status_code, 200)
        with self.app.app_context():
            self.assertIsNone(db.session.get(Notice, notice_id))

    def test_e2e_admin_notice_upload_image_workflow(self):
        """Verify uploading an image circular (PNG/JPG), OCR ingestion, and draft state."""
        self._login("dean.admin@college.edu", "AdminSecurePassword123!")

        # Create valid image in memory
        img = Image.new("RGB", (300, 150), color="white")
        img_byte_arr = io.BytesIO()
        img.save(img_byte_arr, format="PNG")
        img_byte_arr.seek(0)

        upload_resp = self.client.post("/admin/notices/upload", data={
            "title": "Inter-Collegiate Sports Tournament Notice",
            "department": "Sports & Physical Education",
            "file": (img_byte_arr, "sports_tournament_notice.png")
        }, follow_redirects=False)

        self.assertEqual(upload_resp.status_code, 302)
        self.assertIn("/review", upload_resp.headers["Location"])

        redirect_url = upload_resp.headers["Location"]
        notice_id = int(redirect_url.split("/notices/")[1].split("/review")[0])

        with self.app.app_context():
            notice = db.session.get(Notice, notice_id)
            self.assertIsNotNone(notice)
            self.assertEqual(notice.status, Notice.STATUS_DRAFT)
            self.assertEqual(notice.file_type, "png")

    # -----------------------------------------------------------------------
    # 5. Student Discovery, Multi-Field Search & Category Filtering
    # -----------------------------------------------------------------------
    def test_e2e_student_search_filter_and_personalization(self):
        """Verify student feed personalization, keyword search, and filters."""
        # Seed 2 published notices
        with self.app.app_context():
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            cat_hack = Category.query.filter_by(category_name="Hackathons").first()
            cat_mech = Category.query.filter_by(category_name="Workshops").first()

            n1 = Notice(
                title="AI Hackathon & Innovation Challenge 2026",
                description="24-hour coding challenge with prizes and internship offers.",
                extracted_text="Theme: Artificial Intelligence, Deep Learning, Cloud Computing",
                category_id=cat_hack.id,
                department="Computer Science",
                deadline=now + timedelta(days=3),
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=self.admin_id
            )
            n2 = Notice(
                title="Robotics & CAD Modeling Workshop",
                description="Hands-on workshop for SolidWorks and mechanical prototyping.",
                extracted_text="CAD, SolidWorks, 3D Printing, Mechanical Engineering",
                category_id=cat_mech.id,
                department="Mechanical Engineering",
                deadline=now + timedelta(days=10),
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=self.admin_id
            )
            db.session.add_all([n1, n2])
            db.session.commit()
            n1_id = n1.id
            n2_id = n2.id

        # Student Vikram (Computer Science, Hackathons) logs in
        self._login("vikram.cs@college.edu", "StudentSecurePassword123!")

        # 1. Recommended notices should prioritize AI Hackathon for Vikram
        feed_resp = self.client.get("/student/dashboard")
        self.assertEqual(feed_resp.status_code, 200)
        html = feed_resp.get_data(as_text=True)
        self.assertIn("Recommended for You", html)
        self.assertIn("AI Hackathon &amp; Innovation Challenge 2026", html)

        # 2. Multi-field search for keyword "SolidWorks" (matches OCR text of workshop)
        search_resp = self.client.get("/student/dashboard?q=SolidWorks")
        self.assertEqual(search_resp.status_code, 200)
        s_html = search_resp.get_data(as_text=True)
        # The main notice grid filtered strictly to matching notices
        self.assertIn("Showing 1 circulars matching your criteria", s_html)
        grid_part = s_html.split('id="noticeCardsGrid"')[1].split('<!-- Two-Column Layout')[0]
        self.assertIn("Robotics &amp; CAD Modeling Workshop", grid_part)
        self.assertNotIn("AI Hackathon &amp; Innovation Challenge 2026", grid_part)

        # 3. Filter by Category: Hackathons
        cat_resp = self.client.get("/student/dashboard?category=Hackathons")
        self.assertEqual(cat_resp.status_code, 200)
        c_html = cat_resp.get_data(as_text=True)
        self.assertIn("AI Hackathon", c_html)
        self.assertNotIn("Robotics &amp; CAD Modeling Workshop", c_html)

        # 4. Filter by Urgent Deadlines (<= 7 days)
        deadline_resp = self.client.get("/student/dashboard?deadline_filter=urgent_7d")
        self.assertEqual(deadline_resp.status_code, 200)
        d_html = deadline_resp.get_data(as_text=True)
        self.assertIn("AI Hackathon", d_html) # due in 3 days
        self.assertNotIn("Robotics &amp; CAD Modeling Workshop", d_html) # due in 10 days

    # -----------------------------------------------------------------------
    # 6. Bookmarks (Saved Notices) & Duplicate Prevention
    # -----------------------------------------------------------------------
    def test_e2e_saved_notices_and_duplicate_prevention(self):
        """Verify saving, duplicate suppression, and un-saving bookmarks."""
        with self.app.app_context():
            cat = Category.query.first()
            notice = Notice(
                title="Google Cloud Certification Scholarship",
                description="Full subsidy for Associate Cloud Engineer certification.",
                category_id=cat.id,
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=self.admin_id
            )
            db.session.add(notice)
            db.session.commit()
            notice_id = notice.id

        self._login("vikram.cs@college.edu", "StudentSecurePassword123!")

        # 1. Save notice via async toggle API
        resp1 = self.client.post(f"/api/notices/{notice_id}/toggle-save")
        self.assertEqual(resp1.status_code, 200)
        data1 = resp1.get_json()
        self.assertTrue(data1["success"])
        self.assertTrue(data1["saved"])

        # Check in DB
        with self.app.app_context():
            count = SavedNotice.query.filter_by(user_id=self.student1_id, notice_id=notice_id).count()
            self.assertEqual(count, 1)

        # 2. Toggle again to un-save
        resp2 = self.client.post(f"/api/notices/{notice_id}/toggle-save")
        self.assertEqual(resp2.status_code, 200)
        data2 = resp2.get_json()
        self.assertTrue(data2["success"])
        self.assertFalse(data2["saved"])

        with self.app.app_context():
            count_after = SavedNotice.query.filter_by(user_id=self.student1_id, notice_id=notice_id).count()
            self.assertEqual(count_after, 0)

    # -----------------------------------------------------------------------
    # 7. Deadline Reminders, Timing Presets & Past Date Validation
    # -----------------------------------------------------------------------
    def test_e2e_deadline_reminders_and_validation(self):
        """Verify setting deadline reminders, timing presets, and past date rejection."""
        with self.app.app_context():
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            cat = Category.query.first()
            notice = Notice(
                title="TCS National Qualifier Test 2026",
                description="Campus placement aptitude test registration.",
                category_id=cat.id,
                deadline=now + timedelta(days=4),
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=self.admin_id
            )
            db.session.add(notice)
            db.session.commit()
            notice_id = notice.id
            target_deadline = notice.deadline

        self._login("vikram.cs@college.edu", "StudentSecurePassword123!")

        # 1. Configure reminder with preset '1d' (24h prior)
        resp_1d = self.client.post(f"/notices/{notice_id}/reminders", data={
            "timing_preset": "1d",
            "reminder_type": "in_app"
        }, follow_redirects=True)
        self.assertEqual(resp_1d.status_code, 200)

        with self.app.app_context():
            rem = ReminderSetting.query.filter_by(user_id=self.student1_id, notice_id=notice_id).first()
            self.assertIsNotNone(rem)
            self.assertTrue(rem.is_enabled)
            expected_date = target_deadline - timedelta(days=1)
            diff = abs((rem.reminder_date - expected_date).total_seconds())
            self.assertLess(diff, 5)
            rem_id = rem.id

        # 2. Toggle reminder (Mute)
        resp_toggle = self.client.post(f"/api/reminders/{rem_id}/toggle")
        self.assertEqual(resp_toggle.status_code, 200)
        self.assertFalse(resp_toggle.get_json()["is_enabled"])

        # 3. Delete reminder
        resp_del = self.client.post(f"/api/reminders/{rem_id}/delete", follow_redirects=True)
        self.assertEqual(resp_del.status_code, 200)
        with self.app.app_context():
            self.assertIsNone(db.session.get(ReminderSetting, rem_id))

        # 4. Reject past reminder date validation
        past_str = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        resp_past = self.client.post(f"/notices/{notice_id}/reminders", data={
            "timing_preset": "custom",
            "custom_reminder_date": past_str
        }, follow_redirects=True)
        self.assertEqual(resp_past.status_code, 200)
        self.assertIn("Cannot schedule a reminder in the past", resp_past.get_data(as_text=True))

    # -----------------------------------------------------------------------
    # 8. In-App Notifications, Deduplication & Read API
    # -----------------------------------------------------------------------
    def test_e2e_notifications_flow_and_deduplication(self):
        """Verify notification creation, 24-hour deduplication, and read state management."""
        with self.app.app_context():
            cat = Category.query.first()
            notice = Notice(
                title="Immediate Fee Deadline Alert",
                category_id=cat.id,
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=self.admin_id
            )
            db.session.add(notice)
            db.session.commit()
            notice_id = notice.id

        self._login("vikram.cs@college.edu", "StudentSecurePassword123!")

        with self.app.app_context():
            # Trigger notification 1
            n1 = notification_service.create_in_app_notification(
                user_id=self.student1_id,
                notice_id=notice_id,
                title="Critical Deadline Alert",
                message="Your deadline is due soon.",
                notification_type=Notification.TYPE_DEADLINE
            )
            self.assertIsNotNone(n1)

            # Attempt duplicate within 24h -> must be suppressed
            n2 = notification_service.create_in_app_notification(
                user_id=self.student1_id,
                notice_id=notice_id,
                title="Critical Deadline Alert Duplicate",
                message="Duplicate attempt",
                notification_type=Notification.TYPE_DEADLINE
            )
            self.assertEqual(n1.id, n2.id)

            notif_count = Notification.query.filter_by(user_id=self.student1_id, notice_id=notice_id).count()
            self.assertEqual(notif_count, 1)
            n1_id = n1.id

        # 1. API: get notifications
        resp = self.client.get("/api/notifications")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["unread_count"], 1)

        # 2. API: mark single as read
        resp_read = self.client.post(f"/api/notifications/{n1_id}/read")
        self.assertEqual(resp_read.status_code, 200)
        self.assertEqual(resp_read.get_json()["unread_count"], 0)

    # -----------------------------------------------------------------------
    # 9. Calendar Export: RFC 5545 Compliance (.ics)
    # -----------------------------------------------------------------------
    def test_e2e_calendar_ics_export(self):
        """Verify RFC 5545 calendar export with valid tokens and 400 rejection for dateless notice."""
        with self.app.app_context():
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            cat = Category.query.first()
            notice_with_date = Notice(
                title="Hackathon Grand Finale 2026",
                description="Final presentations and jury review.",
                category_id=cat.id,
                event_date=now + timedelta(days=7),
                venue="Auditorium Hall 1",
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=self.admin_id
            )
            notice_no_date = Notice(
                title="General Campus Maintenance",
                description="Power shutdown in library.",
                category_id=cat.id,
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=self.admin_id
            )
            db.session.add_all([notice_with_date, notice_no_date])
            db.session.commit()
            n_date_id = notice_with_date.id
            n_nodate_id = notice_no_date.id

        # 1. Valid export
        resp = self.client.get(f"/notices/{n_date_id}/calendar.ics")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "text/calendar")
        ics_text = resp.get_data(as_text=True)

        self.assertIn("BEGIN:VCALENDAR", ics_text)
        self.assertIn("VERSION:2.0", ics_text)
        self.assertIn("BEGIN:VEVENT", ics_text)
        self.assertIn("SUMMARY:Event: Hackathon Grand Finale 2026", ics_text)
        self.assertIn("LOCATION:Auditorium Hall 1", ics_text)
        self.assertIn("STATUS:CONFIRMED", ics_text)
        self.assertIn("DTSTART:", ics_text)
        self.assertIn("END:VEVENT", ics_text)
        self.assertIn("END:VCALENDAR", ics_text)

        # 2. Dateless notice export aborts 400
        resp_bad = self.client.get(f"/notices/{n_nodate_id}/calendar.ics")
        self.assertEqual(resp_bad.status_code, 400)

    # -----------------------------------------------------------------------
    # 10. System Health & Diagnostic Probes
    # -----------------------------------------------------------------------
    def test_e2e_health_probe_api(self):
        """Verify system health endpoint and status API return operational 200 responses."""
        # /api/health
        resp_health = self.client.get("/api/health")
        self.assertEqual(resp_health.status_code, 200)
        data_health = resp_health.get_json()
        self.assertEqual(data_health["status"], "healthy")
        self.assertIn("service", data_health)

        # /api/status
        resp_status = self.client.get("/api/status")
        self.assertEqual(resp_status.status_code, 200)
        data_status = resp_status.get_json()
        self.assertEqual(data_status["status"], "operational")
        self.assertEqual(data_status["app_name"], "NoticeLens")
        self.assertIn("database_dialect", data_status)


if __name__ == "__main__":
    unittest.main()
