"""
Database Initialization Script for NoticeLens.
Sets up database schema, verifies connection, and seeds baseline data.
Can be run via:
    python init_db.py
or
    flask init-db
"""
import os
import sys
import logging
from datetime import datetime, timezone, timedelta
import pymysql
from sqlalchemy.exc import SQLAlchemyError, OperationalError
from app import create_app, db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting, Notification
from config import Config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


def ensure_mysql_database_exists():
    """
    Connect to MySQL server without selecting a database and ensure
    'noticelens_db' exists with utf8mb4 collation.
    """
    host = Config.DB_HOST
    port = int(Config.DB_PORT)
    user = Config.DB_USER
    password = Config.DB_PASSWORD
    db_name = Config.DB_NAME

    try:
        connection = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            charset="utf8mb4"
        )
        with connection.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                f"CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
            )
        connection.commit()
        connection.close()
        logger.info("✔ MySQL database '%s' verified / created.", db_name)
        return True
    except (pymysql.err.OperationalError, ConnectionRefusedError) as exc:
        logger.warning(
            "Could not connect directly to MySQL server (%s:%s): %s\n"
            "  -> Ensure MySQL is running (e.g. net start MySQL, mysqld, or XAMPP/Docker).",
            host, port, exc
        )
        return False
    except Exception as exc:
        logger.error("Unexpected error checking MySQL database: %s", exc)
        return False


