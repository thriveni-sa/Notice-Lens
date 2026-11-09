"""
Test Suite for NoticeLens Phase 6: Notice Intelligence, Search, Filtering,
Automatic Categorization, Saved Notices, and Student Personalization.
"""
import io
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

from app import create_app, db
from app.models import User, Category, Notice, SavedNotice
from app.services import data_access
from app.services.categorizer import (
    categorize_notice,
    calculate_category_scores,
    STANDARD_CATEGORIES
)
from app.services.personalization import (
    calculate_notice_relevance,
    rank_notices_for_student
)


class NoticeIntelligenceAndSearchTestCase(unittest.TestCase):
    """Test suite covering Phase 6 intelligence, search, filtering, and personalization."""

    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp(prefix="noticelens_search_test_")
        cls.upload_dir = Path(cls.test_dir) / "uploads"
        cls.upload_dir.mkdir(parents=True, exist_ok=True)

        os.environ["SECRET_KEY"] = "test-phase6-secret-key-abcdef"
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
            self._seed_taxonomy_and_fixtures()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _seed_taxonomy_and_fixtures(self):
        """Seed all 9 required categories, users, and diverse notices."""
        # 1. 9 Standard Categories
        self.cat_objs = {}
        category_descriptions = {
            "Examinations": "Semester examination timetables and hall tickets",
            "Workshops": "Technical workshops, bootcamps, and training sessions",
            "Internships": "Summer internships, stipend offerings, and industrial training",
            "Hackathons": "Coding competitions, hackathons, and innovation challenges",
            "College Events": "Cultural fests, athletic trials, and annual celebrations",
            "Placements": "Campus recruitment drives, interviews, and company packages",
            "Scholarships": "Financial assistance, fee concessions, and merit scholarships",
            "Academic Announcements": "Attendance rules, syllabus updates, and circulars",
            "Other": "Miscellaneous institutional circulars"
        }
        for name in STANDARD_CATEGORIES:
            cat = Category(category_name=name, description=category_descriptions.get(name, "General"))
            db.session.add(cat)
            self.cat_objs[name] = cat

        # 2. Users
        admin = User(
            full_name="Chief Admin",
            email="admin.search@college.edu",
            role=User.ROLE_ADMIN,
            department="Academic Affairs"
        )
        admin.set_password("AdminPass123!")

        cs_student = User(
            full_name="Aarav Sharma",
            email="aarav.cs@college.edu",
            role=User.ROLE_STUDENT,
            department="Computer Science",
            academic_year="3rd Year",
            interests="Hackathons,Placements"
        )
        cs_student.set_password("StudentPass123!")

        mech_student = User(
            full_name="Priya Patel",
            email="priya.mech@college.edu",
            role=User.ROLE_STUDENT,
            department="Mechanical Engineering",
            academic_year="1st Year",
            interests="Workshops,Scholarships"
        )
        mech_student.set_password("StudentPass123!")

        db.session.add_all([admin, cs_student, mech_student])
        db.session.commit()

        # 3. Notices with diverse metadata for search & filter testing
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        notices_data = [
            # N1: CS Exam
            {
                "title": "B.Tech Computer Science End Semester Exam Timetable",
                "category": "Examinations",
                "department": "Computer Science",
                "extracted_text": "Practical examinations for 3rd Year B.Tech CS students begin on 2026-11-20. Hall tickets available at office.",
                "description": "Official examination schedule for CSE department.",
                "event_date": now + timedelta(days=12),
                "deadline": now + timedelta(days=5),
                "venue": "Central Computing Facility",
                "eligibility": "All 3rd Year CS Students with CGPA >= 6.0",
                "status": Notice.STATUS_PUBLISHED
            },
            # N2: Placement
            {
                "title": "Microsoft Campus Recruitment Drive 2026",
                "category": "Placements",
                "department": "Computer Science",
                "extracted_text": "Software Engineering role offering CTC 28 LPA. Online coding round followed by technical interviews.",
                "description": "Campus recruitment drive for pre-final year students.",
                "event_date": now + timedelta(days=20),
                "deadline": now + timedelta(days=4),
                "venue": "Placement Cell Auditorium",
                "eligibility": "Pre-final year B.Tech students, no backlogs",
                "status": Notice.STATUS_PUBLISHED
            },
            # N3: Hackathon
            {
                "title": "National Inter-College Hackathon 2026 - CodeSprint",
                "category": "Hackathons",
                "department": "Campus Wide",
                "extracted_text": "48-hour continuous coding competition and ideathon. Devpost submission required with cash prizes.",
                "description": "Annual hackathon for all collegiate innovators.",
                "event_date": now + timedelta(days=30),
                "deadline": now + timedelta(days=15),
                "venue": "Innovation Hub",
                "eligibility": "Open to all branches and academic years",
                "status": Notice.STATUS_PUBLISHED
            },
            # N4: Mechanical Workshop
            {
                "title": "Robotics & CAD Modeling Hands-on Workshop",
                "category": "Workshops",
                "department": "Mechanical Engineering",
                "extracted_text": "Two-day intensive training workshop on SolidWorks and robotic kinematic simulation.",
                "description": "Hands-on training session conducted by industrial experts.",
                "event_date": now + timedelta(days=8),
                "deadline": now + timedelta(days=3),
                "venue": "CAD/CAM Simulation Lab",
                "eligibility": "1st and 2nd Year Mechanical Engineering students",
                "status": Notice.STATUS_PUBLISHED
            },
            # N5: Scholarship
            {
                "title": "State Merit Scholarship & Tuition Fee Concession 2026",
                "category": "Scholarships",
                "department": "Campus Wide",
                "extracted_text": "Government financial aid and bursary for meritorious students with family income under ceiling.",
                "description": "Tuition fee waiver and merit award application circular.",
                "event_date": None,
                "deadline": now + timedelta(days=10),
                "venue": "Student Welfare Desk",
                "eligibility": "Annual family income < 5 Lakhs, CGPA >= 8.0",
                "status": Notice.STATUS_PUBLISHED
            },
            # N6: Internship
            {
                "title": "Google Summer Research Internship 2026",
                "category": "Internships",
                "department": "Computer Science",
                "extracted_text": "Summer intern stipend of 50k per month. Apply online before deadline.",
                "description": "Research internship program in artificial intelligence and systems.",
                "event_date": now + timedelta(days=60),
                "deadline": now + timedelta(days=6),
                "venue": "Virtual / Hybrid",
                "eligibility": "3rd Year students with strong algorithms background",
                "status": Notice.STATUS_PUBLISHED
            },
            # N7: Sports Event
            {
                "title": "Inter-Department Athletic Tournament & Sports Meet",
                "category": "College Events",
                "department": "Campus Wide",
                "extracted_text": "Cricket, Football, and Track events. Registration trials commencing this Saturday.",
                "description": "Annual college sports tournament circular.",
                "event_date": now + timedelta(days=5),
                "deadline": now + timedelta(days=2),
                "venue": "College Sports Pavilion",
                "eligibility": "All college students eligible for team selection",
                "status": Notice.STATUS_PUBLISHED
            },
            # N8: Academic Announcement
            {
                "title": "Academic Calendar Revision & Holiday Notification",
                "category": "Academic Announcements",
                "department": "Campus Wide",
                "extracted_text": "Revised attendance regulations and semester holiday list for upcoming academic term.",
                "description": "Official institutional academic calendar circular.",
                "event_date": None,
                "deadline": None,
                "venue": "Notice Board",
                "eligibility": "All Students & Faculty",
                "status": Notice.STATUS_PUBLISHED
            },
            # N9: Other Notice
            {
                "title": "Campus Canteen Maintenance and Power Shutdown",
                "category": "Other",
                "department": "Campus Wide",
                "extracted_text": "Routine facility electrical maintenance on coming Sunday from 9am to 2pm.",
                "description": "General campus facility announcement.",
                "event_date": None,
                "deadline": None,
                "venue": "Campus Wide",
                "eligibility": "All Residents",
                "status": Notice.STATUS_PUBLISHED
            },
            # N10: Draft Notice (Must be excluded from student search)
            {
                "title": "Unpublished Internal Draft Circular",
                "category": "Other",
                "department": "Administration",
                "extracted_text": "Draft text undergoing verification.",
                "description": "Draft notice.",
                "event_date": None,
                "deadline": None,
                "venue": "Room 101",
                "eligibility": None,
                "status": Notice.STATUS_DRAFT
            }
        ]

        for item in notices_data:
            cat = self.cat_objs[item["category"]]
            n = Notice(
                title=item["title"],
                category_id=cat.id,
                department=item["department"],
                extracted_text=item["extracted_text"],
                description=item["description"],
                event_date=item["event_date"],
                deadline=item["deadline"],
                venue=item["venue"],
                eligibility=item["eligibility"],
                status=item["status"],
                uploaded_by=admin.id
            )
            db.session.add(n)

        db.session.commit()

    def _login_as(self, email, password):
        return self.client.post("/login", data={
            "email": email,
            "password": password
        }, follow_redirects=True)

    # ---------------------------------------------------------------------------
    # 1. Automatic Categorization Tests
    # ---------------------------------------------------------------------------

    def test_initial_categories_seeded(self):
        """Verify all 9 standard categories exist in database."""
        with self.app.app_context():
            categories = Category.query.all()
            category_names = {c.category_name for c in categories}
            for expected in STANDARD_CATEGORIES:
                self.assertIn(expected, category_names)

    def test_automatic_categorization_rules(self):
        """Verify rule-based keyword matching classifies text into expected categories."""
        samples = [
            ("End Semester Examination Hall Ticket & Timetable", "Practical exam commences next week.", "Examinations"),
            ("Hands-on Technical Workshop", "Intensive two-day training bootcamp on cloud computing.", "Workshops"),
            ("Summer Research Internship Program", "Stipend of 30k per month. Apply online.", "Internships"),
            ("National Hackathon 2026", "48-hour coding competition and ideathon on Devpost.", "Hackathons"),
            ("Campus Placement Recruitment Drive", "Corporate interview for software engineer role with 15 LPA CTC.", "Placements"),
            ("State Merit Scholarship Announcement", "Tuition fee waiver and financial aid application form.", "Scholarships"),
            ("Inter-College Sports Tournament and Athletic Meet", "Football and cricket championship celebration.", "College Events"),
            ("Academic Calendar and Attendance Regulations", "Semester circular regarding minimum 75% attendance.", "Academic Announcements"),
            ("Canteen Renovation and Water Line Repairs", "General plumbing work scheduled for this weekend.", "Other")
        ]

        for title, text, expected_cat in samples:
            predicted = categorize_notice(text=text, title=title)
            self.assertEqual(predicted, expected_cat, f"Failed for '{title}': expected {expected_cat}, got {predicted}")

    def test_admin_can_correct_assigned_category(self):
        """Administrators can override or correct the automatically assigned category."""
        self._login_as("admin.search@college.edu", "AdminPass123!")

        with self.app.app_context():
            admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
            exam_cat = Category.query.filter_by(category_name="Examinations").first()
            workshop_cat = Category.query.filter_by(category_name="Workshops").first()

            notice = Notice(
                title="Python Programming Assessment",
                category_id=exam_cat.id,
                uploaded_by=admin.id,
                status=Notice.STATUS_DRAFT
            )
            db.session.add(notice)
            db.session.commit()
            notice_id = notice.id
            workshop_cat_id = workshop_cat.id

        # Admin overrides category from 'Examinations' to 'Workshops' during review
        resp = self.client.post(f"/admin/notices/{notice_id}/publish", data={
            "title": "Python Hands-on Lab Assessment",
            "category_id": str(workshop_cat_id),
            "action": "publish"
        }, follow_redirects=True)

        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            updated = db.session.get(Notice, notice_id)
            self.assertEqual(updated.category_id, workshop_cat_id)
            self.assertEqual(updated.category.category_name, "Workshops")

    # ---------------------------------------------------------------------------
    # 2. Multi-Field Keyword Search Tests
    # ---------------------------------------------------------------------------

    def test_search_by_title(self):
        """Search query matches keywords inside notice title."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(query_str="Microsoft")
            self.assertEqual(len(results), 1)
            self.assertIn("Microsoft Campus Recruitment Drive", results[0].title)

    def test_search_by_extracted_text(self):
        """Search query matches keywords inside extracted OCR text."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(query_str="SolidWorks")
            self.assertEqual(len(results), 1)
            self.assertIn("Robotics & CAD Modeling", results[0].title)

    def test_search_by_description(self):
        """Search query matches keywords inside notice description."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(query_str="innovators")
            self.assertEqual(len(results), 1)
            self.assertIn("National Inter-College Hackathon", results[0].title)

    def test_search_by_department(self):
        """Search query matches notices by target department."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(query_str="Mechanical Engineering")
            self.assertGreaterEqual(len(results), 1)
            for r in results:
                self.assertIn("Mechanical Engineering", f"{r.title} {r.department}")

    def test_search_by_category_name(self):
        """Search query matches notices by their assigned category name."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(query_str="Scholarships")
            self.assertGreaterEqual(len(results), 1)
            self.assertEqual(results[0].category.category_name, "Scholarships")

    def test_search_api_endpoint(self):
        """Verify /api/notices/search JSON API handles search queries."""
        resp = self.client.get("/api/notices/search?q=Hackathon")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertGreaterEqual(data["count"], 1)
        self.assertIn("Hackathon", data["data"][0]["title"])

    # ---------------------------------------------------------------------------
    # 3. Filtering Tests
    # ---------------------------------------------------------------------------

    def test_filter_by_category(self):
        """Filter circulars by specific category."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(category_name="Placements")
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].category.category_name, "Placements")

    def test_filter_by_department(self):
        """Filter circulars by department."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(department="Mechanical Engineering")
            # Must include Mechanical notice and Campus Wide notices
            titles = [r.title for r in results]
            self.assertTrue(any("Robotics & CAD Modeling" in t for t in titles))

    def test_filter_by_deadline_urgent(self):
        """Filter circulars by deadlines within 7 days."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(deadline_filter="urgent_7d")
            self.assertGreaterEqual(len(results), 1)
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            for r in results:
                self.assertIsNotNone(r.deadline)
                d_naive = r.deadline.replace(tzinfo=None) if r.deadline.tzinfo else r.deadline
                self.assertTrue(now <= d_naive <= now + timedelta(days=7))

    def test_filter_by_upcoming_event_date(self):
        """Filter circulars with future scheduled events."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(event_date_filter="upcoming")
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            for r in results:
                self.assertIsNotNone(r.event_date)
                e_naive = r.event_date.replace(tzinfo=None) if r.event_date.tzinfo else r.event_date
                self.assertGreaterEqual(e_naive, now)

    def test_combined_search_and_filters(self):
        """Combine keyword search, category, and department filters simultaneously."""
        with self.app.app_context():
            results = data_access.search_and_filter_notices(
                query_str="CTC",
                category_name="Placements",
                department="Computer Science"
            )
            self.assertEqual(len(results), 1)
            self.assertIn("Microsoft", results[0].title)

    # ---------------------------------------------------------------------------
    # 4. Saved Notices (Bookmarks) Tests
    # ---------------------------------------------------------------------------

    def test_save_and_unsave_notice(self):
        """Test bookmarking, duplicate prevention, and unsaving a notice."""
        with self.app.app_context():
            student = User.query.filter_by(email="aarav.cs@college.edu").first()
            notice = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).first()

            # 1. Save notice
            saved = data_access.save_notice_for_user(student.id, notice.id)
            self.assertIsNotNone(saved)
            self.assertTrue(data_access.is_notice_saved(student.id, notice.id))

            # 2. Prevent duplicate bookmarks
            with self.assertRaises(ValueError):
                data_access.save_notice_for_user(student.id, notice.id)

            # 3. Retrieve saved notices
            bookmarks = data_access.get_saved_notices(student.id)
            self.assertEqual(len(bookmarks), 1)
            self.assertEqual(bookmarks[0].notice_id, notice.id)

            # 4. Unsave notice
            removed = data_access.unsave_notice_for_user(student.id, notice.id)
            self.assertTrue(removed)
            self.assertFalse(data_access.is_notice_saved(student.id, notice.id))

    def test_toggle_save_api_endpoint(self):
        """Test asynchronous /api/notices/<id>/toggle-save route."""
        self._login_as("aarav.cs@college.edu", "StudentPass123!")

        with self.app.app_context():
            notice = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).first()
            notice_id = notice.id

        # 1. Toggle ON
        resp1 = self.client.post(f"/api/notices/{notice_id}/toggle-save")
        self.assertEqual(resp1.status_code, 200)
        data1 = resp1.get_json()
        self.assertTrue(data1["success"])
        self.assertTrue(data1["saved"])

        # 2. Toggle OFF
        resp2 = self.client.post(f"/api/notices/{notice_id}/toggle-save")
        self.assertEqual(resp2.status_code, 200)
        data2 = resp2.get_json()
        self.assertTrue(data2["success"])
        self.assertFalse(data2["saved"])

    # ---------------------------------------------------------------------------
    # 5. Personalized Relevance Tests
    # ---------------------------------------------------------------------------

    def test_personalization_prioritizes_department_and_year(self):
        """Verify student's department and academic year increase notice relevance score."""
        with self.app.app_context():
            cs_student = User.query.filter_by(email="aarav.cs@college.edu").first()  # CS, 3rd Year
            cs_notice = Notice.query.filter(Notice.title.ilike("%Computer Science End Semester%")).first()
            mech_notice = Notice.query.filter(Notice.title.ilike("%Robotics & CAD%")).first()

            score_cs, reasons_cs = calculate_notice_relevance(cs_notice, cs_student)
            score_mech, reasons_mech = calculate_notice_relevance(mech_notice, cs_student)

            # CS notice should have higher score for CS student
            self.assertGreater(score_cs, score_mech)
            self.assertIn("Your Department", reasons_cs)
            self.assertTrue(any("3rd Year" in r for r in reasons_cs))

    def test_personalization_prioritizes_student_interests(self):
        """Verify student's selected interests boost matching notice categories."""
        with self.app.app_context():
            cs_student = User.query.filter_by(email="aarav.cs@college.edu").first()  # Interests: Hackathons, Placements
            hackathon_notice = Notice.query.filter(Notice.title.ilike("%Hackathon%")).first()

            score, reasons = calculate_notice_relevance(hackathon_notice, cs_student)
            self.assertGreater(score, 0.0)
            self.assertTrue(any("Interest: Hackathons" in r for r in reasons))

    def test_personalization_does_not_hide_other_notices(self):
        """CRITICAL: Personalization ranks relevant notices without hiding non-matching published notices."""
        with self.app.app_context():
            cs_student = User.query.filter_by(email="aarav.cs@college.edu").first()
            all_published = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).all()

            ranked = rank_notices_for_student(all_published, cs_student)

            # Total ranked items MUST equal total published notices (no notice hidden!)
            self.assertEqual(len(ranked), len(all_published))

            # Top notice should be CS or Hackathon/Placement
            top_notice = ranked[0]["notice"]
            self.assertTrue(
                "Computer Science" in (top_notice.department or "") or
                top_notice.category.category_name in ("Hackathons", "Placements", "Examinations")
            )

    def test_update_student_interests_api(self):
        """Verify updating student feed interests via /api/student/interests."""
        self._login_as("aarav.cs@college.edu", "StudentPass123!")

        resp = self.client.post("/api/student/interests", json={
            "interests": ["Workshops", "Scholarships", "Hackathons"]
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertIn("Workshops", data["interests"])
        self.assertIn("Scholarships", data["interests"])

        with self.app.app_context():
            user = User.query.filter_by(email="aarav.cs@college.edu").first()
            self.assertIn("Workshops", user.interest_list)
            self.assertIn("Scholarships", user.interest_list)

    # ---------------------------------------------------------------------------
    # 6. Dashboard Integration Tests
    # ---------------------------------------------------------------------------

    def test_student_dashboard_displays_all_components(self):
        """Verify student dashboard displays recommended notices, upcoming events, categories, and saved notices."""
        self._login_as("aarav.cs@college.edu", "StudentPass123!")

        resp = self.client.get("/student/dashboard")
        self.assertEqual(resp.status_code, 200)
        html = resp.data.decode("utf-8")

        # 1. Recommended notices section
        self.assertIn("Recommended for You", html)

        # 2. Main published notices
        self.assertIn("All Campus Notices", html)

        # 3. Upcoming events section
        self.assertIn("Upcoming Campus Events", html)

        # 4. Saved notices section
        self.assertIn("My Saved Notices", html)

        # 5. Notice categories
        for cat_name in ["Examinations", "Workshops", "Placements", "Hackathons"]:
            self.assertIn(cat_name, html)

    def test_student_dashboard_search_and_filters_in_html(self):
        """Verify executing search query and category filter via GET parameters on student dashboard."""
        self._login_as("aarav.cs@college.edu", "StudentPass123!")

        # Search for 'Microsoft'
        resp = self.client.get("/student/dashboard?q=Microsoft")
        self.assertEqual(resp.status_code, 200)
        html = resp.data.decode("utf-8")
        self.assertIn("Microsoft Campus Recruitment Drive", html)
        self.assertNotIn("Robotics & CAD Modeling", html)


if __name__ == "__main__":
    unittest.main()

