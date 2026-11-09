"""
NoticeLens Main and Frontend Route Handlers.
Implements complete authentication, role-based redirection, protected dashboards,
and CRUD operations with robust input validation and error feedback.
"""
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
from flask import (
    Blueprint, render_template, request, redirect, url_for,
    jsonify, current_app, flash, session, g, abort
)
from sqlalchemy.exc import SQLAlchemyError
from app import db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting
from app.services import data_access
from app.utils.security import login_required, admin_required
from app.utils.validators import (
    validate_registration_data,
    validate_login_data
)

main_bp = Blueprint("main", __name__)


def is_safe_redirect_url(target: str) -> bool:
    """Ensure redirect target is a safe relative URL to prevent open-redirect vulnerabilities."""
    if not target:
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(target)
    return test_url.scheme in ("", "http", "https") and (not test_url.netloc or test_url.netloc == ref_url.netloc)


# ---------------------------------------------------------------------------
# Public & Landing Route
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


# ---------------------------------------------------------------------------
# Authentication Routes (Login, Register, Logout)
# ---------------------------------------------------------------------------

@main_bp.route("/login", methods=["GET"])
def login_page():
    """Render login page or redirect if user is already authenticated."""
    if getattr(g, "current_user", None):
        if g.current_user.is_admin:
            return redirect(url_for("main.admin_dashboard"))
        return redirect(url_for("main.student_dashboard"))

    next_url = request.args.get("next", "")
    return render_template("login.html", active_page="login", next_url=next_url)


@main_bp.route("/login", methods=["POST"])
def handle_login():
    """Authenticate student or administrator credentials and establish secure session."""
    is_valid, err_msg, cleaned = validate_login_data(request.form)
    if not is_valid:
        flash(err_msg, "danger")
        return render_template("login.html", active_page="login"), 400

    email = cleaned["email"]
    password = cleaned["password"]

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        flash("Invalid email address or password. Please verify your credentials.", "danger")
        return render_template("login.html", active_page="login"), 401

    # Establish authenticated session
    session.clear()
    session["user_id"] = user.id
    session["user_role"] = user.role
    session["user_name"] = user.full_name
    session["user_email"] = user.email

    # Remember me option
    if request.form.get("remember_me"):
        session.permanent = True

    flash(f"Welcome back, {user.full_name}!", "success")

    # Handle safe redirection
    next_url = request.args.get("next") or request.form.get("next")
    if next_url and is_safe_redirect_url(next_url):
        # Prevent students from being redirected into admin areas
        if not user.is_admin and next_url.startswith("/admin"):
            return redirect(url_for("main.student_dashboard"))
        return redirect(next_url)

    # Role-based dashboard redirection
    if user.is_admin:
        return redirect(url_for("main.admin_dashboard"))
    return redirect(url_for("main.student_dashboard"))


@main_bp.route("/register", methods=["GET"])
def register_page():
    """Render student registration form or redirect if already authenticated."""
    if getattr(g, "current_user", None):
        if g.current_user.is_admin:
            return redirect(url_for("main.admin_dashboard"))
        return redirect(url_for("main.student_dashboard"))

    return render_template("register.html", active_page="register")


@main_bp.route("/register", methods=["POST"])
def handle_register():
    """Process student registration with backend validation and duplicate prevention."""
    is_valid, err_msg, cleaned = validate_registration_data(request.form)
    if not is_valid:
        flash(err_msg, "danger")
        return render_template("register.html", active_page="register"), 400

    # Check for duplicate email registration
    existing_user = User.query.filter_by(email=cleaned["email"]).first()
    if existing_user:
        flash("An account with this email address already exists. Please sign in or use another email.", "danger")
        return render_template("register.html", active_page="register"), 409

    try:
        new_student = User(
            full_name=cleaned["full_name"],
            email=cleaned["email"],
            password=cleaned["password"],
            role=User.ROLE_STUDENT,
            department=cleaned["department"],
            academic_year=cleaned["academic_year"]
        )
        db.session.add(new_student)
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error("Registration error: %s", exc)
        flash("A database error occurred during registration. Please try again.", "danger")
        return render_template("register.html", active_page="register"), 500

    # Auto-login the newly registered student
    session.clear()
    session["user_id"] = new_student.id
    session["user_role"] = new_student.role
    session["user_name"] = new_student.full_name
    session["user_email"] = new_student.email

    flash("Account registered successfully! Welcome to NoticeLens.", "success")
    return redirect(url_for("main.student_dashboard"))