def seed_baseline_data():
    """Populate default categories, admin user, and sample data if not present."""
    logger.info("Checking baseline categories...")
    default_categories = [
        ("Examinations", "Semester examination schedules, hall tickets, revaluation, timetables, and grading circulars."),
        ("Workshops", "Hands-on technical workshops, training bootcamps, and faculty development."),
        ("Internships", "Summer internship opportunities, research fellowships, and stipends."),
        ("Hackathons", "Coding competitions, hackathons, ideathons, and innovation challenges."),
        ("College Events", "Cultural fests, sports tournaments, athletics, and annual day celebrations."),
        ("Placements", "Campus placement drives, corporate recruitment, and salary packages."),
        ("Scholarships", "Merit-based scholarships, financial aid, and fee concessions."),
        ("Academic Announcements", "Syllabus updates, attendance requirements, holiday lists, and official circulars."),
        ("Other", "General institutional circulars and miscellaneous notices.")
    ]

    for name, desc in default_categories:
        existing = Category.query.filter_by(category_name=name).first()
        if not existing:
            db.session.add(Category(category_name=name, description=desc))
            logger.info("  + Added category: %s", name)

    db.session.commit()

    logger.info("Checking baseline user accounts...")
    # Admin Account
    admin_email = os.getenv("ADMIN_EMAIL", "admin@college.edu")
    admin_user = User.query.filter_by(email=admin_email).first()
    if not admin_user:
        admin_pass = os.getenv("ADMIN_PASSWORD", "AdminPassword123!")
        admin_user = User(
            full_name="College Administrator",
            email=admin_email,
            role=User.ROLE_ADMIN,
            department="Academic Affairs",
            academic_year=None,
            password=admin_pass
        )
        db.session.add(admin_user)
        logger.info("  + Created default Administrator account: %s", admin_email)

    # Student Account
    student_email = os.getenv("STUDENT_EMAIL", "student@college.edu")
    student_user = User.query.filter_by(email=student_email).first()
    if not student_user:
        student_pass = os.getenv("STUDENT_PASSWORD", "StudentPassword123!")
        student_user = User(
            full_name="Sharanya",
            email=student_email,
            student_id="1SJ22CS001",
            role=User.ROLE_STUDENT,
            department="Computer Science",
            academic_year="3rd Year",
            password=student_pass
        )
        db.session.add(student_user)
        logger.info("  + Created default Student account: %s", student_email)
    else:
        if not student_user.student_id:
            student_user.student_id = "1SJ22CS001"
        if student_user.full_name == "Alex Student":
            student_user.full_name = "Sharanya"
        db.session.add(student_user)

    db.session.commit()

    # Seed realistic notices if Notice count is low
    if Notice.query.count() <= 1:
        cat_map = {c.category_name: c.id for c in Category.query.all()}
        now = datetime.now(timezone.utc)

        notices_to_seed = [
            Notice(
                title="Semester End Examination Nov/Dec 2026 Timetable",
                description="Finalized theory examination timetable and hall ticket release schedule for all undergraduate programs.",
                original_filename="exam_timetable_nov2026.pdf",
                stored_filename="exam_timetable_nov2026.pdf",
                file_type="pdf",
                extracted_text="OFFICE OF THE CONTROLLER OF EXAMINATIONS\nCIRCULAR NO: COE/2026/11-04\nSUBJECT: SEMESTER END THEORY EXAMINATIONS NOV/DEC 2026\n\nAll registered students are hereby notified that final semester examinations will commence on 20th November 2026. Hall tickets will be available for download from the student portal starting 15th November 2026.\n\nMandatory Requirement: 75% minimum attendance required in all registered courses to appear for theory exams.\nFee Clearance Deadline: 10th November 2026, 5:00 PM.",
                event_date=now + timedelta(days=12),
                deadline=now + timedelta(days=3),
                venue="Examination Blocks A, B & C",
                department="All Engineering Departments",
                eligibility="All 2nd, 3rd, and 4th Year B.Tech Students",
                category_id=cat_map.get("Examinations"),
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=admin_user.id if admin_user else None
            ),
            Notice(
                title="Google Summer Internship Campus Recruitment Drive 2026-27",
                description="Summer Software Engineering and Data Science internship recruitment drive by Google for pre-final year students.",
                original_filename="google_internship_circular_2026.pdf",
                stored_filename="google_internship_circular_2026.pdf",
                file_type="pdf",
                extracted_text="TRAINING AND PLACEMENT CELL (T&P)\nINVITATION FOR GOOGLE STEP & SOFTWARE ENGINEERING INTERNSHIP 2026-27\n\nEligible branches: CSE, ISE, ECE, AI&DS.\nRole: Software Engineer Intern (Summer 2027)\nStipend: Rs. 1,10,000 / month\n\nSelection Process:\nRound 1: Online Coding Assessment (LeetCode Hard/Medium)\nRound 2: Technical Interview 1 (Data Structures & Algorithms)\nRound 3: System Design & Googliness Interview\n\nRegister via College Placement Portal before the deadline.",
                event_date=now + timedelta(days=9),
                deadline=now + timedelta(days=5),
                venue="Virtual Assessment & Campus Placement Center",
                department="Computer Science & IT",
                eligibility="Pre-Final Year Students (CGPA >= 8.0, No active backlogs)",
                category_id=cat_map.get("Internships") or cat_map.get("Placements"),
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=admin_user.id if admin_user else None
            ),
            Notice(
                title="Smart India Hackathon 2026 - Internal College Round Registration",
                description="Registration is open for the internal screening round of Smart India Hackathon 2026 hardware and software editions.",
                original_filename="sih_2026_internal_announcement.pdf",
                stored_filename="sih_2026_internal_announcement.pdf",
                file_type="pdf",
                extracted_text="INSTITUTION INNOVATION COUNCIL (IIC)\nCALL FOR PARTICIPATION: SMART INDIA HACKATHON 2026 INTERNAL QUALIFIER\n\nTheme Domains:\n- Smart Automation & AI\n- Renewable Energy & Clean Tech\n- Healthcare & Biomedical Engineering\n- Heritage & Culture Tech\n\nTop 10 shortlisted teams will represent the college at the National Grand Finale with total cash prizes exceeding Rs. 1,00,000.\nMentor registration and team submission form link is attached below.",
                event_date=now + timedelta(days=6),
                deadline=now + timedelta(days=4),
                venue="Innovation Hub & Central Computing Facility",
                department="All Departments",
                eligibility="Interdisciplinary teams of 6 students (at least 1 female teammate)",
                category_id=cat_map.get("Hackathons") or cat_map.get("College Events"),
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=admin_user.id if admin_user else None
            ),
            Notice(
                title="National Post-Matric Merit Scholarship Application 2026-27",
                description="National and State government post-matric merit scholarship application window is active on NSP portal.",
                original_filename="scholarship_announcement_2026.pdf",
                stored_filename="scholarship_announcement_2026.pdf",
                file_type="pdf",
                extracted_text="DIRECTORATE OF STUDENT WELFARE\nGOVERNMENT & INSTITUTIONAL SCHOLARSHIP SCHEMES 2026-27\n\nEligible students belonging to SC/ST/OBC/EWS categories are advised to complete their renewal and fresh applications on the National Scholarship Portal (NSP).\nRequired documents: Income certificate (issued after April 2026), Caste certificate, Bank Passbook copy, Fee receipt, and previous semester marks cards.",
                event_date=now + timedelta(days=20),
                deadline=now + timedelta(days=15),
                venue="Student Welfare Office (Admin Block Room 102)",
                department="All Departments",
                eligibility="Family annual income under Rs. 2.5 LPA; minimum 65% in previous academic year",
                category_id=cat_map.get("Scholarships"),
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=admin_user.id if admin_user else None
            ),
            Notice(
                title="Campus Central Library Extended 24/7 Study Hours for Midterms",
                description="24-hour reading rooms and high-speed research facilities available in the Central Library during exam weeks.",
                original_filename="library_extended_hours.pdf",
                stored_filename="library_extended_hours.pdf",
                file_type="pdf",
                extracted_text="OFFICE OF THE CHIEF LIBRARIAN\nCIRCULAR: 24-HOUR LIBRARY ACCESS DURING EXAMINATION WEEKS\n\nIn view of the upcoming semester evaluations, reading halls on the 2nd and 3rd floors will remain open round-the-clock starting Monday. Free high-speed Wi-Fi, reference section lending, and night cafeteria services will be active.\nPlease maintain silence and register at the security desk after 9:00 PM.",
                event_date=now + timedelta(days=1),
                deadline=now + timedelta(days=30),
                venue="Central Library, Floors 2 & 3",
                department="Campus Wide",
                eligibility="Valid Student Identity Card required for night entry",
                category_id=cat_map.get("Academic Announcements") or cat_map.get("Other"),
                status=Notice.STATUS_PUBLISHED,
                uploaded_by=admin_user.id if admin_user else None
            ),
            Notice(
                title="Annual Inter-Collegiate Athletic Meet & Football Trials 2026",
                description="Draft circular for sports quota trials and varsity football team selections.",
                original_filename="sports_trials_draft.pdf",
                stored_filename="sports_trials_draft.pdf",
                file_type="pdf",
                extracted_text="DEPARTMENT OF PHYSICAL EDUCATION\nANNUAL INTER-COLLEGIATE ATHLETIC MEET & FOOTBALL TRIALS\n\nSelection trials for Men's and Women's football, basketball, and track & field events.",
                event_date=now + timedelta(days=18),
                deadline=now + timedelta(days=10),
                venue="College Main Sports Ground",
                department="Physical Education & Sports",
                eligibility="Open to all bona fide college students with sports medical clearance",
                category_id=cat_map.get("College Events") or cat_map.get("Workshops"),
                status=Notice.STATUS_DRAFT,
                uploaded_by=admin_user.id if admin_user else None
            )
        ]

        for n in notices_to_seed:
            db.session.add(n)
        db.session.commit()
        logger.info("  + Seeded %d comprehensive notice records.", len(notices_to_seed))

        # Seed sample saved notice and reminder for student
        if student_user and len(notices_to_seed) > 0:
            first_notice = notices_to_seed[0]
            second_notice = notices_to_seed[1]
            from app.models import SavedNotice, ReminderSetting
            if not SavedNotice.query.filter_by(user_id=student_user.id, notice_id=first_notice.id).first():
                db.session.add(SavedNotice(user_id=student_user.id, notice_id=first_notice.id))
            if not ReminderSetting.query.filter_by(user_id=student_user.id, notice_id=second_notice.id).first():
                db.session.add(ReminderSetting(
                    user_id=student_user.id,
                    notice_id=second_notice.id,
                    reminder_date=second_notice.deadline - timedelta(days=1),
                    reminder_type=ReminderSetting.TYPE_EMAIL,
                    is_enabled=True
                ))
            db.session.commit()
            logger.info("  + Seeded sample student saved notices and reminders.")

    logger.info("✔ Baseline data seeded successfully.")


