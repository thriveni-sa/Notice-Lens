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
from app.models import User, Category, Notice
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
        ("Examinations", "Semester examination schedules, hall tickets, revaluation, and grading circulars."),
        ("Placements & Internships", "Campus placement drives, corporate interviews, eligibility, and internships."),
        ("Admissions", "Enrollment deadlines, fee structures, registration circulars, and course intake."),
        ("Events & Workshops", "Technical symposiums, hackathons, guest lectures, and cultural fests."),
        ("Scholarships", "Government and merit-based scholarship announcements, criteria, and forms."),
        ("General Notices", "Official institutional circulars, campus facility updates, and holiday lists.")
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
            full_name="Alex Student",
            email=student_email,
            role=User.ROLE_STUDENT,
            department="Computer Science",
            academic_year="3rd Year",
            password=student_pass
        )
        db.session.add(student_user)
        logger.info("  + Created default Student account: %s", student_email)

    db.session.commit()

    # Seed an introductory notice if no notices exist
    if Notice.query.count() == 0:
        general_cat = Category.query.filter_by(category_name="General Notices").first()
        welcome_notice = Notice(
            title="Welcome to NoticeLens Intelligence Platform",
            description="NoticeLens is active and monitoring college circulars. Students can search, save notices, and set calendar reminders.",
            original_filename="welcome_circular.pdf",
            stored_filename="welcome_circular.pdf",
            file_type="pdf",
            extracted_text="NOTICE: Welcome all students and faculty to the NoticeLens platform. All circulars will now be indexed and searchable.",
            event_date=datetime.now(timezone.utc) + timedelta(days=7),
            deadline=datetime.now(timezone.utc) + timedelta(days=14),
            venue="Main Auditorium / Online Portal",
            department="Campus Wide",
            eligibility="All Students & Faculty",
            category_id=general_cat.id if general_cat else None,
            status=Notice.STATUS_PUBLISHED,
            uploaded_by=admin_user.id if admin_user else None
        )
        db.session.add(welcome_notice)
        db.session.commit()
        logger.info("  + Seeded introductory notice.")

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