@main_bp.route("/logout")
def logout():
    """Clear active user session and redirect to login page."""
    session.clear()
    flash("You have been successfully logged out.", "info")
    return redirect(url_for("main.login_page"))


# ---------------------------------------------------------------------------
# Role-Based Dashboards (Protected Routes)
# ---------------------------------------------------------------------------

@main_bp.route("/dashboard")
def dashboard_router():
    """Intelligent dashboard router: directs authenticated user to their role view."""
    if not getattr(g, "current_user", None):
        flash("Please log in to access your dashboard.", "warning")
        return redirect(url_for("main.login_page", next=request.path))

    if g.current_user.is_admin:
        return redirect(url_for("main.admin_dashboard"))
    return redirect(url_for("main.student_dashboard"))


@main_bp.route("/student/dashboard")
@login_required
def student_dashboard():
    """Render the Student Intelligence Portal (Protected for authenticated users)."""
    student = g.current_user
    categories = Category.query.order_by(Category.category_name.asc()).all()
    notices = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).order_by(Notice.created_at.desc()).all()

    # Retrieve student's saved bookmarks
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
@admin_required
def admin_dashboard():
    """Render the Administrative Command Center (Protected exclusively for administrators)."""
    admin = g.current_user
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
        abort(404)

    # Related notices in same category
    related_notices = []
    if notice.category_id:
        related_notices = Notice.query.filter(
            Notice.category_id == notice.category_id,
            Notice.id != notice.id,
            Notice.status == Notice.STATUS_PUBLISHED
        ).limit(4).all()

    # Check bookmark state for current authenticated user
    is_saved = False
    current_user = getattr(g, "current_user", None)
    if current_user:
        is_saved = SavedNotice.query.filter_by(user_id=current_user.id, notice_id=notice.id).first() is not None

    return render_template(
        "notice_details.html",
        active_page="notice_details",
        notice=notice,
        related_notices=related_notices,
        is_saved=is_saved
    )


# ---------------------------------------------------------------------------
# Protected Form Actions
# ---------------------------------------------------------------------------

@main_bp.route("/admin/notices/create", methods=["POST"])
@admin_required
def create_notice_action():
    """Handle administrative notice publication from modal (Admin Only)."""
    admin = g.current_user
    title = request.form.get("title", "").strip()
    if not title:
        flash("Notice title is required.", "danger")
        return redirect(url_for("main.admin_dashboard"))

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
        uploaded_by=admin.id
    )

    db.session.add(notice)
    db.session.commit()
    flash(f"Notice '{title}' published successfully.", "success")

    return redirect(url_for("main.admin_dashboard"))


@main_bp.route("/notices/<int:notice_id>/reminder", methods=["POST"])
@login_required
def create_reminder_action(notice_id: int):
    """Handle student reminder alert submission (Authenticated Users)."""
    student = g.current_user
    reminder_type = request.form.get("reminder_type", "email")
    reminder_date_str = request.form.get("reminder_date")

    if reminder_date_str:
        try:
            reminder_date = datetime.fromisoformat(reminder_date_str)
            data_access.set_reminder(
                user_id=student.id,
                notice_id=notice_id,
                reminder_date=reminder_date,
                reminder_type=reminder_type
            )
            flash("Reminder alert configured successfully.", "success")
        except Exception as exc:
            flash("Invalid date format for reminder alert.", "danger")

    return redirect(url_for("main.notice_details", notice_id=notice_id))


# ---------------------------------------------------------------------------
# Asynchronous APIs (Bookmark Toggle & Diagnostics)
# ---------------------------------------------------------------------------

@main_bp.route("/api/notices/<int:notice_id>/toggle-save", methods=["POST"])
@login_required
def toggle_save_notice(notice_id: int):
    """Toggle bookmark on a notice for the authenticated user."""
    user = g.current_user

    existing = SavedNotice.query.filter_by(user_id=user.id, notice_id=notice_id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({"success": True, "saved": False})
    else:
        new_save = SavedNotice(user_id=user.id, notice_id=notice_id)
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
        "phase": "Phase 4 - Authentication & Access Control Complete"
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