def initialize_database(app=None) -> bool:
    """Main database initialization routine."""
    if app is None:
        app = create_app()

    with app.app_context():
        db_uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
        is_mysql = db_uri.startswith("mysql")

        if is_mysql:
            logger.info("Target database dialect: MySQL (PyMySQL)")
            mysql_ready = ensure_mysql_database_exists()
            if not mysql_ready:
                logger.warning(
                    "⚠️  MySQL server is not currently reachable. "
                    "If you are developing locally, you can enable SQLite fallback by setting "
                    "USE_SQLITE_DEV_FALLBACK=True in your .env file."
                )
                if not app.config.get("USE_SQLITE_DEV_FALLBACK", False):
                    logger.error("MySQL connection failed and SQLite fallback is disabled.")
                    return False
        else:
            logger.info("Target database dialect: SQLite fallback (%s)", db_uri)

        try:
            logger.info("Creating database tables...")
            db.create_all()
            logger.info("✔ Database tables created or verified.")

            seed_baseline_data()
            return True
        except OperationalError as exc:
            logger.error("Database operational connection error: %s", exc)
            return False
        except SQLAlchemyError as exc:
            logger.error("SQLAlchemy initialization error: %s", exc)
            return False


if __name__ == "__main__":
    print("=" * 70)
    print(" NoticeLens – Database Initialization Routine (Phase 2)")
    print("=" * 70)
    success = initialize_database()
    if success:
        print("\n✔ Database setup completed successfully!")
        sys.exit(0)
    else:
        print("\n✘ Database setup was incomplete due to connection errors.")
        sys.exit(1)

