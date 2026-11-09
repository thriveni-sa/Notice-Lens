"""
NoticeLens Main and Frontend Route Handlers.
Implements complete authentication, role-based redirection, protected dashboards,
document uploads, OCR processing, candidate review, and secure file delivery.
"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse
from flask import (
    Blueprint, render_template, request, redirect, url_for,
    jsonify, current_app, flash, session, g, abort, send_from_directory
)
from werkzeug.utils import secure_filename
from sqlalchemy.exc import SQLAlchemyError
from app import db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting, Notification
from app.services import data_access, notification_service
from app.services.ocr_service import OCRService
from app.services.categorizer import categorize_notice
from app.services.personalization import rank_notices_for_student, calculate_notice_relevance
from app.services.calendar_service import generate_ics_calendar
from app.services.email_service import send_deadline_email
from app.utils import validate_file_upload, generate_stored_filename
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
    """
    Render the Student Intelligence Portal (Protected for authenticated users).
    Supports keyword search, multi-field filtering, personalized recommendations,
    upcoming events, and saved notices management.
    """
    student = g.current_user
    categories = Category.query.order_by(Category.category_name.asc()).all()

    # Query Parameters
    search_query = request.args.get("q", "").strip()
    selected_category = request.args.get("category", "").strip()
    selected_department = request.args.get("department", "").strip()
    event_filter = request.args.get("event_filter", "").strip()
    deadline_filter = request.args.get("deadline_filter", "").strip()
    sort_by = request.args.get("sort_by", "recent").strip()
    view_mode = request.args.get("view", "all").strip()

    # Retrieve student's saved bookmarks
    saved_records = SavedNotice.query.filter_by(user_id=student.id).order_by(SavedNotice.saved_at.desc()).all()
    saved_notice_ids = {s.notice_id for s in saved_records}

    # Search & Filter notices using Data Access Layer
    filtered_notices = data_access.search_and_filter_notices(
        query_str=search_query,
        category_name=selected_category if selected_category and selected_category.lower() != "all" else None,
        department=selected_department if selected_department and selected_department.lower() != "all" else None,
        event_date_filter=event_filter,
        deadline_filter=deadline_filter,
        sort_by=sort_by,
        status=Notice.STATUS_PUBLISHED
    )

    # Personalization Ranking (Prioritize without hiding other notices)
    ranked_notices = rank_notices_for_student(filtered_notices, student)

    # Extract high-priority personalized recommendations (Score >= 10.0 or explicit match)
    all_published = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).all()
    all_ranked = rank_notices_for_student(all_published, student)
    recommended_items = [item for item in all_ranked if item["is_recommended"]][:4]

    # Automatically evaluate pending reminders & approaching deadline alerts
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    notification_service.generate_reminders_and_alerts(now=now)

    # Dedicated upcoming deadlines with countdown metrics
    upcoming_deadlines_query = Notice.query.filter(
        Notice.status == Notice.STATUS_PUBLISHED,
        Notice.deadline.isnot(None),
        Notice.deadline >= now
    ).order_by(Notice.deadline.asc()).limit(8).all()

    upcoming_deadlines_data = []
    for d_notice in upcoming_deadlines_query:
        d_naive = d_notice.deadline.replace(tzinfo=None) if d_notice.deadline.tzinfo else d_notice.deadline
        diff = d_naive - now
        days_left = diff.days
        hours_left = max(0, int(diff.total_seconds() // 3600))

        if days_left <= 1:
            urgency = "critical"
            badge_label = "Due Within 24h"
        elif days_left <= 3:
            urgency = "urgent"
            badge_label = f"{days_left} Days Left"
        elif days_left <= 7:
            urgency = "approaching"
            badge_label = f"{days_left} Days Left"
        else:
            urgency = "normal"
            badge_label = f"{days_left} Days Left"

        upcoming_deadlines_data.append({
            "notice": d_notice,
            "deadline": d_notice.deadline,
            "days_left": days_left,
            "hours_left": hours_left,
            "urgency": urgency,
            "badge_label": badge_label
        })

    # Student active reminders and in-app notifications
    student_reminders = ReminderSetting.query.filter_by(user_id=student.id).order_by(ReminderSetting.reminder_date.asc()).all()
    reminded_notice_ids = {r.notice_id: r for r in student_reminders if r.is_enabled}
    student_notifications = notification_service.get_user_notifications(student.id, unread_only=False, limit=10)

    # Upcoming campus events
    upcoming_events = Notice.query.filter(
        Notice.status == Notice.STATUS_PUBLISHED,
        Notice.event_date.isnot(None),
        Notice.event_date >= now
    ).order_by(Notice.event_date.asc()).limit(5).all()

    # Calculate statistics
    upcoming_deadlines_count = sum(
        1 for n in all_published
        if n.deadline and (now <= (n.deadline.replace(tzinfo=None) if n.deadline.tzinfo else n.deadline) <= now + timedelta(days=7))
    )

    stats = {
        "total_notices": len(all_published),
        "upcoming_deadlines": upcoming_deadlines_count,
        "saved_count": len(saved_records),
        "recommended_count": len(recommended_items),
        "categories_count": len(categories)
    }

    return render_template(
        "student_dashboard.html",
        active_page="student_dashboard",
        current_user_role="student",
        student=student,
        notices=filtered_notices,
        ranked_notices=ranked_notices,
        recommended_notices=recommended_items,
        upcoming_events=upcoming_events,
        upcoming_deadlines=upcoming_deadlines_data,
        student_reminders=student_reminders,
        reminded_notice_ids=reminded_notice_ids,
        student_notifications=student_notifications,
        categories=categories,
        saved_notices=saved_records,
        saved_notice_ids=saved_notice_ids,
        stats=stats,
        search_query=search_query,
        selected_category=selected_category,
        selected_department=selected_department,
        event_filter=event_filter,
        deadline_filter=deadline_filter,
        sort_by=sort_by,
        view_mode=view_mode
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
# Notice Details & Attachment Serving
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


@main_bp.route("/uploads/<path:filename>")
def serve_uploaded_file(filename: str):
    """Securely serve uploaded notice files preventing directory traversal."""
    clean_filename = secure_filename(filename)
    upload_folder = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    target_path = (upload_folder / clean_filename).resolve()

    if not str(target_path).startswith(str(upload_folder)) or not target_path.is_file():
        abort(404)

    return send_from_directory(str(upload_folder), clean_filename)


# ---------------------------------------------------------------------------
# Step 1 & 2 & 3: Notice Ingestion & OCR Processing Pipeline
# ---------------------------------------------------------------------------

@main_bp.route("/admin/notices/create", methods=["POST"])
@main_bp.route("/admin/notices/upload", methods=["POST"])
@admin_required
def create_notice_action():
    """
    Handle administrative notice upload and automated OCR processing.
    Validates file extension, MIME type, and size; executes OCR extraction;
    creates notice in DRAFT status and redirects to verification review.
    """
    admin = g.current_user
    uploaded_file = request.files.get("notice_file") or request.files.get("file")

    allowed_exts = current_app.config.get("ALLOWED_EXTENSIONS", {"pdf", "png", "jpg", "jpeg"})
    is_valid_file, file_err = validate_file_upload(uploaded_file, allowed_exts)
    if not is_valid_file:
        flash(file_err or "Please select a valid notice document (PDF, PNG, JPG).", "danger")
        return redirect(url_for("main.admin_dashboard"))

    # Secure file persistence
    original_name = secure_filename(uploaded_file.filename)
    stored_name = generate_stored_filename(original_name)
    upload_folder = Path(current_app.config["UPLOAD_FOLDER"])
    upload_folder.mkdir(parents=True, exist_ok=True)
    saved_path = upload_folder / stored_name
    uploaded_file.save(str(saved_path))

    # OCR and metadata extraction
    ocr_service = OCRService(tesseract_cmd=current_app.config.get("TESSERACT_CMD"))
    ocr_result = ocr_service.process_document(str(saved_path))

    extracted_text = ocr_result.get("text", "")
    metadata = ocr_result.get("candidate_metadata", {})
    file_type = ocr_result.get("file_type", original_name.rsplit(".", 1)[-1].lower())

    provided_title = request.form.get("title", "").strip()
    candidate_title = provided_title or metadata.get("event_name") or Path(original_name).stem.replace("_", " ").title()

    # Rule-based Category matching using categorizer engine
    category_id = request.form.get("category_id", type=int)
    if not category_id:
        predicted_category_name = categorize_notice(text=extracted_text, title=candidate_title)
        matched_cat = Category.query.filter(Category.category_name.ilike(predicted_category_name)).first()
        if not matched_cat:
            matched_cat = Category.query.filter_by(category_name="Other").first()
        if matched_cat:
            category_id = matched_cat.id

    # Important security rule: Notice initially stored strictly as DRAFT
    # Never publish unverified extracted deadlines automatically.
    notice = Notice(
        title=candidate_title,
        description=request.form.get("description", "").strip() or None,
        original_filename=original_name,
        stored_filename=stored_name,
        file_type=file_type,
        extracted_text=extracted_text or None,
        event_date=metadata.get("event_date"),
        deadline=metadata.get("deadline"),
        venue=metadata.get("venue"),
        department=metadata.get("department") or request.form.get("department", "").strip() or None,
        eligibility=metadata.get("eligibility"),
        category_id=category_id,
        status=Notice.STATUS_DRAFT,
        uploaded_by=admin.id
    )

    db.session.add(notice)
    db.session.commit()

    if ocr_result.get("warning"):
        flash(f"Document ingested: {ocr_result['warning']}", "warning")
    else:
        flash("Document processed with OCR! Review candidate fields and verify deadlines before publishing.", "info")

    return redirect(url_for("main.review_notice", notice_id=notice.id))


# ---------------------------------------------------------------------------
# Step 5: Review and Publishing
# ---------------------------------------------------------------------------

@main_bp.route("/admin/notices/<int:notice_id>/review", methods=["GET"])
@admin_required
def review_notice(notice_id: int):
    """Review and verify extracted OCR text and candidate metadata before publishing."""
    notice = db.session.get(Notice, notice_id)
    if not notice:
        abort(404)

    categories = Category.query.order_by(Category.category_name.asc()).all()
    return render_template(
        "admin_review.html",
        active_page="admin_dashboard",
        notice=notice,
        categories=categories
    )


@main_bp.route("/admin/notices/<int:notice_id>/publish", methods=["POST"])
@admin_required
def publish_reviewed_notice(notice_id: int):
    """Update verified fields and publish notice live or save changes as draft."""
    notice = db.session.get(Notice, notice_id)
    if not notice:
        abort(404)

    title = request.form.get("title", "").strip()
    if not title:
        flash("Notice title cannot be empty.", "danger")
        return redirect(url_for("main.review_notice", notice_id=notice.id))

    notice.title = title
    notice.category_id = request.form.get("category_id", type=int) or notice.category_id
    notice.department = request.form.get("department", "").strip() or None
    notice.venue = request.form.get("venue", "").strip() or None
    notice.eligibility = request.form.get("eligibility", "").strip() or None
    notice.description = request.form.get("description", "").strip() or None
    notice.extracted_text = request.form.get("extracted_text", "").strip() or None

    # Parse verified dates safely
    event_date_str = request.form.get("event_date", "").strip()
    deadline_str = request.form.get("deadline", "").strip()
    if event_date_str:
        try:
            notice.event_date = datetime.strptime(event_date_str, "%Y-%m-%d")
        except ValueError:
            pass
    else:
        notice.event_date = None

    if deadline_str:
        try:
            notice.deadline = datetime.strptime(deadline_str, "%Y-%m-%d")
        except ValueError:
            pass
    else:
        notice.deadline = None

    action = request.form.get("action", "publish")
    if action == "publish":
        notice.status = Notice.STATUS_PUBLISHED
        db.session.commit()
        flash(f"Notice '{notice.title}' has been verified and published live to students!", "success")
    elif action == "archive":
        notice.status = Notice.STATUS_ARCHIVED
        db.session.commit()
        flash(f"Notice '{notice.title}' has been moved to archives.", "info")
    else:
        notice.status = Notice.STATUS_DRAFT
        db.session.commit()
        flash(f"Draft changes saved for notice '{notice.title}'.", "info")

    return redirect(url_for("main.admin_dashboard"))


@main_bp.route("/admin/notices/<int:notice_id>/edit", methods=["GET"])
@admin_required
def edit_notice_action(notice_id: int):
    """Alias for review_notice to edit notice details."""
    return review_notice(notice_id)


@main_bp.route("/admin/notices/<int:notice_id>/archive", methods=["POST"])
@admin_required
def archive_notice_action(notice_id: int):
    """Archive or un-archive a notice circular."""
    notice = db.session.get(Notice, notice_id)
    if not notice:
        abort(404)

    if notice.status == Notice.STATUS_ARCHIVED:
        notice.status = Notice.STATUS_PUBLISHED
        flash(f"Notice '{notice.title}' restored to published stream.", "success")
    else:
        notice.status = Notice.STATUS_ARCHIVED
        flash(f"Notice '{notice.title}' has been archived.", "info")

    db.session.commit()
    return redirect(url_for("main.admin_dashboard"))


@main_bp.route("/admin/notices/<int:notice_id>/delete", methods=["POST"])
@admin_required
def delete_notice_action(notice_id: int):
    """Delete a notice and clean up uploaded attachment."""
    notice = db.session.get(Notice, notice_id)
    if not notice:
        abort(404)

    title = notice.title
    # Clean up uploaded physical file
    if notice.stored_filename:
        file_path = Path(current_app.config["UPLOAD_FOLDER"]) / notice.stored_filename
        if file_path.exists():
            try:
                file_path.unlink()
            except OSError as err:
                current_app.logger.warning("Failed to delete file %s: %s", file_path, err)

    db.session.delete(notice)
    db.session.commit()
    flash(f"Notice '{title}' was deleted successfully.", "info")
    return redirect(url_for("main.admin_dashboard"))


# ---------------------------------------------------------------------------
# Student Actions, Reminders & Calendar Exports (Phase 7)
# ---------------------------------------------------------------------------

@main_bp.route("/notices/<int:notice_id>/reminder", methods=["POST"])
@main_bp.route("/notices/<int:notice_id>/reminders", methods=["POST"])
@login_required
def create_reminder_action(notice_id: int):
    """
    Handle student reminder configuration with flexible timing presets:
    - 24 hours before (1d)
    - 3 days before (3d)
    - 1 hour before (1h)
    - Custom date & time
    Validates notice is published, has a date, and is not in the past.
    """
    student = g.current_user
    notice = db.session.get(Notice, notice_id)
    if not notice:
        abort(404)

    if notice.status != Notice.STATUS_PUBLISHED:
        flash("Reminders can only be scheduled for published circulars.", "warning")
        return redirect(url_for("main.notice_details", notice_id=notice_id))

    target_date = notice.deadline or notice.event_date
    if not target_date:
        flash("This circular does not contain a verified date or deadline to configure reminders.", "warning")
        return redirect(url_for("main.notice_details", notice_id=notice_id))

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    timing_preset = request.form.get("timing_preset") or request.form.get("reminder_timing", "1d")
    reminder_type = request.form.get("reminder_type", ReminderSetting.TYPE_IN_APP)

    if timing_preset == "custom":
        reminder_date_str = request.form.get("custom_reminder_date") or request.form.get("reminder_date")
        if not reminder_date_str:
            flash("Please specify a custom reminder date and time.", "danger")
            return redirect(url_for("main.notice_details", notice_id=notice_id))
        try:
            reminder_date = datetime.fromisoformat(reminder_date_str)
        except ValueError:
            flash("Invalid date format for custom reminder.", "danger")
            return redirect(url_for("main.notice_details", notice_id=notice_id))
    elif timing_preset == "3d":
        reminder_date = target_date - timedelta(days=3)
    elif timing_preset == "1h":
        reminder_date = target_date - timedelta(hours=1)
    else:  # default '1d' -> 24 hours prior
        reminder_date = target_date - timedelta(days=1)

    try:
        rem = notification_service.create_reminder(
            user_id=student.id,
            notice_id=notice_id,
            reminder_date=reminder_date,
            reminder_type=reminder_type,
            is_enabled=True
        )
        flash(f"Reminder set for {reminder_date.strftime('%b %d, %Y at %I:%M %p')}.", "success")
    except ValueError as val_err:
        flash(str(val_err), "danger")
    except Exception as exc:
        flash("Failed to configure reminder alert.", "danger")

    # If redirected from dashboard or details
    next_url = request.form.get("next") or request.args.get("next")
    if next_url and is_safe_redirect_url(next_url):
        return redirect(next_url)
    return redirect(url_for("main.notice_details", notice_id=notice_id))


@main_bp.route("/notices/<int:notice_id>/calendar.ics", methods=["GET"])
def export_notice_ics(notice_id: int):
    """
    Export notice event details into an RFC 5545 iCalendar (.ics) file.
    Only generates calendar events when a verified date is available.
    """
    notice = db.session.get(Notice, notice_id)
    if not notice:
        abort(404)

    if not notice.event_date and not notice.deadline:
        abort(400, description="Notice does not contain a verified calendar date.")

    try:
        ics_text = generate_ics_calendar(notice)
    except ValueError as err:
        abort(400, description=str(err))

    clean_name = secure_filename(notice.title)[:30] or f"notice_{notice.id}"
    response = current_app.response_class(
        ics_text,
        mimetype="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{clean_name}_event.ics"',
            "Cache-Control": "no-cache"
        }
    )
    return response


@main_bp.route("/api/reminders/<int:reminder_id>/toggle", methods=["POST"])
@login_required
def toggle_reminder_api(reminder_id: int):
    """Toggle a student reminder setting on or off."""
    student = g.current_user
    rem = notification_service.toggle_reminder(reminder_id, student.id)
    if not rem:
        return jsonify({"success": False, "error": "Reminder not found"}), 404
    return jsonify({"success": True, "is_enabled": rem.is_enabled})


@main_bp.route("/api/reminders/<int:reminder_id>/delete", methods=["POST"])
@login_required
def delete_reminder_api(reminder_id: int):
    """Delete a student reminder setting."""
    student = g.current_user
    ok = notification_service.delete_reminder(reminder_id, student.id)
    if not ok:
        return jsonify({"success": False, "error": "Reminder not found"}), 404
    flash("Reminder deleted successfully.", "info")
    if request.is_json:
        return jsonify({"success": True})
    return redirect(url_for("main.student_dashboard"))


@main_bp.route("/api/notifications", methods=["GET"])
@login_required
def get_notifications_api():
    """Retrieve notifications and unread count for authenticated user."""
    student = g.current_user
    notifs = notification_service.get_user_notifications(student.id, unread_only=False, limit=20)
    return jsonify({
        "success": True,
        "unread_count": student.unread_notification_count,
        "data": [n.to_dict() for n in notifs]
    }), 200


@main_bp.route("/api/notifications/<int:notification_id>/read", methods=["POST"])
@login_required
def mark_notification_read_api(notification_id: int):
    """Mark a specific notification as read."""
    student = g.current_user
    ok = notification_service.mark_notification_as_read(notification_id, student.id)
    return jsonify({"success": ok, "unread_count": student.unread_notification_count})


@main_bp.route("/api/notifications/mark-all-read", methods=["POST"])
@login_required
def mark_all_read_api():
    """Mark all notifications as read for current user."""
    student = g.current_user
    count = notification_service.mark_all_notifications_as_read(student.id)
    return jsonify({"success": True, "marked_count": count, "unread_count": 0})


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


@main_bp.route("/api/student/interests", methods=["POST"])
@login_required
def update_interests_action():
    """Update student-selected interest categories for personalized relevance."""
    student = g.current_user
    if not student.is_student:
        return jsonify({"success": False, "error": "Only students can configure interest preferences."}), 403

    data = request.get_json(silent=True) or request.form
    raw_interests = data.get("interests", [])
    if isinstance(raw_interests, str):
        interest_list = [i.strip() for i in raw_interests.split(",") if i.strip()]
    elif isinstance(raw_interests, list):
        interest_list = [str(i).strip() for i in raw_interests if str(i).strip()]
    else:
        interest_list = request.form.getlist("interests")

    data_access.update_user_interests(student.id, interest_list)
    flash("Your notice feed preferences and interests have been updated!", "success")

    if request.is_json:
        return jsonify({"success": True, "interests": student.interest_list})
    return redirect(url_for("main.student_dashboard"))


@main_bp.route("/api/notices/search", methods=["GET"])
def search_notices_api():
    """
    JSON API for live keyword search and filtering across notices:
    Title, extracted text, description, department, and category.
    """
    query_str = request.args.get("q", "").strip()
    category_name = request.args.get("category", "").strip()
    department = request.args.get("department", "").strip()
    event_filter = request.args.get("event_filter", "").strip()
    deadline_filter = request.args.get("deadline_filter", "").strip()
    sort_by = request.args.get("sort_by", "recent").strip()

    notices = data_access.search_and_filter_notices(
        query_str=query_str,
        category_name=category_name if category_name and category_name.lower() != "all" else None,
        department=department if department and department.lower() != "all" else None,
        event_date_filter=event_filter,
        deadline_filter=deadline_filter,
        sort_by=sort_by,
        status=Notice.STATUS_PUBLISHED
    )

    return jsonify({
        "success": True,
        "count": len(notices),
        "data": [n.to_dict() for n in notices]
    }), 200


@main_bp.route("/api/health", methods=["GET"])
def health_check():
    """Health check endpoint to verify frontend-backend communication."""
    return jsonify({
        "status": "healthy",
        "service": "NoticeLens Intelligence Platform",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "phase": "Phase 6 - Notice Intelligence & Search Complete"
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
