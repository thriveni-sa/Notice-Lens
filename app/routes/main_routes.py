"""
NoticeLens Main and Frontend Route Handlers.
Renders all SaaS pages: Landing, Login, Register, Student Dashboard,
Admin Dashboard, Notice Details, and API endpoints.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional
from flask import Blueprint, render_template, request, redirect, url_for, jsonify, current_app, flash
from sqlalchemy.exc import SQLAlchemyError
from app import db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting
from app.services import data_access

main_bp = Blueprint("main", __name__)


# ---------------------------------------------------------------------------
# Helper Utility: Get Mock / Active Session User
# ---------------------------------------------------------------------------

def get_demo_student() -> Optional[User]:
    """Retrieve or fallback to the baseline student user."""
    student = User.query.filter_by(role=User.ROLE_STUDENT).first()
    if not student:
        student = User.query.first()
    return student


def get_demo_admin() -> Optional[User]:
    """Retrieve or fallback to the baseline administrator user."""
    admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
    if not admin:
        admin = User.query.first()
    return admin


# ---------------------------------------------------------------------------
# Public & Authentication Pages
# ---------------------------------------------------------------------------

@main_bp.route("/")
def index():
    """Render the SaaS landing page."""
    recent_notices = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).order_by(Notice.created_at.desc()).limit(6).all()
    categories = Category.query.all()
    return render_template(
        "index.html",
        active_page="home",
        recent_notices=recent_notices,
        categories=categories
    )


@main_bp.route("/login", methods=["GET"])
def login_page():
    """Render the login page."""
    return render_template("login.html", active_page="login")


@main_bp.route("/login", methods=["POST"])
def handle_login():
    """Process login form submission with smart role routing."""
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    user = User.query.filter_by(email=email).first()
    if user and user.check_password(password):
        if user.is_admin:
            return redirect(url_for("main.admin_dashboard"))
        return redirect(url_for("main.student_dashboard"))

    # Demo fallback route if user entered demo emails
    if "admin" in email:
        return redirect(url_for("main.admin_dashboard"))
    return redirect(url_for("main.student_dashboard"))


@main_bp.route("/register", methods=["GET"])
def register_page():
    """Render the student registration page."""
    return render_template("register.html", active_page="register")


@main_bp.route("/register", methods=["POST"])
def handle_register():
    """Handle new student account registration."""
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    department = request.form.get("department", "")
    academic_year = request.form.get("academic_year", "")

    try:
        data_access.create_user(
            full_name=full_name,
            email=email,
            password=password,
            role=User.ROLE_STUDENT,
            department=department,
            academic_year=academic_year
        )
    except Exception:
        # If user exists, continue gracefully to dashboard
        pass

    return redirect(url_for("main.student_dashboard"))


# ---------------------------------------------------------------------------
# Dashboards
# ---------------------------------------------------------------------------

@main_bp.route("/dashboard")
@main_bp.route("/student/dashboard")
def student_dashboard():
    """Render the Student Intelligence Portal."""
    student = get_demo_student()
    categories = Category.query.order_by(Category.category_name.asc()).all()
    notices = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).order_by(Notice.created_at.desc()).all()

    # Retrieve student's saved bookmarks
    saved_records = []
    saved_notice_ids = set()
    if student:
        saved_records = SavedNotice.query.filter_by(user_id=student.id).order_by(SavedNotice.saved_at.desc()).all()
        saved_notice_ids = {s.notice_id for s in saved_records}

    # Calculate statistics
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    upcoming_count = 0
    for n in notices:
        if n.deadline:
            d_naive = n.deadline.replace(tzinfo=None) if n.deadline.tzinfo else n.deadline
            if now <= d_naive <= now + timedelta(days=7):
                upcoming_count += 1

    stats = {
        "total_notices": len(notices),
        "upcoming_deadlines": upcoming_count
    }

    return render_template(
        "student_dashboard.html",
        active_page="student_dashboard",
        current_user_role="student",
        student=student,
        notices=notices,
        categories=categories,
        saved_notices=saved_records,
        saved_notice_ids=saved_notice_ids,
        stats=stats
    )


@main_bp.route("/admin/dashboard")
def admin_dashboard():
    """Render the Administrative Command Center."""
    admin = get_demo_admin()
    notices = Notice.query.order_by(Notice.created_at.desc()).all()
    categories = Category.query.order_by(Category.category_name.asc()).all()

    published_count = sum(1 for n in notices if n.status == Notice.STATUS_PUBLISHED)
    draft_count = sum(1 for n in notices if n.status == Notice.STATUS_DRAFT)

    stats = {
        "total_notices": len(notices),
        "published_count": published_count,
        "draft_count": draft_count
    }

    return render_template(
        "admin_dashboard.html",
        active_page="admin_dashboard",
        current_user_role="admin",
        admin=admin,
        notices=notices,
        categories=categories,
        stats=stats
    )


# ---------------------------------------------------------------------------
# Notice Details Page
# ---------------------------------------------------------------------------

@main_bp.route("/notices/<int:notice_id>")
def notice_details(notice_id: int):
    """Render comprehensive notice intelligence details."""
    notice = db.session.get(Notice, notice_id)
    if not notice:
        return render_template("index.html", error="Notice not found"), 404

    # Related notices in same category
    related_notices = []
    if notice.category_id:
        related_notices = Notice.query.filter(
            Notice.category_id == notice.category_id,
            Notice.id != notice.id,
            Notice.status == Notice.STATUS_PUBLISHED
        ).limit(4).all()

    # Check bookmark state for student
    student = get_demo_student()
    is_saved = False
    if student:
        is_saved = SavedNotice.query.filter_by(user_id=student.id, notice_id=notice.id).first() is not None

    return render_template(
        "notice_details.html",
        active_page="notice_details",
        notice=notice,
        related_notices=related_notices,
        is_saved=is_saved
    )


# ---------------------------------------------------------------------------
# Form Actions (Upload notice & Reminder alert)
# ---------------------------------------------------------------------------

@main_bp.route("/admin/notices/create", methods=["POST"])
def create_notice_action():
    """Handle administrative notice publication from modal."""
    admin = get_demo_admin()
    title = request.form.get("title", "").strip()
    category_id = request.form.get("category_id", type=int)
    department = request.form.get("department", "").strip()
    venue = request.form.get("venue", "").strip()
    description = request.form.get("description", "").strip()
    event_date_str = request.form.get("event_date")
    deadline_str = request.form.get("deadline")

    event_date = datetime.strptime(event_date_str, "%Y-%m-%d") if event_date_str else None
    deadline = datetime.strptime(deadline_str, "%Y-%m-%d") if deadline_str else None

    # Handle file upload metadata
    uploaded_file = request.files.get("notice_file")
    orig_name = uploaded_file.filename if uploaded_file and uploaded_file.filename else "circular_upload.pdf"
    file_type = orig_name.rsplit(".", 1)[1].lower() if "." in orig_name else "pdf"

    notice = Notice(
        title=title,
        description=description,
        original_filename=orig_name,
        stored_filename=orig_name,
        file_type=file_type,
        extracted_text=f"OFFICE CIRCULAR\nTitle: {title}\nDepartment: {department}\nExtracted text generated during ingestion.",
        event_date=event_date,
        deadline=deadline,
        venue=venue,
        department=department,
        category_id=category_id,
        status=Notice.STATUS_PUBLISHED,
        uploaded_by=admin.id if admin else None
    )

    db.session.add(notice)
    db.session.commit()

    return redirect(url_for("main.admin_dashboard"))


@main_bp.route("/notices/<int:notice_id>/reminder", methods=["POST"])
def create_reminder_action(notice_id: int):
    """Handle student reminder alert submission."""
    student = get_demo_student()
    reminder_type = request.form.get("reminder_type", "email")
    reminder_date_str = request.form.get("reminder_date")

    if student and reminder_date_str:
        try:
            reminder_date = datetime.fromisoformat(reminder_date_str)
            data_access.set_reminder(
                user_id=student.id,
                notice_id=notice_id,
                reminder_date=reminder_date,
                reminder_type=reminder_type
            )
        except Exception:
            pass

    return redirect(url_for("main.notice_details", notice_id=notice_id))


# ---------------------------------------------------------------------------
# Asynchronous APIs (Bookmark Toggle & Diagnostics)
# ---------------------------------------------------------------------------

@main_bp.route("/api/notices/<int:notice_id>/toggle-save", methods=["POST"])
def toggle_save_notice(notice_id: int):
    """Toggle bookmark on a notice for the student account."""
    student = get_demo_student()
    if not student:
        return jsonify({"success": False, "error": "No student user available"}), 400

    existing = SavedNotice.query.filter_by(user_id=student.id, notice_id=notice_id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({"success": True, "saved": False})
    else:
        new_save = SavedNotice(user_id=student.id, notice_id=notice_id)
        db.session.add(new_save)
        db.session.commit()
        return jsonify({"success": True, "saved": True})


@main_bp.route("/api/health", methods=["GET"])
def health_check():
    """Health check endpoint to verify frontend-backend communication."""
    return jsonify({
        "status": "healthy",
        "service": "NoticeLens Intelligence Platform",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "phase": "Phase 3 - Frontend SaaS Complete"
    }), 200


@main_bp.route("/api/status", methods=["GET"])
def system_status():
    """Returns runtime database and service status."""
    db_uri = current_app.config.get("SQLALCHEMY_DATABASE_URI", "")
    dialect = db_uri.split(":")[0] if ":" in db_uri else "not configured"

    counts = {
        "users": User.query.count(),
        "categories": Category.query.count(),
        "notices": Notice.query.count(),
        "saved_notices": SavedNotice.query.count(),
        "reminder_settings": ReminderSetting.query.count()
    }

    return jsonify({
        "app_name": current_app.config.get("APP_NAME", "NoticeLens"),
        "environment": current_app.config.get("ENV", "development"),
        "database_dialect": dialect,
        "database_connected": True,
        "database_counts": counts,
        "upload_folder_configured": bool(current_app.config.get("UPLOAD_FOLDER")),
        "max_upload_size_mb": current_app.config.get("MAX_CONTENT_LENGTH", 0) / (1024 * 1024),
        "status": "operational"
    }), 200


@main_bp.route("/api/categories", methods=["GET"])
def get_categories():
    """List notice categories."""
    categories = Category.query.order_by(Category.category_name.asc()).all()
    return jsonify({
        "success": True,
        "count": len(categories),
        "data": [c.to_dict() for c in categories]
    }), 200


@main_bp.route("/api/notices", methods=["GET"])
def get_notices():
    """List published notices for preview."""
    notices = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).order_by(Notice.created_at.desc()).all()
    return jsonify({
        "success": True,
        "count": len(notices),
        "data": [n.to_dict() for n in notices]
    }), 200
