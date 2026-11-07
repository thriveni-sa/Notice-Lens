"""
NoticeLens Phase 2 - Database Architecture & Backend Test Suite.
Verifies relational schema, constraints, CRUD operations, password security,
duplicate prevention, and role-based authorization rules.
"""
import unittest
from datetime import datetime, timezone, timedelta
from sqlalchemy.exc import IntegrityError
from app import create_app, db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting
from app.services import data_access
from app.utils.security import assert_can_modify_notice, assert_can_manage_categories


class DatabaseArchitectureTestCase(unittest.TestCase):
    """Test suite validating database relational integrity, security, and CRUD."""

    def setUp(self):
        """Set up an isolated in-memory SQLite database for testing."""
        self.app = create_app("testing")
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

        # Create baseline entities
        self.admin = User(
            full_name="Admin Test",
            email="admin@test.edu",
            role=User.ROLE_ADMIN,
            department="Administration",
            password="SecureAdminPassword123!"
        )
        self.student = User(
            full_name="Student Test",
            email="student@test.edu",
            role=User.ROLE_STUDENT,
            department="Computer Science",
            academic_year="2nd Year",
            password="StudentSecretPass123!"
        )
        self.category = Category(
            category_name="Examinations",
            description="Semester Exam Timetables and Circulars"
        )
        db.session.add_all([self.admin, self.student, self.category])
        db.session.commit()

    def tearDown(self):
        """Tear down database session and drop all tables."""
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    # -----------------------------------------------------------------------
    # 1. User & Password Security Tests
    # -----------------------------------------------------------------------

    def test_password_hashing_security(self):
        """Verify passwords are never stored in plaintext and hashing works correctly."""
        self.assertNotEqual(self.admin.password_hash, "SecureAdminPassword123!")
        self.assertTrue(self.admin.password_hash.startswith("pbkdf2:sha256"))
        self.assertTrue(self.admin.check_password("SecureAdminPassword123!"))
        self.assertFalse(self.admin.check_password("WrongPassword"))

        # Verify short passwords rejected
        with self.assertRaises(ValueError):
            self.admin.set_password("123")

    def test_user_unique_email_constraint(self):
        """Verify unique email constraint prevents duplicate account creation."""
        duplicate_user = User(
            full_name="Another Admin",
            email="admin@test.edu",  # Duplicate email
            password="AnotherPassword123!"
        )
        db.session.add(duplicate_user)
        with self.assertRaises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    # -----------------------------------------------------------------------
    # 2. Role-Based Authorization Enforcement Tests
    # -----------------------------------------------------------------------

    def test_role_attributes(self):
        """Verify role properties for student vs admin."""
        self.assertTrue(self.admin.is_admin)
        self.assertFalse(self.admin.is_student)
        self.assertTrue(self.admin.can_manage_notices())

        self.assertFalse(self.student.is_admin)
        self.assertTrue(self.student.is_student)
        self.assertFalse(self.student.can_manage_notices())

    def test_students_cannot_modify_admin_records(self):
        """Enforce requirement: Ensure students cannot modify admin-only records."""
        notice = Notice(
            title="Important Exam Notice",
            uploaded_by=self.admin.id,
            category_id=self.category.id
        )
        db.session.add(notice)
        db.session.commit()

        # Admin is permitted
        self.assertTrue(self.admin.can_modify_notice(notice))
        assert_can_modify_notice(self.admin, notice)  # Should not raise

        # Student is blocked
        self.assertFalse(self.student.can_modify_notice(notice))
        with self.assertRaises(PermissionError):
            assert_can_modify_notice(self.student, notice)

        with self.assertRaises(PermissionError):
            assert_can_manage_categories(self.student)

    # -----------------------------------------------------------------------
    # 3. Category & Relational Mapping Tests
    # -----------------------------------------------------------------------

    def test_category_creation_and_uniqueness(self):
        """Verify category creation and unique constraint."""
        cat = Category(category_name="Placements", description="Campus drives")
        db.session.add(cat)
        db.session.commit()

        duplicate_cat = Category(category_name="Placements")
        db.session.add(duplicate_cat)
        with self.assertRaises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    # -----------------------------------------------------------------------
    # 4. Notice CRUD & Relationships Tests
    # -----------------------------------------------------------------------

    def test_notice_crud_operations(self):
        """Test full notice lifecycle: Create, Read, Update, Delete with relationships."""
        now = datetime.now(timezone.utc)
        deadline = now + timedelta(days=5)

        # Create Notice
        notice = Notice(
            title="Mid-Term Examination Schedule Nov 2026",
            description="Detailed timetable for all engineering departments.",
            original_filename="timetable_nov2026.pdf",
            stored_filename="20261107_timetable.pdf",
            file_type="pdf",
            extracted_text="SEMESTER 5 EXAMINATION TIME TABLE COMMENCING NOV 20",
            event_date=now + timedelta(days=10),
            deadline=deadline,
            venue="Exam Hall Block B",
            department="Computer Science",
            eligibility="All 3rd Year Students",
            category_id=self.category.id,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=self.admin.id
        )
        db.session.add(notice)
        db.session.commit()

        self.assertIsNotNone(notice.id)
        self.assertEqual(notice.category.category_name, "Examinations")
        self.assertEqual(notice.uploader.full_name, "Admin Test")
        self.assertFalse(notice.is_expired)

        # Update Notice
        notice.venue = "Exam Hall Block A & B"
        db.session.commit()
        updated_notice = db.session.get(Notice, notice.id)
        self.assertEqual(updated_notice.venue, "Exam Hall Block A & B")

        # Notice to_dict() serialization
        data = notice.to_dict()
        self.assertEqual(data["title"], "Mid-Term Examination Schedule Nov 2026")
        self.assertEqual(data["category_name"], "Examinations")
        self.assertEqual(data["uploader_name"], "Admin Test")

    # -----------------------------------------------------------------------
    # 5. Saved Notices & Duplicate Prevention Tests
    # -----------------------------------------------------------------------

    def test_saved_notices_duplicate_prevention(self):
        """Enforce requirement: Avoid duplicate saved notices."""
        notice = Notice(
            title="Placement Drive - Tech Corp",
            category_id=self.category.id,
            uploaded_by=self.admin.id
        )
        db.session.add(notice)
        db.session.commit()

        # First save: should succeed
        save1 = SavedNotice(user_id=self.student.id, notice_id=notice.id)
        db.session.add(save1)
        db.session.commit()
        self.assertIsNotNone(save1.id)

        # Second save of same notice: must fail due to unique constraint uq_user_notice_save
        save2 = SavedNotice(user_id=self.student.id, notice_id=notice.id)
        db.session.add(save2)
        with self.assertRaises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    def test_data_access_save_notice_handles_duplicate(self):
        """Verify DAL save_notice_for_user gracefully catches duplicates and raises ValueError."""
        notice = data_access.create_notice(
            title="Cultural Fest Registration",
            acting_user=self.admin,
            category_id=self.category.id
        )

        saved = data_access.save_notice_for_user(self.student.id, notice.id)
        self.assertIsNotNone(saved.id)

        # Duplicate attempt via data access layer
        with self.assertRaises(ValueError) as ctx:
            data_access.save_notice_for_user(self.student.id, notice.id)
        self.assertIn("already saved", str(ctx.exception))

    # -----------------------------------------------------------------------
    # 6. Reminder Settings Tests
    # -----------------------------------------------------------------------

    def test_reminder_settings_configuration(self):
        """Verify reminder configuration for notice deadlines."""
        notice = Notice(
            title="Fee Payment Final Reminder",
            deadline=datetime.now(timezone.utc) + timedelta(days=3),
            category_id=self.category.id,
            uploaded_by=self.admin.id
        )
        db.session.add(notice)
        db.session.commit()

        reminder_time = datetime.now(timezone.utc) + timedelta(days=2)
        reminder = ReminderSetting(
            user_id=self.student.id,
            notice_id=notice.id,
            reminder_date=reminder_time,
            reminder_type=ReminderSetting.TYPE_EMAIL,
            is_enabled=True
        )
        db.session.add(reminder)
        db.session.commit()

        self.assertIsNotNone(reminder.id)
        self.assertEqual(reminder.user.email, "student@test.edu")
        self.assertEqual(reminder.notice.title, "Fee Payment Final Reminder")

    # -----------------------------------------------------------------------
    # 7. Cascade Deletion Tests
    # -----------------------------------------------------------------------

    def test_cascade_delete_notice(self):
        """Verify deleting a notice automatically cleans up bookmarks and reminders."""
        notice = Notice(
            title="Temporary Notice",
            category_id=self.category.id,
            uploaded_by=self.admin.id
        )
        db.session.add(notice)
        db.session.commit()

        save = SavedNotice(user_id=self.student.id, notice_id=notice.id)
        reminder = ReminderSetting(
            user_id=self.student.id,
            notice_id=notice.id,
            reminder_date=datetime.now(timezone.utc) + timedelta(days=1)
        )
        db.session.add_all([save, reminder])
        db.session.commit()

        notice_id = notice.id
        # Delete notice
        db.session.delete(notice)
        db.session.commit()

        # Bookmarks and reminders should cascade-delete
        self.assertEqual(SavedNotice.query.filter_by(notice_id=notice_id).count(), 0)
        self.assertEqual(ReminderSetting.query.filter_by(notice_id=notice_id).count(), 0)

    # -----------------------------------------------------------------------
    # 8. Data Access Layer CRUD & Authorization Tests
    # -----------------------------------------------------------------------

    def test_data_access_create_notice_authorization(self):
        """Verify that only admin users can create notices via data_access."""
        # Student attempting to create notice must raise PermissionError
        with self.assertRaises(PermissionError):
            data_access.create_notice(
                title="Unauthorized Student Notice",
                acting_user=self.student
            )

        # Admin succeeds
        notice = data_access.create_notice(
            title="Authorized Admin Circular",
            acting_user=self.admin,
            department="Computer Science",
            category_id=self.category.id
        )
        self.assertIsNotNone(notice.id)

        # Student attempting to update notice must raise PermissionError
        with self.assertRaises(PermissionError):
            data_access.update_notice(
                notice_id=notice.id,
                acting_user=self.student,
                title="Hacked Notice Title"
            )

        # Student attempting to delete notice must raise PermissionError
        with self.assertRaises(PermissionError):
            data_access.delete_notice(
                notice_id=notice.id,
                acting_user=self.student
            )


if __name__ == "__main__":
    unittest.main()
