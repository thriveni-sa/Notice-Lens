"""
Test Suite for NoticeLens Phase 7: Deadline Reminders, Notifications,
and RFC 5545 Calendar Integration (.ics).
"""
import io
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

from app import create_app, db
from app.models import User, Category, Notice, ReminderSetting, Notification
from app.services import notification_service, calendar_service, email_service


class DeadlineRemindersAndNotificationsTestCase(unittest.TestCase):
    """Test suite covering Phase 7 deadline reminders, notifications, and calendar sync."""

    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp(prefix="noticelens_reminder_test_")
        cls.upload_dir = Path(cls.test_dir) / "uploads"
        cls.upload_dir.mkdir(parents=True, exist_ok=True)

        os.environ["SECRET_KEY"] = "test-phase7-secret-key-123456"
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
            self._seed_test_fixtures()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _seed_test_fixtures(self):
        """Seed categories, users, and test notices with distinct dates."""
        cat = Category(category_name="Examinations", description="Examination schedules")
        db.session.add(cat)
        db.session.flush()
        self.cat_id = cat.id

        # Users
        admin = User(
            full_name="Portal Administrator",
            email="admin.reminders@college.edu",
            role=User.ROLE_ADMIN,
            department="Dean Office"
        )
        admin.set_password("AdminPass123!")

        student1 = User(
            full_name="Rohan Verma",
            email="rohan.student@college.edu",
            role=User.ROLE_STUDENT,
            department="Computer Science",
            academic_year="3rd Year"
        )
        student1.set_password("StudentPass123!")

        student2 = User(
            full_name="Ananya Sharma",
            email="ananya.student@college.edu",
            role=User.ROLE_STUDENT,
            department="Information Technology",
            academic_year="2nd Year"
        )
        student2.set_password("StudentPass123!")

        db.session.add_all([admin, student1, student2])
        db.session.commit()

        self.admin_id = admin.id
        self.student1_id = student1.id
        self.student2_id = student2.id

        now = datetime.now(timezone.utc).replace(tzinfo=None)

        # Notice 1: Critical deadline in 6 hours
        n_critical = Notice(
            title="Urgent Exam Registration Submission",
            description="Final semester exam fee submission closes soon.",
            category_id=self.cat_id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin_id,
            deadline=now + timedelta(hours=6),
            department="Computer Science",
            venue="Student Service Portal"
        )

        # Notice 2: Urgent deadline in 2 days
        n_urgent = Notice(
            title="Hackathon Team Registration Deadline",
            description="Register 4-member teams for the inter-college hackathon.",
            category_id=self.cat_id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin_id,
            deadline=now + timedelta(days=2),
            department="Computer Science",
            venue="Tech Auditorium"
        )

        # Notice 3: Approaching deadline in 5 days
        n_approaching = Notice(
            title="Summer Internship Application Window",
            description="Submit research and industry internship proposals.",
            category_id=self.cat_id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin_id,
            deadline=now + timedelta(days=5),
            department="Computer Science",
            venue="T&P Cell"
        )

        # Notice 4: Far future deadline in 30 days
        n_far = Notice(
            title="Annual Sports Day Registration",
            description="Register for track and field athletic events.",
            category_id=self.cat_id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin_id,
            deadline=now + timedelta(days=30),
            department="Campus Wide",
            venue="College Stadium"
        )

        # Notice 5: Past deadline 3 days ago
        n_past = Notice(
            title="Past Fee Concession Application",
            description="Expired notice for fee concession applications.",
            category_id=self.cat_id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin_id,
            deadline=now - timedelta(days=3),
            department="Dean Office",
            venue="Accounts Desk"
        )

        # Notice 6: Draft notice with deadline in 2 days (unverified/unpublished)
        n_draft = Notice(
            title="Draft Notice Without Verification",
            description="Unverified notice awaiting admin review.",
            category_id=self.cat_id,
            status=Notice.STATUS_DRAFT,
            uploaded_by=self.admin_id,
            deadline=now + timedelta(days=2),
            department="Computer Science"
        )

        # Notice 7: Notice with event_date only (commencement)
        n_event_only = Notice(
            title="Robotics Hands-on Workshop",
            description="Hands-on training in ROS and autonomous robots.",
            category_id=self.cat_id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin_id,
            event_date=now + timedelta(days=4),
            venue="Robotics Lab 304",
            department="Computer Science"
        )

        # Notice 8: Notice with no dates at all
        n_nodate = Notice(
            title="General Campus Cleanliness Circular",
            description="Please keep all library spaces clean.",
            category_id=self.cat_id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin_id
        )

        db.session.add_all([
            n_critical, n_urgent, n_approaching, n_far,
            n_past, n_draft, n_event_only, n_nodate
        ])
        db.session.commit()

        self.n_critical_id = n_critical.id
        self.n_urgent_id = n_urgent.id
        self.n_approaching_id = n_approaching.id
        self.n_far_id = n_far.id
        self.n_past_id = n_past.id
        self.n_draft_id = n_draft.id
        self.n_event_only_id = n_event_only.id
        self.n_nodate_id = n_nodate.id

    def _login_as(self, email, password):
        """Helper to log in a user session."""
        return self.client.post("/login", data={
            "email": email,
            "password": password
        }, follow_redirects=True)

    # -----------------------------------------------------------------------
    # 1. Upcoming Deadlines Detection & Urgency Calculations
    # -----------------------------------------------------------------------
    def test_upcoming_deadlines_detection_and_countdown(self):
        """Verify upcoming deadlines window (14 days), urgency levels, and exclusions."""
        self._login_as("rohan.student@college.edu", "StudentPass123!")
        response = self.client.get("/student/dashboard")
        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        # Critical notice (6 hours left) should be included
        self.assertIn("Urgent Exam Registration Submission", html)
        # Urgent notice (2 days left) should be included
        self.assertIn("Hackathon Team Registration Deadline", html)
        # Approaching notice (5 days left) should be included
        self.assertIn("Summer Internship Application Window", html)

        # Section heading and approaching deadlines presence
        self.assertIn("Upcoming Submission", html)
        self.assertIn("Event Deadlines", html)

        # Past notices and draft notices must never be in upcoming deadlines
        with self.app.app_context():
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            window_end = now + timedelta(days=14)
            upcoming = Notice.query.filter(
                Notice.status == Notice.STATUS_PUBLISHED,
                Notice.deadline.isnot(None),
                Notice.deadline > now,
                Notice.deadline <= window_end
            ).all()

            upcoming_ids = [n.id for n in upcoming]
            self.assertIn(self.n_critical_id, upcoming_ids)
            self.assertIn(self.n_urgent_id, upcoming_ids)
            self.assertIn(self.n_approaching_id, upcoming_ids)
            self.assertNotIn(self.n_far_id, upcoming_ids)
            self.assertNotIn(self.n_past_id, upcoming_ids)
            self.assertNotIn(self.n_draft_id, upcoming_ids)

    # -----------------------------------------------------------------------
    # 2. Student Reminder Creation & Timing Presets
    # -----------------------------------------------------------------------
    def test_create_reminder_with_timing_presets(self):
        """Verify creating reminders with '1d', '3d', '1h', and 'custom' presets."""
        self._login_as("rohan.student@college.edu", "StudentPass123!")

        with self.app.app_context():
            notice = db.session.get(Notice, self.n_approaching_id)
            target_deadline = notice.deadline

        # Test preset '1d' (24h prior)
        resp = self.client.post(f"/notices/{self.n_approaching_id}/reminders", data={
            "timing_preset": "1d",
            "reminder_type": "in_app"
        }, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            rem = ReminderSetting.query.filter_by(
                user_id=self.student1_id,
                notice_id=self.n_approaching_id
            ).first()
            self.assertIsNotNone(rem)
            self.assertEqual(rem.reminder_type, "in_app")
            self.assertTrue(rem.is_enabled)
            # Should be approximately target_deadline - 1 day
            expected_date = target_deadline - timedelta(days=1)
            diff = abs((rem.reminder_date - expected_date).total_seconds())
            self.assertLess(diff, 5)

        # Test preset '3d' update
        resp2 = self.client.post(f"/notices/{self.n_approaching_id}/reminders", data={
            "timing_preset": "3d",
            "reminder_type": "email"
        }, follow_redirects=True)
        self.assertEqual(resp2.status_code, 200)

        with self.app.app_context():
            rem = ReminderSetting.query.filter_by(
                user_id=self.student1_id,
                notice_id=self.n_approaching_id
            ).first()
            self.assertEqual(rem.reminder_type, "email")
            expected_3d = target_deadline - timedelta(days=3)
            diff3d = abs((rem.reminder_date - expected_3d).total_seconds())
            self.assertLess(diff3d, 5)

        # Test custom preset
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        custom_dt = now + timedelta(days=1, hours=2)
        custom_str = custom_dt.strftime("%Y-%m-%dT%H:%M")

        resp3 = self.client.post(f"/notices/{self.n_approaching_id}/reminders", data={
            "timing_preset": "custom",
            "custom_reminder_date": custom_str,
            "reminder_type": "in_app"
        }, follow_redirects=True)
        self.assertEqual(resp3.status_code, 200)

        with self.app.app_context():
            rem = ReminderSetting.query.filter_by(
                user_id=self.student1_id,
                notice_id=self.n_approaching_id
            ).first()
            self.assertEqual(rem.reminder_date.strftime("%Y-%m-%d %H:%M"), custom_dt.strftime("%Y-%m-%d %H:%M"))

    # -----------------------------------------------------------------------
    # 3. Validation: Past Deadlines and Past Reminders Handling
    # -----------------------------------------------------------------------
    def test_reject_reminder_in_the_past(self):
        """Verify reminders scheduled in the past are rejected with clear error messages."""
        with self.app.app_context():
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            past_time = now - timedelta(hours=2)

            with self.assertRaises(ValueError) as ctx:
                notification_service.create_reminder(
                    user_id=self.student1_id,
                    notice_id=self.n_approaching_id,
                    reminder_date=past_time
                )
            self.assertIn("past", str(ctx.exception).lower())

        # Test via web route with past custom date
        self._login_as("rohan.student@college.edu", "StudentPass123!")
        past_str = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        resp = self.client.post(f"/notices/{self.n_approaching_id}/reminders", data={
            "timing_preset": "custom",
            "custom_reminder_date": past_str
        }, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Cannot schedule a reminder in the past", resp.get_data(as_text=True))

    # -----------------------------------------------------------------------
    # 4. Validation: Reject Reminders on Draft or Dateless Notices
    # -----------------------------------------------------------------------
    def test_reject_reminder_for_draft_or_dateless_notice(self):
        """Verify reminders are forbidden on draft or unverified/dateless notices."""
        with self.app.app_context():
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            future_time = now + timedelta(days=1)

            # Draft notice
            with self.assertRaises(ValueError) as ctx:
                notification_service.create_reminder(
                    user_id=self.student1_id,
                    notice_id=self.n_draft_id,
                    reminder_date=future_time
                )
            self.assertIn("published", str(ctx.exception).lower())

            # Dateless notice
            with self.assertRaises(ValueError) as ctx2:
                notification_service.create_reminder(
                    user_id=self.student1_id,
                    notice_id=self.n_nodate_id,
                    reminder_date=future_time
                )
            self.assertIn("date", str(ctx2.exception).lower())

    # -----------------------------------------------------------------------
    # 5. In-App Notification Generation and Duplicate Prevention
    # -----------------------------------------------------------------------
    def test_in_app_notification_creation_and_duplicate_prevention(self):
        """Verify in-app notification creation and 24-hour window duplicate elimination."""
        with self.app.app_context():
            # First creation succeeds
            n1 = notification_service.create_in_app_notification(
                user_id=self.student1_id,
                notice_id=self.n_critical_id,
                title="Critical Deadline Alert",
                message="Your deadline is approaching in 6 hours.",
                notification_type=Notification.TYPE_DEADLINE
            )
            self.assertIsNotNone(n1)
            self.assertFalse(n1.is_read)

            # Duplicate call for same user, notice, and deadline type
            n2 = notification_service.create_in_app_notification(
                user_id=self.student1_id,
                notice_id=self.n_critical_id,
                title="Critical Deadline Alert 2",
                message="Duplicate message attempt",
                notification_type=Notification.TYPE_DEADLINE
            )
            # Must return the existing notification and NOT create a second row
            self.assertEqual(n1.id, n2.id)

            count = Notification.query.filter_by(
                user_id=self.student1_id,
                notice_id=self.n_critical_id
            ).count()
            self.assertEqual(count, 1)

    # -----------------------------------------------------------------------
    # 6. Reminder Service Scanner & Alert Dispatch
    # -----------------------------------------------------------------------
    def test_generate_reminders_and_alerts_scanner(self):
        """Verify triggered reminder settings dispatch notifications and are marked disabled."""
        with self.app.app_context():
            now = datetime.now(timezone.utc).replace(tzinfo=None)

            # Create an active reminder whose trigger time has elapsed (e.g. 10 seconds ago)
            # Create directly in model to simulate elapsed schedule
            rem = ReminderSetting(
                user_id=self.student1_id,
                notice_id=self.n_urgent_id,
                reminder_date=now - timedelta(seconds=10),
                reminder_type="in_app",
                is_enabled=True
            )
            db.session.add(rem)
            db.session.commit()
            rem_id = rem.id

            # Run the alert generator
            generated = notification_service.generate_reminders_and_alerts(self.student1_id)
            self.assertGreaterEqual(len(generated), 1)

            # Verify reminder is now marked is_enabled=False to avoid repeat firing
            rem_after = db.session.get(ReminderSetting, rem_id)
            self.assertFalse(rem_after.is_enabled)

            # Verify user has an unread notification
            user = db.session.get(User, self.student1_id)
            self.assertGreaterEqual(user.unread_notification_count, 1)

    # -----------------------------------------------------------------------
    # 7. Notification Unread Counter & Mark as Read APIs
    # -----------------------------------------------------------------------
    def test_notification_unread_counter_and_mark_as_read(self):
        """Verify unread counter updates, single mark read, and mark-all-read APIs."""
        self._login_as("rohan.student@college.edu", "StudentPass123!")

        with self.app.app_context():
            # Seed 2 notifications
            notif1 = Notification(
                user_id=self.student1_id,
                notice_id=self.n_critical_id,
                title="Alert 1",
                message="Message 1",
                notification_type=Notification.TYPE_DEADLINE,
                is_read=False
            )
            notif2 = Notification(
                user_id=self.student1_id,
                notice_id=self.n_urgent_id,
                title="Alert 2",
                message="Message 2",
                notification_type=Notification.TYPE_DEADLINE,
                is_read=False
            )
            db.session.add_all([notif1, notif2])
            db.session.commit()
            n1_id = notif1.id
            n2_id = notif2.id

        # Fetch notifications via API
        resp = self.client.get("/api/notifications")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["unread_count"], 2)
        self.assertEqual(len(data["data"]), 2)

        # Mark single notification as read
        resp_single = self.client.post(f"/api/notifications/{n1_id}/read")
        self.assertEqual(resp_single.status_code, 200)
        single_data = resp_single.get_json()
        self.assertTrue(single_data["success"])
        self.assertEqual(single_data["unread_count"], 1)

        # Mark all read
        resp_all = self.client.post("/api/notifications/mark-all-read")
        self.assertEqual(resp_all.status_code, 200)
        all_data = resp_all.get_json()
        self.assertTrue(all_data["success"])
        self.assertEqual(all_data["unread_count"], 0)

        with self.app.app_context():
            user = db.session.get(User, self.student1_id)
            self.assertEqual(user.unread_notification_count, 0)

    # -----------------------------------------------------------------------
    # 8. Calendar Integration: RFC 5545 iCalendar (.ics) Export
    # -----------------------------------------------------------------------
    def test_calendar_export_rfc_5545(self):
        """Verify standard RFC 5545 .ics generation with VEVENT, dates, title, and venue."""
        resp = self.client.get(f"/notices/{self.n_critical_id}/calendar.ics")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "text/calendar")
        self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))

        ics_content = resp.get_data(as_text=True)

        # Standard RFC 5545 Tokens
        self.assertIn("BEGIN:VCALENDAR", ics_content)
        self.assertIn("VERSION:2.0", ics_content)
        self.assertIn("PRODID:-//NoticeLens//College Notice Intelligence Platform//EN", ics_content)
        self.assertIn("BEGIN:VEVENT", ics_content)
        self.assertIn("Urgent Exam Registration Submission", ics_content)
        self.assertIn("LOCATION:Student Service Portal", ics_content)
        self.assertIn("STATUS:CONFIRMED", ics_content)
        self.assertIn(f"UID:noticelens-notice-{self.n_critical_id}@", ics_content)
        self.assertIn("DTSTART:", ics_content)
        self.assertIn("END:VEVENT", ics_content)
        self.assertIn("END:VCALENDAR", ics_content)

    def test_calendar_export_aborts_without_date(self):
        """Verify calendar export returns 400 Bad Request when notice has no verified date."""
        resp = self.client.get(f"/notices/{self.n_nodate_id}/calendar.ics")
        self.assertEqual(resp.status_code, 400)

    # -----------------------------------------------------------------------
    # 9. Reminder Toggle and Deletion APIs
    # -----------------------------------------------------------------------
    def test_toggle_and_delete_reminder_api(self):
        """Verify reminder can be muted/unmuted and deleted with ownership check."""
        self._login_as("rohan.student@college.edu", "StudentPass123!")

        with self.app.app_context():
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            rem = ReminderSetting(
                user_id=self.student1_id,
                notice_id=self.n_approaching_id,
                reminder_date=now + timedelta(days=2),
                reminder_type="in_app",
                is_enabled=True
            )
            db.session.add(rem)
            db.session.commit()
            rem_id = rem.id

        # Toggle reminder (disable)
        resp_toggle1 = self.client.post(f"/api/reminders/{rem_id}/toggle")
        self.assertEqual(resp_toggle1.status_code, 200)
        data1 = resp_toggle1.get_json()
        self.assertTrue(data1["success"])
        self.assertFalse(data1["is_enabled"])

        # Toggle reminder back on (enable)
        resp_toggle2 = self.client.post(f"/api/reminders/{rem_id}/toggle")
        self.assertEqual(resp_toggle2.status_code, 200)
        data2 = resp_toggle2.get_json()
        self.assertTrue(data2["success"])
        self.assertTrue(data2["is_enabled"])

        # Another user cannot toggle or delete this reminder
        self._login_as("ananya.student@college.edu", "StudentPass123!")
        resp_other = self.client.post(f"/api/reminders/{rem_id}/toggle")
        self.assertEqual(resp_other.status_code, 404)

        # Original user deletes the reminder
        self._login_as("rohan.student@college.edu", "StudentPass123!")
        resp_del = self.client.post(f"/api/reminders/{rem_id}/delete", follow_redirects=True)
        self.assertEqual(resp_del.status_code, 200)

        with self.app.app_context():
            deleted_rem = db.session.get(ReminderSetting, rem_id)
            self.assertIsNone(deleted_rem)

    # -----------------------------------------------------------------------
    # 10. Email Notification Service Fallback
    # -----------------------------------------------------------------------
    def test_email_notification_service_fallback(self):
        """Verify email delivery logs fallback safely without raising unhandled exceptions."""
        with self.app.app_context():
            user = db.session.get(User, self.student1_id)
            notice = db.session.get(Notice, self.n_critical_id)

            # With default unconfigured SMTP, must return True and log mock delivery safely
            sent = email_service.send_deadline_email(
                recipient_email=user.email,
                recipient_name=user.full_name,
                notice_title=notice.title,
                deadline_str=notice.deadline.strftime("%Y-%m-%d %H:%M"),
                notice_id=notice.id,
                venue=notice.venue
            )
            self.assertTrue(sent)


if __name__ == "__main__":
    unittest.main()
