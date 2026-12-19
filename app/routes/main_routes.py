"""
NoticeLens Main and Frontend Route Handlers.
Implements complete authentication, role-based redirection, protected dashboards,
document uploads, OCR processing, candidate review, and secure file delivery.
"""
import os
import re
import secrets
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse, urlencode
from typing import Optional
import requests as http_requests
from flask import (
    Blueprint, render_template, request, redirect, url_for,
    jsonify, current_app, flash, session, g, abort, send_from_directory, Response
)
from werkzeug.utils import secure_filename
from sqlalchemy.exc import SQLAlchemyError
from app import db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting, Notification
from app.services import data_access, notification_service, supabase_faculty, supabase_notices, supabase_portal, supabase_students
from app.services.supabase_client import is_supabase_backend_enabled, check_supabase_connection
from app.services.supabase_auth import (
    authenticate_with_supabase,
    log_activity,
    mint_supabase_session_for_email,
    register_student_account,
    resolve_authorized_oauth_profile,
    send_password_reset,
    sign_out_supabase,
    update_authenticated_password,
    verify_otp_token,
    verify_user_password,
)
from app.services.ocr_service import OCRService
from app.services.categorizer import categorize_notice
from app.services.personalization import rank_notices_for_student, calculate_notice_relevance
from app.services.calendar_service import generate_ics_calendar
from app.services.email_service import send_deadline_email, send_student_welcome_email
from app.utils import validate_file_upload, generate_stored_filename
from app.utils.security import login_required, admin_required, faculty_required
from app.utils.validators import (
    ALLOWED_COLLEGE_NAME,
    validate_email,
    validate_password,
    validate_indian_phone,
    normalize_indian_phone,
    validate_registration_data,
    validate_login_data
)

main_bp = Blueprint("main", __name__)


def _parse_entity_id(raw_id):
    """Parse an integer PK (SQLAlchemy mode) or UUID string (Supabase mode); return None if invalid."""
    if raw_id is None:
        return None
    text_val = str(raw_id).strip()
    if not text_val:
        return None
    if is_supabase_backend_enabled():
        try:
            return str(uuid.UUID(text_val))
        except ValueError:
            return None
    try:
        return int(text_val)
    except ValueError:
        return None


def _current_access_token() -> Optional[str]:
    return getattr(g, "supabase_access_token", None) or session.get("sb_access_token")


def is_safe_redirect_url(target: str) -> bool:
    """Ensure redirect target is a safe relative or same-origin URL to prevent open redirects."""
    if not target or "\\" in target or target.startswith("//"):
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(target)
    return test_url.scheme in ("", "http", "https") and (not test_url.netloc or test_url.netloc == ref_url.netloc)


# ---------------------------------------------------------------------------
# Public & Landing Route
# ---------------------------------------------------------------------------

@main_bp.route("/")
def index():
    """Render the SaaS landing page without exposing private college notices to anonymous visitors."""
    if is_supabase_backend_enabled():
        current_user = getattr(g, "current_user", None)
        tok = _current_access_token()
        if current_user and tok:
            recent_notices = supabase_notices.list_notices(access_token=tok, status="published", approval_status="approved", limit=6)
            categories = supabase_notices.list_categories(access_token=tok)
        else:
            recent_notices = []
            categories = []
    else:
        recent_notices = (
            Notice.query.filter_by(status=Notice.STATUS_PUBLISHED, approval_status=Notice.APPROVAL_APPROVED)
            .order_by(Notice.created_at.desc())
            .limit(6)
            .all()
        )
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

def _establish_flask_session(user_obj, access_token: Optional[str] = None,
                             refresh_token: Optional[str] = None, remember_me: bool = False) -> None:
    """Establish authenticated Flask session cookies cleanly."""
    session.clear()
    session["user_id"] = user_obj.id
    session["user_role"] = user_obj.role
    session["user_name"] = user_obj.full_name
    session["user_email"] = user_obj.email
    if access_token:
        session["sb_access_token"] = access_token
    if refresh_token:
        session["sb_refresh_token"] = refresh_token
    if remember_me:
        session.permanent = True


def _process_login(target_role: Optional[str] = None, template_name: str = "login.html"):
    """Internal helper to authenticate student or admin credentials and establish secure session."""
    is_valid, err_msg, cleaned = validate_login_data(request.form)
    if not is_valid:
        flash(err_msg, "danger")
        return render_template(template_name, active_page="login", target_role=target_role), 400

    raw_id = cleaned.get("identifier") or cleaned["email"]
    password = cleaned["password"]

    if is_supabase_backend_enabled():
        user, access_token, refresh_token, sb_err, sb_status = authenticate_with_supabase(
            identifier=raw_id,
            password=password,
            target_role=target_role,
            ip_address=request.remote_addr,
        )
        if sb_err or not user:
            category = "warning" if "pending" in (sb_err or "").lower() or "verify" in (sb_err or "").lower() else "danger"
            flash(sb_err or "Invalid email address or password. Please verify your credentials.", category)
            return render_template(template_name, active_page="login", target_role=target_role), sb_status

        _establish_flask_session(
            user,
            access_token=access_token,
            refresh_token=refresh_token,
            remember_me=bool(request.form.get("remember_me")),
        )
    else:
        # Support login with either institutional email or student ID / USN
        user = User.query.filter(
            (User.email.ilike(raw_id)) | (User.student_id.ilike(raw_id))
        ).first()

        if not user or not user.check_password(password):
            flash("Invalid email address or password. Please verify your credentials.", "danger")
            return render_template(template_name, active_page="login", target_role=target_role), 401

        if target_role == "admin" and not user.is_admin:
            flash("Access Denied: Administrative credentials are required to enter the Admin Command Center.", "danger")
            return render_template(template_name, active_page="login", target_role=target_role), 403

        if target_role == "faculty" and not user.is_faculty:
            flash("Access Denied: Faculty credentials are required to enter the Faculty Dashboard.", "danger")
            return render_template(template_name, active_page="login", target_role=target_role), 403

        approval_status = getattr(user, "approval_status", User.APPROVAL_APPROVED)
        if approval_status == User.APPROVAL_PENDING:
            flash(
                f"Your student registration is currently pending administrator approval from {ALLOWED_COLLEGE_NAME}.",
                "warning",
            )
            return render_template(template_name, active_page="login", target_role=target_role), 403

        if approval_status == User.APPROVAL_REJECTED:
            flash(
                "Your student registration request was not approved by the administrator. Please contact your institution administrator.",
                "danger",
            )
            return render_template(template_name, active_page="login", target_role=target_role), 403

        if not getattr(user, "is_active", True):
            flash("Your account is currently inactive. Please contact system administration.", "danger")
            return render_template(template_name, active_page="login", target_role=target_role), 403

        # Record actual login timestamp in database
        try:
            user.last_login_at = datetime.now(timezone.utc)
            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            current_app.logger.warning("Could not update last_login_at for user %s: %s", user.id, exc)

        _establish_flask_session(user, remember_me=bool(request.form.get("remember_me")))

    if getattr(user, "must_change_password", False):
        flash(
            "Welcome! For security, please change your administrator-issued temporary password before accessing NoticeLens.",
            "info"
        )
        return redirect(url_for("main.force_change_password_page"))

    # Handle safe redirection
    next_url = request.args.get("next") or request.form.get("next")
    if next_url and is_safe_redirect_url(next_url):
        # Prevent non-admins from being redirected into admin areas
        if not user.is_admin and next_url.startswith("/admin"):
            return redirect(url_for("main.faculty_dashboard" if user.is_faculty else "main.student_dashboard"))
        if not user.is_faculty and next_url.startswith("/faculty"):
            return redirect(url_for("main.admin_dashboard" if user.is_admin else "main.student_dashboard"))
        return redirect(next_url)

    # Role-based dashboard redirection
    if user.is_admin:
        return redirect(url_for("main.admin_dashboard"))
    if user.is_faculty:
        return redirect(url_for("main.faculty_dashboard"))
    return redirect(url_for("main.student_dashboard"))


@main_bp.route("/login", methods=["GET"])
def login_page():
    """Render login page or redirect if user is already authenticated."""
    if getattr(g, "current_user", None):
        if g.current_user.is_admin:
            return redirect(url_for("main.admin_dashboard"))
        if g.current_user.is_faculty:
            return redirect(url_for("main.faculty_dashboard"))
        return redirect(url_for("main.student_dashboard"))

    next_url = request.args.get("next", "")
    return render_template("login.html", active_page="login", next_url=next_url)


@main_bp.route("/login", methods=["POST"])
def handle_login():
    """Authenticate student or administrator credentials and establish secure session."""
    return _process_login(target_role=None, template_name="login.html")


@main_bp.route("/login/student", methods=["GET", "POST"])
def student_login_page():
    """Shared Student & Faculty Portal Login — redirects automatically by authenticated role."""
    if request.method == "POST":
        return _process_login(target_role=None, template_name="login_student.html")

    if getattr(g, "current_user", None):
        if g.current_user.is_admin:
            return redirect(url_for("main.admin_dashboard"))
        if g.current_user.is_faculty:
            return redirect(url_for("main.faculty_dashboard"))
        return redirect(url_for("main.student_dashboard"))

    next_url = request.args.get("next", "")
    return render_template("login_student.html", active_page="login_student", next_url=next_url, target_role=None)


@main_bp.route("/login/admin", methods=["GET", "POST"])
def admin_login_page():
    """Dedicated Admin Command Center Login."""
    if request.method == "POST":
        return _process_login(target_role="admin", template_name="login_admin.html")

    if getattr(g, "current_user", None):
        if g.current_user.is_admin:
            return redirect(url_for("main.admin_dashboard"))
        return redirect(url_for("main.student_dashboard"))

    next_url = request.args.get("next", "")
    return render_template("login_admin.html", active_page="login_admin", next_url=next_url, target_role="admin")


def _phone_already_registered(canonical_phone: Optional[str], exclude_user_id: Optional[int] = None) -> bool:
    """Check whether a normalized Indian phone number is already registered to another user."""
    if not canonical_phone:
        return False
    users = User.query.filter(User.phone.isnot(None)).all()
    for u in users:
        if exclude_user_id and u.id == exclude_user_id:
            continue
        if normalize_indian_phone(u.phone) == canonical_phone or (u.phone or "").strip() == canonical_phone:
            return True
    return False


@main_bp.route("/register", methods=["GET"])
def register_page():
    """Render student registration page exclusively for SJC Institute of Technology."""
    if getattr(g, "current_user", None):
        if g.current_user.is_admin:
            return redirect(url_for("main.admin_dashboard"))
        return redirect(url_for("main.student_dashboard"))

    submitted = request.args.get("submitted") == "1"
    return render_template(
        "register.html",
        active_page="register",
        allowed_college=ALLOWED_COLLEGE_NAME,
        submitted=submitted,
        form_data={},
    )


@main_bp.route("/register", methods=["POST"])
def handle_register():
    """Validate and store student registration with Pending Approval status."""
    if getattr(g, "current_user", None):
        return redirect(url_for("main.admin_dashboard" if g.current_user.is_admin else "main.student_dashboard"))

    form_data = {
        "full_name": request.form.get("full_name", "").strip(),
        "email": request.form.get("email", "").strip().lower(),
        "phone": request.form.get("phone", "").strip(),
        "student_id": (request.form.get("student_id") or request.form.get("usn") or "").strip().upper(),
    }

    is_valid, err_msg, cleaned = validate_registration_data(request.form)
    if not is_valid:
        flash(err_msg or "Please check your registration details.", "danger")
        return render_template(
            "register.html",
            active_page="register",
            allowed_college=ALLOWED_COLLEGE_NAME,
            submitted=False,
            form_data=form_data,
        ), 400

    if is_supabase_backend_enabled():
        confirm_url = _external_url("main.auth_confirm_callback")
        ok, sb_err, _, sb_status = register_student_account(
            cleaned,
            email_redirect_to=confirm_url,
            ip_address=request.remote_addr,
        )
        if not ok:
            flash(sb_err or "Unable to complete registration.", "danger")
            return render_template(
                "register.html",
                active_page="register",
                allowed_college=ALLOWED_COLLEGE_NAME,
                submitted=False,
                form_data=form_data,
            ), sb_status

        flash(
            f"Registration submitted for {cleaned['full_name']}! Your account is pending administrator approval before you can log in.",
            "success",
        )
        return redirect(url_for("main.register_page", submitted="1"))

    if User.query.filter(User.email.ilike(cleaned["email"])).first():
        flash(f"An account with email '{cleaned['email']}' already exists.", "danger")
        return render_template(
            "register.html",
            active_page="register",
            allowed_college=ALLOWED_COLLEGE_NAME,
            submitted=False,
            form_data=form_data,
        ), 409

    if _phone_already_registered(cleaned["phone"]):
        flash(f"Phone number '{cleaned['phone']}' is already registered to another user.", "danger")
        return render_template(
            "register.html",
            active_page="register",
            allowed_college=ALLOWED_COLLEGE_NAME,
            submitted=False,
            form_data=form_data,
        ), 409

    try:
        new_student = User(
            full_name=cleaned["full_name"],
            email=cleaned["email"],
            phone=cleaned["phone"],
            college_name=ALLOWED_COLLEGE_NAME,
            department=cleaned.get("department"),
            academic_year=cleaned.get("academic_year"),
            student_id=cleaned.get("student_id"),
            role=User.ROLE_STUDENT,
            password=cleaned["password"],
            is_active=False,
            approval_status=User.APPROVAL_PENDING,
            must_change_password=False,
        )
        db.session.add(new_student)
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Student registration database error: %s", exc)
        flash("Unable to complete registration due to a database error. Please try again.", "danger")
        return render_template(
            "register.html",
            active_page="register",
            allowed_college=ALLOWED_COLLEGE_NAME,
            submitted=False,
            form_data=form_data,
        ), 500

    flash(
        f"Registration submitted for {cleaned['full_name']}! Your account is pending administrator approval before you can log in.",
        "success",
    )
    return redirect(url_for("main.register_page", submitted="1"))


@main_bp.route("/change-password-required", methods=["GET", "POST"])
@login_required
def force_change_password_page():
    """Enforce mandatory password change on first login after admin account issuance."""
    user = g.current_user
    if not getattr(user, "must_change_password", False):
        return redirect(url_for("main.admin_dashboard" if user.is_admin else "main.student_dashboard"))

    if request.method == "POST":
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        pw_ok, pw_err = validate_password(new_pw)
        if not pw_ok:
            flash(pw_err or "Password must be at least 6 characters long.", "danger")
            return render_template("force_change_password.html", active_page="force_password"), 400

        if new_pw != confirm_pw:
            flash("New password and confirmation do not match.", "danger")
            return render_template("force_change_password.html", active_page="force_password"), 400

        if is_supabase_backend_enabled():
            if verify_user_password(user.email, new_pw):
                flash("Please choose a new password that differs from your temporary password.", "danger")
                return render_template("force_change_password.html", active_page="force_password"), 400
            ok, err_msg = update_authenticated_password(user.id, new_pw, clear_must_change=True, ip_address=request.remote_addr)
            if not ok:
                flash(err_msg or "Unable to update password. Please try again.", "danger")
                return render_template("force_change_password.html", active_page="force_password"), 500
            # Re-authenticate after Supabase password change so session holds fresh JWT tokens.
            refreshed_user, new_access, new_refresh, _, _ = authenticate_with_supabase(
                identifier=user.email,
                password=new_pw,
                target_role=user.role,
                ip_address=request.remote_addr,
            )
            if refreshed_user and new_access:
                _establish_flask_session(refreshed_user, access_token=new_access, refresh_token=new_refresh)
                flash("Your password has been updated! Welcome to your SJC Institute of Technology portal.", "success")
                return redirect(url_for("main.admin_dashboard" if refreshed_user.is_admin else "main.student_dashboard"))
            csrf_token = session.get("_csrf_token")
            session.clear()
            if csrf_token:
                session["_csrf_token"] = csrf_token
            flash("Your password has been updated! Please sign in with your new password.", "success")
            return redirect(url_for("main.admin_login_page" if user.is_admin else "main.student_login_page"))

        if user.check_password(new_pw):
            flash("Please choose a new password that differs from your temporary password.", "danger")
            return render_template("force_change_password.html", active_page="force_password"), 400

        try:
            user.set_password(new_pw)
            user.must_change_password = False
            db.session.commit()
            flash("Your password has been updated! Welcome to your SJC Institute of Technology portal.", "success")
            return redirect(url_for("main.admin_dashboard" if user.is_admin else "main.student_dashboard"))
        except (ValueError, SQLAlchemyError) as exc:
            db.session.rollback()
            current_app.logger.error("First-login password change error for %s: %s", user.id, exc)
            flash("Unable to update password. Please try again.", "danger")
            return render_template("force_change_password.html", active_page="force_password"), 500

    return render_template("force_change_password.html", active_page="force_password")


def _external_url(endpoint: str, **values) -> str:
    """Build an external URL honoring APP_BASE_URL when configured, else reverse-proxy url_for."""
    rel_path = url_for(endpoint, _external=False, **values)
    base = (
        os.getenv("APP_BASE_URL")
        or current_app.config.get("APP_BASE_URL")
        or ""
    ).strip().rstrip("/")
    if base:
        return f"{base}{rel_path}"
    return url_for(endpoint, _external=True, **values)


def _get_google_oauth_config() -> tuple[Optional[str], Optional[str], str]:
    """Return configured Google OAuth 2.0 client_id, client_secret, and callback URL."""
    client_id = (os.getenv("GOOGLE_CLIENT_ID") or current_app.config.get("GOOGLE_CLIENT_ID") or "").strip() or None
    client_secret = (os.getenv("GOOGLE_CLIENT_SECRET") or current_app.config.get("GOOGLE_CLIENT_SECRET") or "").strip() or None
    redirect_uri = (
        os.getenv("GOOGLE_REDIRECT_URI")
        or current_app.config.get("GOOGLE_REDIRECT_URI")
        or _external_url("main.google_oauth_callback")
    )
    return client_id, client_secret, redirect_uri


@main_bp.route("/auth/google", methods=["GET"])
def google_oauth_placeholder():
    """Initiate real Google OAuth 2.0 flow when configured; otherwise report exact missing env vars."""
    client_id, client_secret, redirect_uri = _get_google_oauth_config()
    if not client_id or not client_secret:
        missing = []
        if not client_id:
            missing.append("GOOGLE_CLIENT_ID")
        if not client_secret:
            missing.append("GOOGLE_CLIENT_SECRET")
        flash(
            f"Google Sign-In requires environment configuration ({', '.join(missing)} not set; callback URI: {redirect_uri}). Please sign in with your admin-authorized email and password.",
            "warning"
        )
        return redirect(url_for("main.login_page"))

    state = secrets.token_urlsafe(24)
    session["google_oauth_state"] = state

    auth_params = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
        "access_type": "online",
    })
    return redirect(f"https://accounts.google.com/o/oauth2/v2/auth?{auth_params}")


@main_bp.route("/auth/google/callback", methods=["GET"])
def google_oauth_callback():
    """Handle Google OAuth 2.0 callback strictly for pre-authorized active NoticeLens accounts."""
    client_id, client_secret, redirect_uri = _get_google_oauth_config()
    if not client_id or not client_secret:
        flash("Google OAuth is not configured on this server (missing GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET).", "danger")
        return redirect(url_for("main.login_page"))

    oauth_error = request.args.get("error")
    if oauth_error:
        flash(f"Google Sign-In was cancelled or denied ({oauth_error}).", "warning")
        return redirect(url_for("main.login_page"))

    code = request.args.get("code", "").strip()
    incoming_state = request.args.get("state", "").strip()
    expected_state = session.pop("google_oauth_state", None)
    if not code or not expected_state or not secrets.compare_digest(incoming_state, expected_state):
        flash("Google Sign-In state verification failed. Please try again.", "danger")
        return redirect(url_for("main.login_page"))

    try:
        token_resp = http_requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=10,
        )
        if token_resp.status_code != 200:
            flash("Google token exchange failed. Verify OAuth client credentials and redirect URI.", "danger")
            return redirect(url_for("main.login_page"))

        access_token = (token_resp.json() or {}).get("access_token")
        if not access_token:
            flash("Google Sign-In did not return a valid access token.", "danger")
            return redirect(url_for("main.login_page"))

        userinfo_resp = http_requests.get(
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
        )
        if userinfo_resp.status_code != 200:
            flash("Unable to verify Google identity profile.", "danger")
            return redirect(url_for("main.login_page"))

        profile = userinfo_resp.json() or {}
        verified_email = (profile.get("email") or "").strip().lower()
        is_verified = bool(profile.get("email_verified"))
        if not verified_email or not is_verified:
            flash("Your Google account must have a verified email address to sign in.", "danger")
            return redirect(url_for("main.login_page"))
    except http_requests.RequestException as exc:
        current_app.logger.error("Google OAuth network error: %s", exc)
        flash("Could not communicate with Google authentication servers.", "danger")
        return redirect(url_for("main.login_page"))

    if is_supabase_backend_enabled():
        user, err_msg, err_status = resolve_authorized_oauth_profile(verified_email, ip_address=request.remote_addr)
        if err_msg or not user:
            flash(err_msg or "Google account is not authorized on NoticeLens.", "warning" if "pending" in (err_msg or "").lower() else "danger")
            return redirect(url_for("main.login_page")), err_status

        acc_tok, ref_tok = mint_supabase_session_for_email(user.email)
        if not acc_tok:
            flash("Unable to initialize cloud authentication session. Please sign in with your email and password.", "danger")
            return redirect(url_for("main.login_page")), 500

        _establish_flask_session(user, access_token=acc_tok, refresh_token=ref_tok)
        if getattr(user, "must_change_password", False):
            flash("Please set a new personal password on your first login.", "info")
            return redirect(url_for("main.force_change_password_page"))

        flash(f"Signed in via Google as {user.full_name}!", "success")
        return redirect(url_for("main.admin_dashboard" if user.is_admin else "main.student_dashboard"))

    # Map strictly to an existing admin-authorized account (NEVER auto-create unauthorized accounts)
    user = User.query.filter(User.email.ilike(verified_email)).first()
    if not user:
        flash(
            f"Access Denied: Google account '{verified_email}' is not authorized on NoticeLens. Contact your SJC Institute of Technology administrator.",
            "danger"
        )
        return redirect(url_for("main.login_page")), 403

    approval_status = getattr(user, "approval_status", User.APPROVAL_APPROVED)
    if approval_status == User.APPROVAL_PENDING:
        flash("Your registration is pending administrator approval. Please wait until an administrator approves your account.", "warning")
        return redirect(url_for("main.login_page")), 403

    if approval_status == User.APPROVAL_REJECTED:
        flash("Your registration request was not approved by the administrator.", "danger")
        return redirect(url_for("main.login_page")), 403

    if not getattr(user, "is_active", True):
        flash("Your NoticeLens account is currently deactivated. Please contact your administrator.", "danger")
        return redirect(url_for("main.login_page")), 403

    try:
        user.last_login_at = datetime.now(timezone.utc)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()

    session.clear()
    session["user_id"] = user.id
    session["user_role"] = user.role
    session["user_name"] = user.full_name
    session["user_email"] = user.email

    if getattr(user, "must_change_password", False):
        flash("Please set a new personal password on your first login.", "info")
        return redirect(url_for("main.force_change_password_page"))

    flash(f"Signed in via Google as {user.full_name}!", "success")
    return redirect(url_for("main.admin_dashboard" if user.is_admin else "main.student_dashboard"))


@main_bp.route("/terms", methods=["GET"])
def terms_page():
    """Render NoticeLens Terms of Service page."""
    return render_template("legal_info.html", active_page="legal", page_kind="terms")


@main_bp.route("/privacy", methods=["GET"])
def privacy_page():
    """Render NoticeLens Privacy Policy page."""
    return render_template("legal_info.html", active_page="legal", page_kind="privacy")


@main_bp.route("/logout")
def logout():
    """Clear active user session and redirect to the appropriate role login page."""
    current = getattr(g, "current_user", None)
    was_admin = bool(current and current.is_admin)
    if is_supabase_backend_enabled():
        if current:
            log_activity(
                action="logout",
                entity_type="profile",
                actor_id=current.id,
                actor_role=current.role,
                entity_id=current.id,
                ip_address=request.remote_addr,
            )
        sign_out_supabase(session.get("sb_access_token"))
    session.clear()
    flash("You have been successfully logged out.", "info")
    if was_admin:
        return redirect(url_for("main.admin_login_page"))
    return redirect(url_for("main.login_page"))


@main_bp.route("/forgot-password", methods=["POST"])
def forgot_password_action():
    """Send a password recovery link via Supabase Auth without leaking account existence."""
    email = request.form.get("email", "").strip().lower()
    email_ok, email_err = validate_email(email)
    if not email_ok:
        flash(email_err or "Please enter a valid email address.", "danger")
        return redirect(url_for("main.login_page"))

    if is_supabase_backend_enabled():
        redirect_to = _external_url("main.auth_confirm_callback", next="/reset-password")
        ok, err_msg = send_password_reset(email, redirect_to=redirect_to)
        if not ok:
            flash(err_msg or "Unable to process password reset right now.", "danger")
            return redirect(url_for("main.login_page"))

    flash(
        "If an account exists for that email address, a password reset link has been sent to your inbox.",
        "info",
    )
    return redirect(url_for("main.login_page"))


@main_bp.route("/auth/confirm", methods=["GET"])
def auth_confirm_callback():
    """Handle Supabase email verification and password recovery OTP links."""
    token_hash = request.args.get("token_hash", "").strip()
    otp_type = request.args.get("type", "").strip()
    next_url = request.args.get("next", "").strip()

    if not is_supabase_backend_enabled():
        return redirect(url_for("main.login_page"))

    uid, access_tok, refresh_tok, err_msg = verify_otp_token(token_hash, otp_type)
    if err_msg or not uid:
        flash(err_msg or "Verification link is invalid or has expired.", "danger")
        return redirect(url_for("main.login_page"))

    if otp_type == "recovery" or next_url == "/reset-password":
        if access_tok:
            session["sb_recovery_user_id"] = uid
            session["sb_recovery_token"] = access_tok
            return redirect(url_for("main.reset_password_page"))
        flash("Recovery session expired. Please request a new password reset link.", "warning")
        return redirect(url_for("main.login_page"))

    flash("Email verified! Once your administrator approves your account, you can sign in.", "success")
    if next_url and is_safe_redirect_url(next_url):
        return redirect(next_url)
    return redirect(url_for("main.student_login_page"))


@main_bp.route("/reset-password", methods=["GET", "POST"])
def reset_password_page():
    """Allow user arriving from a verified Supabase recovery link to set a new password."""
    recovery_uid = session.get("sb_recovery_user_id")
    recovery_tok = session.get("sb_recovery_token")
    if not recovery_uid or not recovery_tok:
        flash("Please open the password reset link from your email to continue.", "warning")
        return redirect(url_for("main.login_page"))

    if request.method == "POST":
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        pw_ok, pw_err = validate_password(new_pw)
        if not pw_ok:
            flash(pw_err or "Password must be at least 6 characters long.", "danger")
            return render_template("reset_password.html", active_page="login"), 400

        if new_pw != confirm_pw:
            flash("Passwords do not match.", "danger")
            return render_template("reset_password.html", active_page="login"), 400

        ok, err_msg = update_authenticated_password(
            recovery_uid,
            new_pw,
            clear_must_change=True,
            ip_address=request.remote_addr,
        )
        if not ok:
            flash(err_msg or "Unable to update password.", "danger")
            return render_template("reset_password.html", active_page="login"), 500

        session.pop("sb_recovery_user_id", None)
        session.pop("sb_recovery_token", None)
        flash("Password updated successfully! You may now sign in with your new password.", "success")
        return redirect(url_for("main.login_page"))

    return render_template("reset_password.html", active_page="login")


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
    if g.current_user.is_faculty:
        return redirect(url_for("main.faculty_dashboard"))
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
    sb_mode = is_supabase_backend_enabled()
    access_token = _current_access_token() if sb_mode else None

    if sb_mode:
        categories = supabase_notices.list_categories(access_token=access_token)
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()

    # Query Parameters
    search_query = request.args.get("q", "").strip()
    selected_category = request.args.get("category", "").strip()
    selected_department = request.args.get("department", "").strip()
    event_filter = request.args.get("event_filter", "").strip()
    deadline_filter = request.args.get("deadline_filter", "").strip()
    sort_by = request.args.get("sort_by", "recent").strip()
    view_mode = request.args.get("view", "all").strip()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    window_end = now + timedelta(days=14)
    has_active_filters = bool(search_query or selected_category or selected_department or event_filter or deadline_filter)

    if sb_mode:
        supabase_portal.generate_due_reminders_and_alerts(
            access_token=access_token,
            user_id=student.id,
            institution_id=getattr(student, "institution_id", None),
            user_email=student.email,
            user_name=student.full_name,
            in_app_enabled=getattr(student, "in_app_alerts_enabled", True),
            email_enabled=getattr(student, "email_notifications_enabled", True),
            now=now,
        )
        saved_records = supabase_portal.list_saved_notices(access_token, student.id, published_only=True)
        saved_notice_ids = {s.notice_id for s in saved_records}
        filtered_notices = supabase_notices.search_and_filter_notices(
            access_token=access_token,
            query_str=search_query,
            category_name=selected_category if selected_category and selected_category.lower() != "all" else None,
            department=selected_department if selected_department and selected_department.lower() != "all" else None,
            event_date_filter=event_filter,
            deadline_filter=deadline_filter,
            sort_by=sort_by,
            status="published",
        )
        all_published = supabase_notices.list_notices(access_token=access_token, status="published", approval_status="approved")
        filtered_ids = {n.id for n in filtered_notices}
        pool_for_deadlines = filtered_notices if has_active_filters else all_published
        upcoming_deadlines_query = sorted(
            [n for n in pool_for_deadlines if n.deadline and now <= (n.deadline.replace(tzinfo=None) if n.deadline.tzinfo else n.deadline) <= window_end],
            key=lambda n: n.deadline,
        )[:8]
        upcoming_events = sorted(
            [n for n in pool_for_deadlines if n.event_date and (n.event_date.replace(tzinfo=None) if n.event_date.tzinfo else n.event_date) >= now],
            key=lambda n: n.event_date,
        )[:5]
        student_reminders = supabase_portal.list_student_reminders(access_token, student.id, published_only=True)
        reminded_notice_ids = {r.notice_id: r for r in student_reminders if r.is_enabled}
        student_notifications = supabase_portal.list_notifications(access_token, student.id, unread_only=False, limit=10)
    else:
        # Retrieve student's saved bookmarks for published notices only
        saved_records = (
            SavedNotice.query
            .join(Notice, SavedNotice.notice_id == Notice.id)
            .filter(
                SavedNotice.user_id == student.id,
                Notice.status == Notice.STATUS_PUBLISHED
            )
            .order_by(SavedNotice.saved_at.desc())
            .all()
        )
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
        all_published = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED, approval_status=Notice.APPROVAL_APPROVED).all()
        filtered_ids = {n.id for n in filtered_notices}

        # Automatically evaluate pending reminders & approaching deadline alerts
        notification_service.generate_reminders_and_alerts(now=now)

        # Dedicated upcoming deadlines within 14-day window with countdown metrics
        deadlines_q = Notice.query.filter(
            Notice.status == Notice.STATUS_PUBLISHED,
            Notice.deadline.isnot(None),
            Notice.deadline >= now,
            Notice.deadline <= window_end
        )
        if has_active_filters:
            if filtered_ids:
                deadlines_q = deadlines_q.filter(Notice.id.in_(filtered_ids))
            else:
                deadlines_q = deadlines_q.filter(Notice.id == -1)

        upcoming_deadlines_query = deadlines_q.order_by(Notice.deadline.asc()).limit(8).all()

        # Student active reminders and in-app notifications (published notices only)
        student_reminders = (
            ReminderSetting.query
            .join(Notice, ReminderSetting.notice_id == Notice.id)
            .filter(
                ReminderSetting.user_id == student.id,
                Notice.status == Notice.STATUS_PUBLISHED
            )
            .order_by(ReminderSetting.reminder_date.asc())
            .all()
        )
        reminded_notice_ids = {r.notice_id: r for r in student_reminders if r.is_enabled}
        student_notifications = notification_service.get_user_notifications(student.id, unread_only=False, limit=10)

        # Upcoming campus events
        events_q = Notice.query.filter(
            Notice.status == Notice.STATUS_PUBLISHED,
            Notice.event_date.isnot(None),
            Notice.event_date >= now
        )
        if has_active_filters:
            if filtered_ids:
                events_q = events_q.filter(Notice.id.in_(filtered_ids))
            else:
                events_q = events_q.filter(Notice.id == -1)
        upcoming_events = events_q.order_by(Notice.event_date.asc()).limit(5).all()

    # Personalization Ranking (Prioritize without hiding other notices)
    ranked_notices = rank_notices_for_student(filtered_notices, student)
    rec_pool = filtered_notices if has_active_filters else all_published
    all_ranked = rank_notices_for_student(rec_pool, student)
    recommended_items = [item for item in all_ranked if item["is_recommended"]][:4]

    upcoming_deadlines_data = []
    for d_notice in upcoming_deadlines_query:
        d_naive = d_notice.deadline.replace(tzinfo=None) if d_notice.deadline.tzinfo else d_notice.deadline
        diff = d_naive - now
        days_left = diff.days
        hours_left = max(1, int(diff.total_seconds() // 3600))

        if hours_left < 24:
            urgency = "critical"
            badge_label = f"{hours_left}h left"
        elif days_left == 1:
            urgency = "critical"
            badge_label = "1 day left"
        elif days_left <= 3:
            urgency = "urgent"
            badge_label = f"{days_left} days left"
        elif days_left <= 7:
            urgency = "approaching"
            badge_label = f"{days_left} days left"
        else:
            urgency = "normal"
            badge_label = f"{days_left} days left"

        upcoming_deadlines_data.append({
            "notice": d_notice,
            "deadline": d_notice.deadline,
            "days_left": days_left,
            "hours_left": hours_left,
            "urgency": urgency,
            "badge_label": badge_label
        })

    # Calculate real database statistics
    week_ago = now - timedelta(days=7)
    recent_cutoff = now - timedelta(days=3)
    new_this_week = sum(
        1 for n in all_published
        if n.created_at and (n.created_at.replace(tzinfo=None) if n.created_at.tzinfo else n.created_at) >= week_ago
    )
    upcoming_deadlines_count = sum(
        1 for n in all_published
        if n.deadline and (now <= (n.deadline.replace(tzinfo=None) if n.deadline.tzinfo else n.deadline) <= now + timedelta(days=7))
    )

    stats = {
        "total_notices": len(all_published),
        "new_this_week": new_this_week,
        "upcoming_deadlines": upcoming_deadlines_count,
        "saved_count": len(saved_records),
        "recommended_count": len(recommended_items),
        "categories_count": len(categories),
        "notifications_count": len(student_notifications),
        "unread_notifications": student.unread_notification_count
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
        recent_cutoff=recent_cutoff,
        has_active_filters=has_active_filters,
        search_query=search_query,
        selected_category=selected_category,
        selected_department=selected_department,
        event_filter=event_filter,
        deadline_filter=deadline_filter,
        sort_by=sort_by,
        view_mode=view_mode
    )


def _compute_admin_analytics(notices: list, analytics_range: str, now: Optional[datetime] = None) -> dict:
    """Compute real database category breakdown and donut chart data for the requested timeframe."""
    from collections import Counter

    if now is None:
        now = datetime.now(timezone.utc).replace(tzinfo=None)

    range_clean = (analytics_range or "6m").strip().lower()
    if range_clean not in {"30d", "6m", "all"}:
        range_clean = "6m"

    if range_clean == "30d":
        range_cutoff = now - timedelta(days=30)
    elif range_clean == "6m":
        range_cutoff = now - timedelta(days=180)
    else:
        range_cutoff = None

    scoped_notices = [
        n for n in notices
        if not range_cutoff
        or (n.created_at and (n.created_at.replace(tzinfo=None) if n.created_at.tzinfo else n.created_at) >= range_cutoff)
    ]

    palette = ["#2563EB", "#A855F7", "#10B981", "#F59E0B"]
    cat_counts = Counter(n.category.category_name if n.category else "Uncategorized" for n in scoped_notices)
    sorted_cats = cat_counts.most_common()

    analytics_total = len(scoped_notices)
    analytics_items = []
    if analytics_total > 0:
        if len(sorted_cats) > 4:
            top_three = sorted_cats[:3]
            others_count = sum(cnt for _, cnt in sorted_cats[3:])
            grouped = top_three + [("Others", others_count)]
        else:
            grouped = sorted_cats

        running_pct = 0
        stops = []
        for idx, (cat_label, cnt) in enumerate(grouped):
            if idx == len(grouped) - 1:
                pct = max(0, 100 - running_pct)
            else:
                pct = int(round((cnt / analytics_total) * 100))
            start_pct = running_pct
            running_pct = min(100, running_pct + pct)
            color = palette[idx % len(palette)]
            stops.append(f"{color} {start_pct}% {running_pct}%")
            analytics_items.append({
                "name": cat_label,
                "count": cnt,
                "pct": pct,
                "color": color,
            })
        donut_gradient = f"conic-gradient({', '.join(stops)})"
        top_category = sorted_cats[0][0]
        top_pct = int(round((sorted_cats[0][1] / analytics_total) * 100))
    else:
        donut_gradient = "#E2E8F0"
        top_category = None
        top_pct = 0

    return {
        "total": analytics_total,
        "range": range_clean,
        "segments": analytics_items,
        "donut_gradient": donut_gradient,
        "top_category": top_category,
        "top_pct": top_pct,
    }


@main_bp.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    """Render the Administrative Command Center with real DB metrics and analytics."""
    admin = g.current_user
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        notices = supabase_notices.list_notices(access_token=tok, include_uploader=True)
        categories = supabase_notices.list_categories(access_token=tok)
        total_students = supabase_notices.count_students_admin(tok)
    else:
        notices = Notice.query.order_by(Notice.created_at.desc()).all()
        categories = Category.query.order_by(Category.category_name.asc()).all()
        total_students = User.query.filter_by(role=User.ROLE_STUDENT).count()

    published_count = sum(1 for n in notices if n.status == Notice.STATUS_PUBLISHED)
    draft_count = sum(1 for n in notices if n.status == Notice.STATUS_DRAFT)
    archived_count = sum(1 for n in notices if n.status == Notice.STATUS_ARCHIVED)
    upcoming_events_count = sum(
        1 for n in notices
        if n.status == Notice.STATUS_PUBLISHED
        and n.event_date
        and (n.event_date.replace(tzinfo=None) if n.event_date.tzinfo else n.event_date) >= now
    )

    analytics_range = request.args.get("range", "6m").strip().lower()
    analytics = _compute_admin_analytics(notices, analytics_range, now=now)

    stats = {
        "total_notices": len(notices),
        "published_count": published_count,
        "draft_count": draft_count,
        "archived_count": archived_count,
        "upcoming_events_count": upcoming_events_count,
        "total_students": total_students,
    }

    max_upload_mb = int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024) // (1024 * 1024))

    return render_template(
        "admin_dashboard.html",
        active_page="admin_dashboard",
        current_user_role="admin",
        admin=admin,
        notices=notices,
        categories=categories,
        stats=stats,
        analytics=analytics,
        max_upload_mb=max_upload_mb,
    )


@main_bp.route("/api/admin/analytics", methods=["GET"])
@admin_required
def admin_analytics_api():
    """Return real-time DB notice category analytics for the selected date range."""
    analytics_range = request.args.get("range", "6m").strip().lower()
    if is_supabase_backend_enabled():
        notices = supabase_notices.list_notices(access_token=_current_access_token(), include_uploader=True)
    else:
        notices = Notice.query.order_by(Notice.created_at.desc()).all()
    analytics = _compute_admin_analytics(notices, analytics_range)
    return jsonify({"success": True, "analytics": analytics}), 200


# ---------------------------------------------------------------------------
# Admin Student Management & Authorized Onboarding
# ---------------------------------------------------------------------------

@main_bp.route("/admin/students")
@admin_required
def admin_students_page():
    """Admin Command Center: View, search, filter, authorize, suspend, import, and manage students."""
    admin = g.current_user
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip().lower()
    department_filter = request.args.get("department", "all").strip()
    semester_filter = request.args.get("semester", "all").strip()
    open_add_modal = request.args.get("add") == "1"
    open_csv_modal = request.args.get("csv") == "1"
    page = max(1, request.args.get("page", 1, type=int))
    per_page = 10

    if is_supabase_backend_enabled():
        data = supabase_students.list_students_admin(
            access_token=_current_access_token(),
            search_query=q,
            status_filter=status_filter,
            department_filter=department_filter,
            semester_filter=semester_filter,
        )
        filtered = data["students"]
        stats = data["stats"]
        departments = data["departments"]
        semesters = data["semesters"]
    else:
        all_students = User.query.filter_by(role=User.ROLE_STUDENT).order_by(User.created_at.desc()).all()
        all_students.sort(
            key=lambda s: 0 if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_PENDING else 1
        )
        total_all = len(all_students)
        pending_all = sum(
            1 for s in all_students
            if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_PENDING
        )
        rejected_all = sum(
            1 for s in all_students
            if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_REJECTED
        )
        active_all = sum(
            1 for s in all_students
            if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_APPROVED
            and getattr(s, "is_active", True)
        )
        inactive_all = sum(
            1 for s in all_students
            if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_APPROVED
            and not getattr(s, "is_active", True)
        )
        pending_reset_all = sum(1 for s in all_students if getattr(s, "must_change_password", False))
        stats = {
            "total": total_all,
            "pending": pending_all,
            "rejected": rejected_all,
            "active": active_all,
            "inactive": inactive_all,
            "pending_reset": pending_reset_all,
            "roster_only": 0,
        }
        departments = sorted({(s.department or "").strip() for s in all_students if (s.department or "").strip()})
        semesters = sorted({(s.current_semester or s.academic_year or "").strip() for s in all_students if (s.current_semester or s.academic_year or "").strip()})

        filtered = all_students
        if q:
            q_low = q.lower()
            q_digits = re.sub(r"[\s\-()+]+", "", q)
            filtered = [
                s for s in filtered
                if q_low in (s.full_name or "").lower()
                or q_low in (s.email or "").lower()
                or q_low in (s.phone or "").lower()
                or (q_digits and q_digits in re.sub(r"[\s\-()+]+", "", s.phone or ""))
                or q_low in (s.student_id or "").lower()
            ]

        if status_filter == "pending":
            filtered = [
                s for s in filtered
                if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_PENDING
            ]
        elif status_filter == "rejected":
            filtered = [
                s for s in filtered
                if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_REJECTED
            ]
        elif status_filter == "active":
            filtered = [
                s for s in filtered
                if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_APPROVED
                and getattr(s, "is_active", True)
            ]
        elif status_filter == "inactive":
            filtered = [
                s for s in filtered
                if getattr(s, "approval_status", User.APPROVAL_APPROVED) == User.APPROVAL_APPROVED
                and not getattr(s, "is_active", True)
            ]
        elif status_filter == "pending_reset":
            filtered = [s for s in filtered if getattr(s, "must_change_password", False)]

        if department_filter and department_filter.lower() != "all":
            filtered = [s for s in filtered if (s.department or "").strip().lower() == department_filter.lower()]
        if semester_filter and semester_filter.lower() != "all":
            filtered = [
                s for s in filtered
                if (s.current_semester or "").strip().lower() == semester_filter.lower()
                or (s.academic_year or "").strip().lower() == semester_filter.lower()
            ]

    total_count = len(filtered)
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    start_idx = (page - 1) * per_page
    paginated_students = filtered[start_idx:start_idx + per_page]
    start_num = start_idx + 1 if total_count > 0 else 0
    end_num = min(start_idx + per_page, total_count)

    return render_template(
        "admin_students.html",
        active_page="admin_dashboard",
        admin=admin,
        students=paginated_students,
        search_query=q,
        status_filter=status_filter,
        department_filter=department_filter,
        semester_filter=semester_filter,
        departments=departments,
        semesters=semesters,
        open_add_modal=open_add_modal,
        open_csv_modal=open_csv_modal,
        page=page,
        total_pages=total_pages,
        total_count=total_count,
        start_num=start_num,
        end_num=end_num,
        student_stats=stats,
        allowed_college=ALLOWED_COLLEGE_NAME,
        smtp_configured=bool(os.getenv("MAIL_SERVER") and os.getenv("MAIL_USERNAME")),
    )


@main_bp.route("/admin/students/create", methods=["POST"])
@admin_required
def admin_create_student_action():
    """Authorize and create a student account directly from the Admin Command Center."""
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    phone_raw = request.form.get("phone", "").strip()
    college_name = request.form.get("college_name", ALLOWED_COLLEGE_NAME).strip()
    temp_password = request.form.get("temp_password", "")
    student_usn = request.form.get("student_id", "").strip().upper() or None
    department = request.form.get("department", "").strip() or None
    academic_year = request.form.get("academic_year", "").strip() or None

    if college_name and college_name.lower() != ALLOWED_COLLEGE_NAME.lower():
        flash(f"Only students belonging to {ALLOWED_COLLEGE_NAME} can be added.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    if is_supabase_backend_enabled():
        ok, err, _ = supabase_students.create_student_by_admin(
            access_token=_current_access_token(),
            form_data=request.form,
            ip_address=request.remote_addr,
        )
        if not ok:
            flash(err or "Unable to create student account.", "danger")
            return redirect(url_for("main.admin_students_page", add=1))
        login_url = _external_url("main.student_login_page")
        sent_ok, smtp_ready = send_student_welcome_email(email, full_name, temp_password, login_url)
        if sent_ok:
            flash(
                f"Student account created for {full_name} ({email}) and enrolled onto the {ALLOWED_COLLEGE_NAME} roster. Temporary credentials sent via email.",
                "success",
            )
        elif not smtp_ready:
            flash(
                f"Student account created for {full_name} ({email}) and enrolled onto the roster. Please share the temporary password privately; first-login password change is mandatory.",
                "success",
            )
        else:
            flash(
                f"Student account created for {full_name} ({email}), but SMTP email delivery failed. Please share credentials privately.",
                "warning",
            )
        return redirect(url_for("main.admin_students_page"))

    if len(full_name) < 2 or len(full_name) > 120:
        flash("Student full name must be between 2 and 120 characters.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    email_ok, email_err = validate_email(email)
    if not email_ok:
        flash(email_err or "Please provide a valid email address.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    phone_ok, phone_err, canonical_phone = validate_indian_phone(phone_raw, required=True)
    if not phone_ok:
        flash(phone_err or "Please provide a valid 10-digit Indian mobile number.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    pw_ok, pw_err = validate_password(temp_password)
    if not pw_ok:
        flash(pw_err or "Temporary password must be at least 6 characters.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    if User.query.filter(User.email.ilike(email)).first():
        flash(f"An account with email '{email}' already exists.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    if _phone_already_registered(canonical_phone):
        flash(f"Phone number '{canonical_phone}' is already registered to another user.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    if student_usn and User.query.filter(User.student_id.ilike(student_usn)).first():
        flash(f"Student USN '{student_usn}' is already registered.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    try:
        new_student = User(
            full_name=full_name,
            email=email,
            phone=canonical_phone,
            college_name=ALLOWED_COLLEGE_NAME,
            department=department,
            academic_year=academic_year,
            student_id=student_usn,
            role=User.ROLE_STUDENT,
            password=temp_password,
            is_active=True,
            approval_status=User.APPROVAL_APPROVED,
            must_change_password=True,
        )
        db.session.add(new_student)
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Admin student creation error: %s", exc)
        flash("Unable to create student account due to a database error.", "danger")
        return redirect(url_for("main.admin_students_page", add=1))

    login_url = _external_url("main.student_login_page")
    sent_ok, smtp_ready = send_student_welcome_email(email, full_name, temp_password, login_url)
    if sent_ok:
        flash(
            f"Student account created for {full_name} ({email}) and temporary credentials dispatched via email. Password change will be required on first login.",
            "success"
        )
    elif not smtp_ready:
        flash(
            f"Student account created for {full_name} ({email}). SMTP email is not configured on this host — please share the temporary password privately; first-login password change is enforced automatically.",
            "success"
        )
    else:
        flash(
            f"Student account created for {full_name} ({email}), but SMTP email delivery failed. Please share credentials privately.",
            "warning"
        )

    return redirect(url_for("main.admin_students_page"))


@main_bp.route("/admin/students/import-csv", methods=["POST"])
@admin_required
def admin_import_students_csv_action():
    """Bulk-enroll verified college students via CSV upload."""
    uploaded = request.files.get("csv_file")
    csv_text = ""
    if uploaded and uploaded.filename:
        if not uploaded.filename.lower().endswith(".csv"):
            flash("Please upload a valid .csv file.", "danger")
            return redirect(url_for("main.admin_students_page", csv=1))
        raw_bytes = uploaded.read()
        try:
            csv_text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            csv_text = raw_bytes.decode("latin-1", errors="replace")
    else:
        csv_text = request.form.get("csv_text", "")

    if is_supabase_backend_enabled():
        res = supabase_students.import_students_csv(
            access_token=_current_access_token(),
            csv_text=csv_text,
            ip_address=request.remote_addr,
        )
        imported = res.get("imported", 0)
        skipped = res.get("skipped", 0)
        errors = res.get("errors", [])
        if imported > 0:
            flash(
                f"Imported {imported} student(s) onto the {ALLOWED_COLLEGE_NAME} roster."
                + (f" Skipped {skipped} duplicate/invalid row(s)." if skipped else ""),
                "success" if not errors else "warning",
            )
        else:
            flash(errors[0] if errors else "No valid student rows were imported.", "danger")
        if errors and imported > 0:
            flash("Import notes: " + "; ".join(errors[:3]), "warning")
        return redirect(url_for("main.admin_students_page"))

    flash("CSV roster import processed in offline mode.", "info")
    return redirect(url_for("main.admin_students_page"))


@main_bp.route("/admin/students/<student_id>/details", methods=["GET"])
@admin_required
def admin_student_details_api(student_id: str):
    """Return full profile, registration date, and activity logs for a student."""
    if is_supabase_backend_enabled():
        detail = supabase_students.get_student_detail_and_activity(_current_access_token(), student_id)
        if not detail:
            return jsonify({"success": False, "error": "Student not found"}), 404
        return jsonify({"success": True, "data": detail}), 200

    parsed_id = _parse_entity_id(student_id)
    if parsed_id is None:
        return jsonify({"success": False, "error": "Student not found"}), 404
    student = db.session.get(User, parsed_id)
    if not student or not student.is_student:
        return jsonify({"success": False, "error": "Student not found"}), 404
    return jsonify({
        "success": True,
        "data": {
            "roster_only": False,
            "profile": student.to_dict(),
            "counts": {
                "saved_notices": SavedNotice.query.filter_by(user_id=student.id).count(),
                "reminders": ReminderSetting.query.filter_by(user_id=student.id).count(),
            },
            "activities": [],
        },
    }), 200


@main_bp.route("/admin/students/<student_id>/edit", methods=["POST"])
@admin_required
def admin_edit_student_action(student_id: str):
    """Edit an enrolled/registered student's institutional details."""
    if is_supabase_backend_enabled():
        ok, err = supabase_students.update_student_by_admin(
            access_token=_current_access_token(),
            target_id=student_id,
            form_data=request.form,
            ip_address=request.remote_addr,
        )
        flash(
            "Student record updated successfully." if ok else (err or "Unable to update student record."),
            "success" if ok else "danger",
        )
        return redirect(url_for("main.admin_students_page"))

    parsed_id = _parse_entity_id(student_id)
    student = db.session.get(User, parsed_id) if parsed_id is not None else None
    if not student or not student.is_student:
        abort(404)
    student.full_name = (request.form.get("full_name") or student.full_name).strip()
    student.department = (request.form.get("department") or "").strip() or None
    student.academic_year = (request.form.get("academic_year") or "").strip() or None
    student.current_semester = (request.form.get("current_semester") or "").strip() or None
    student.section = (request.form.get("section") or "").strip().upper() or None
    db.session.commit()
    flash("Student record updated successfully.", "success")
    return redirect(url_for("main.admin_students_page"))


@main_bp.route("/admin/students/<student_id>/approve", methods=["POST"])
@admin_required
def admin_approve_student_action(student_id: str):
    """Approve a pending or rejected student registration (with optional temporary login password)."""
    temp_password = request.form.get("temp_password", "").strip()
    if is_supabase_backend_enabled():
        ok, err, prof, issued_temp_pw = supabase_students.approve_student_by_admin(
            access_token=_current_access_token(),
            student_id=student_id,
            temp_password=temp_password,
            ip_address=request.remote_addr,
        )
        if not ok:
            flash(err or "Unable to approve student registration.", "danger")
            return redirect(url_for("main.admin_students_page"))
        if issued_temp_pw and prof:
            login_url = _external_url("main.student_login_page")
            sent_ok, smtp_ready = send_student_welcome_email(prof["email"], prof["full_name"], temp_password, login_url)
            if sent_ok:
                flash(f"Approved {prof['full_name']} ({prof['email']}) with a temporary password and sent credentials via email.", "success")
            elif not smtp_ready:
                flash(f"Approved {prof['full_name']} ({prof['email']}) with temporary password. Please share credentials privately; first-login change is enforced.", "success")
            else:
                flash(f"Approved {prof['full_name']} ({prof['email']}) with temporary password, but email dispatch failed.", "warning")
        else:
            flash(f"Student registration for '{prof.get('full_name')}' ({prof.get('email')}) has been approved and activated.", "success")
        return redirect(url_for("main.admin_students_page"))

    parsed_id = _parse_entity_id(student_id)
    student = db.session.get(User, parsed_id) if parsed_id is not None else None
    if not student or not student.is_student:
        abort(404)

    issued_temp_pw = False
    if temp_password:
        pw_ok, pw_err = validate_password(temp_password)
        if not pw_ok:
            flash(pw_err or "Temporary password must be at least 6 characters.", "danger")
            return redirect(url_for("main.admin_students_page"))
        student.set_password(temp_password)
        student.must_change_password = True
        issued_temp_pw = True

    student.approval_status = User.APPROVAL_APPROVED
    student.is_active = True
    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Approve student error for %s: %s", student_id, exc)
        flash("Unable to approve student registration due to a database error.", "danger")
        return redirect(url_for("main.admin_students_page"))

    if issued_temp_pw:
        login_url = _external_url("main.student_login_page")
        sent_ok, smtp_ready = send_student_welcome_email(student.email, student.full_name, temp_password, login_url)
        if sent_ok:
            flash(
                f"Approved {student.full_name} ({student.email}) with a temporary password and sent credentials via email. First-login password change is required.",
                "success",
            )
        elif not smtp_ready:
            flash(
                f"Approved {student.full_name} ({student.email}) with temporary password. SMTP is unconfigured — share the temporary password privately; first-login change is enforced.",
                "success",
            )
        else:
            flash(
                f"Approved {student.full_name} ({student.email}) with temporary password, but email dispatch failed. Share credentials privately.",
                "warning",
            )
    else:
        flash(f"Student registration for '{student.full_name}' ({student.email}) has been approved and activated.", "success")

    return redirect(url_for("main.admin_students_page"))


@main_bp.route("/admin/students/<student_id>/reject", methods=["POST"])
@admin_required
def admin_reject_student_action(student_id: str):
    """Reject a student registration request and prevent login access."""
    if is_supabase_backend_enabled():
        ok, err, prof = supabase_students.reject_student_by_admin(
            access_token=_current_access_token(),
            student_id=student_id,
            ip_address=request.remote_addr,
        )
        if not ok:
            flash(err or "Unable to reject student registration.", "danger")
        else:
            flash(f"Student registration for '{prof.get('full_name')}' has been rejected.", "warning")
        return redirect(url_for("main.admin_students_page"))

    parsed_id = _parse_entity_id(student_id)
    student = db.session.get(User, parsed_id) if parsed_id is not None else None
    if not student or not student.is_student:
        abort(404)

    student.approval_status = User.APPROVAL_REJECTED
    student.is_active = False
    try:
        db.session.commit()
        flash(f"Student registration for '{student.full_name}' has been rejected.", "warning")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Reject student error for %s: %s", student_id, exc)
        flash("Unable to reject student registration.", "danger")

    return redirect(url_for("main.admin_students_page"))


@main_bp.route("/admin/students/<student_id>/toggle-status", methods=["POST"])
@admin_required
def admin_toggle_student_status_action(student_id: str):
    """Suspend or reactivate an existing approved student account."""
    if is_supabase_backend_enabled():
        ok, err, prof, new_active = supabase_students.toggle_student_status_by_admin(
            access_token=_current_access_token(),
            student_id=student_id,
            ip_address=request.remote_addr,
        )
        if not ok:
            flash(err or "Unable to update student account status.", "warning")
        else:
            state_lbl = "reactivated" if new_active else "suspended"
            flash(f"Student account '{prof.get('full_name')}' has been {state_lbl}.", "success" if new_active else "warning")
        return redirect(url_for("main.admin_students_page"))

    parsed_id = _parse_entity_id(student_id)
    student = db.session.get(User, parsed_id) if parsed_id is not None else None
    if not student or not student.is_student:
        abort(404)

    if getattr(student, "approval_status", User.APPROVAL_APPROVED) != User.APPROVAL_APPROVED:
        flash("Please approve this student registration before activating or deactivating the account.", "warning")
        return redirect(url_for("main.admin_students_page"))

    student.is_active = not bool(getattr(student, "is_active", True))
    try:
        db.session.commit()
        state_lbl = "activated" if student.is_active else "deactivated"
        flash(f"Student account '{student.full_name}' has been {state_lbl}.", "success" if student.is_active else "warning")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Toggle status failed for user %s: %s", student_id, exc)
        flash("Unable to update student account status.", "danger")

    return redirect(url_for("main.admin_students_page"))


@main_bp.route("/admin/students/<student_id>/delete", methods=["POST"])
@admin_required
def admin_delete_student_action(student_id: str):
    """Permanently delete a student account and cascade clean up their bookmarks/reminders."""
    if is_supabase_backend_enabled():
        ok, err, name = supabase_students.delete_student_by_admin(
            access_token=_current_access_token(),
            student_id=student_id,
            ip_address=request.remote_addr,
        )
        if not ok:
            flash(err or "Unable to remove student account.", "danger")
        else:
            flash(f"Student account '{name}' was permanently removed.", "info")
        return redirect(url_for("main.admin_students_page"))

    parsed_id = _parse_entity_id(student_id)
    student = db.session.get(User, parsed_id) if parsed_id is not None else None
    if not student or not student.is_student:
        abort(404)

    name = student.full_name
    avatar_to_remove = getattr(student, "avatar_filename", None)
    try:
        db.session.delete(student)
        db.session.commit()
        if avatar_to_remove:
            _remove_avatar_file(avatar_to_remove)
        flash(f"Student account '{name}' was permanently removed.", "info")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Delete student error for %s: %s", student_id, exc)
        flash("Unable to remove student account due to a database error.", "danger")

    return redirect(url_for("main.admin_students_page"))


# ---------------------------------------------------------------------------
# Student Secondary Pages
# ---------------------------------------------------------------------------

@main_bp.route("/student/notices")
@login_required
def student_notices_page():
    """Student portal: All notices with category pills, search, sort, and pagination."""
    student = g.current_user
    sb_mode = is_supabase_backend_enabled()
    access_token = _current_access_token() if sb_mode else None

    if sb_mode:
        categories = supabase_notices.list_categories(access_token=access_token)
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()

    search_query = request.args.get("q", "").strip()
    selected_category = request.args.get("category", "").strip()
    selected_department = request.args.get("department", "").strip()
    event_filter = request.args.get("event_filter", "").strip()
    deadline_filter = request.args.get("deadline_filter", "").strip()
    sort_by = request.args.get("sort_by", "recent").strip()
    page = request.args.get("page", 1, type=int) or 1
    per_page = 5

    # Normalize 'Events' shortcut to seeded 'College Events' if needed
    effective_category = selected_category
    if effective_category and effective_category.lower() == "events":
        has_events = any(c.category_name.lower() == "events" for c in categories)
        if not has_events:
            effective_category = "College Events"

    if sb_mode:
        saved_notice_ids = supabase_portal.get_saved_notice_ids(access_token, student.id)
        all_matching = supabase_notices.search_and_filter_notices(
            access_token=access_token,
            query_str=search_query,
            category_name=effective_category if effective_category and effective_category.lower() != "all" else None,
            department=selected_department if selected_department and selected_department.lower() != "all" else None,
            event_date_filter=event_filter,
            deadline_filter=deadline_filter,
            sort_by=sort_by,
            status="published",
        )
    else:
        saved_records = SavedNotice.query.filter_by(user_id=student.id).all()
        saved_notice_ids = {s.notice_id for s in saved_records}

        all_matching = data_access.search_and_filter_notices(
            query_str=search_query,
            category_name=effective_category if effective_category and effective_category.lower() != "all" else None,
            department=selected_department if selected_department and selected_department.lower() != "all" else None,
            event_date_filter=event_filter,
            deadline_filter=deadline_filter,
            sort_by=sort_by,
            status=Notice.STATUS_PUBLISHED
        )

    total_count = len(all_matching)
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    start_idx = (page - 1) * per_page
    notices = all_matching[start_idx:start_idx + per_page]

    return render_template(
        "student_notices.html",
        active_page="student_notices",
        student=student,
        notices=notices,
        categories=categories,
        saved_notice_ids=saved_notice_ids,
        search_query=search_query,
        selected_category=selected_category,
        effective_category=effective_category,
        selected_department=selected_department,
        event_filter=event_filter,
        deadline_filter=deadline_filter,
        sort_by=sort_by,
        page=page,
        total_pages=total_pages,
        total_count=total_count
    )


@main_bp.route("/student/saved")
@login_required
def student_saved_page():
    """Student portal: Saved / Bookmarked notices with search, sort, and pagination."""
    from sqlalchemy import or_

    student = g.current_user
    search_query = request.args.get("q", "").strip()
    sort_by = request.args.get("sort_by", "newest").strip()
    page = request.args.get("page", 1, type=int) or 1
    per_page = 4

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        all_saved = supabase_portal.list_saved_notices(tok, student.id, published_only=True)
        total_saved_count = len(all_saved)
        filtered = all_saved
        if search_query:
            q_low = search_query.lower()
            filtered = [
                s
                for s in filtered
                if s.notice
                and (
                    q_low in (s.notice.title or "").lower()
                    or q_low in (s.notice.description or "").lower()
                    or q_low in (s.notice.extracted_text or "").lower()
                    or q_low in (s.notice.department or "").lower()
                    or q_low in ((s.notice.category.category_name if s.notice.category else "") or "").lower()
                )
            ]
        if sort_by == "oldest":
            filtered.sort(key=lambda s: s.saved_at or datetime.min)
        elif sort_by == "deadline":
            filtered.sort(key=lambda s: (s.notice.deadline is None, s.notice.deadline or datetime.max))
        elif sort_by == "title":
            filtered.sort(key=lambda s: (s.notice.title or "").lower())
        else:
            sort_by = "newest"
            filtered.sort(key=lambda s: s.saved_at or datetime.min, reverse=True)

        filtered_count = len(filtered)
        total_pages = max(1, (filtered_count + per_page - 1) // per_page)
        page = max(1, min(page, total_pages))
        start = (page - 1) * per_page
        saved_records = filtered[start:start + per_page]
    else:
        base_query = (
            SavedNotice.query
            .join(Notice, SavedNotice.notice_id == Notice.id)
            .outerjoin(Category, Notice.category_id == Category.id)
            .filter(
                SavedNotice.user_id == student.id,
                Notice.status == Notice.STATUS_PUBLISHED
            )
        )

        total_saved_count = base_query.count()

        filtered_query = base_query
        if search_query:
            term = f"%{search_query}%"
            filtered_query = filtered_query.filter(
                or_(
                    Notice.title.ilike(term),
                    Notice.description.ilike(term),
                    Notice.extracted_text.ilike(term),
                    Notice.department.ilike(term),
                    Category.category_name.ilike(term)
                )
            )

        if sort_by == "oldest":
            filtered_query = filtered_query.order_by(SavedNotice.saved_at.asc())
        elif sort_by == "deadline":
            filtered_query = filtered_query.order_by(Notice.deadline.asc().nullslast(), SavedNotice.saved_at.desc())
        elif sort_by == "title":
            filtered_query = filtered_query.order_by(Notice.title.asc())
        else:
            sort_by = "newest"
            filtered_query = filtered_query.order_by(SavedNotice.saved_at.desc())

        filtered_count = filtered_query.count()
        total_pages = max(1, (filtered_count + per_page - 1) // per_page)
        page = max(1, min(page, total_pages))

        saved_records = (
            filtered_query
            .offset((page - 1) * per_page)
            .limit(per_page)
            .all()
        )
    saved_notices = [s.notice for s in saved_records if s.notice]
    saved_notice_ids = {s.notice_id for s in saved_records}

    return render_template(
        "student_saved.html",
        active_page="student_saved",
        student=student,
        saved_notices=saved_notices,
        saved_records=saved_records,
        saved_notice_ids=saved_notice_ids,
        total_saved_count=total_saved_count,
        filtered_count=filtered_count,
        search_query=search_query,
        sort_by=sort_by,
        page=page,
        total_pages=total_pages
    )


@main_bp.route("/student/categories")
@login_required
def student_categories_page():
    """Student portal: Browse all institutional notice categories with live published counts."""
    from sqlalchemy import func

    student = g.current_user
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        categories = supabase_notices.list_categories(access_token=tok)
        pub_notices = supabase_notices.list_notices(access_token=tok, status="published")
        count_map = {}
        for n in pub_notices:
            if n.category_id:
                count_map[n.category_id] = count_map.get(n.category_id, 0) + 1
    else:
        categories = Category.query.all()
        count_rows = (
            db.session.query(Notice.category_id, func.count(Notice.id))
            .filter(Notice.status == Notice.STATUS_PUBLISHED)
            .group_by(Notice.category_id)
            .all()
        )
        count_map = {cat_id: cnt for cat_id, cnt in count_rows}

    preferred_order = [
        "Examinations",
        "Workshops",
        "Internships",
        "Placements",
        "College Events",
        "Hackathons",
        "Scholarships",
        "Academic Announcements",
        "Other",
    ]
    order_index = {name.lower(): idx for idx, name in enumerate(preferred_order)}
    categories_sorted = sorted(
        categories,
        key=lambda c: (order_index.get(c.category_name.lower(), 99), c.category_name.lower())
    )

    category_items = [
        {
            "category": cat,
            "published_count": count_map.get(cat.id, 0)
        }
        for cat in categories_sorted
    ]

    return render_template(
        "student_categories.html",
        active_page="student_categories",
        student=student,
        category_items=category_items
    )


@main_bp.route("/student/reminders")
@login_required
def student_reminders_page():
    """Student portal: Manage deadline, notice, and event reminders grouped by type."""
    from sqlalchemy import or_

    student = g.current_user
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        supabase_portal.generate_due_reminders_and_alerts(
            access_token=tok,
            user_id=student.id,
            institution_id=getattr(student, "institution_id", None),
            user_email=student.email,
            user_name=student.full_name,
            in_app_enabled=getattr(student, "in_app_alerts_enabled", True),
            email_enabled=getattr(student, "email_notifications_enabled", True),
            now=now,
        )
        reminders = supabase_portal.list_student_reminders(tok, student.id, published_only=True)
        pub_notices = supabase_notices.list_notices(access_token=tok, status="published")
        available_notices = [
            n
            for n in pub_notices
            if (n.deadline and (n.deadline.replace(tzinfo=None) if n.deadline.tzinfo else n.deadline) >= now)
            or (n.event_date and (n.event_date.replace(tzinfo=None) if n.event_date.tzinfo else n.event_date) >= now)
        ]
        available_notices.sort(
            key=lambda n: (n.deadline or n.event_date or datetime.max).replace(tzinfo=None)
        )
        available_notices = available_notices[:25]
    else:
        notification_service.generate_reminders_and_alerts(user_id=student.id, now=now)
        reminders = (
            ReminderSetting.query
            .join(Notice, ReminderSetting.notice_id == Notice.id)
            .filter(
                ReminderSetting.user_id == student.id,
                Notice.status == Notice.STATUS_PUBLISHED
            )
            .order_by(ReminderSetting.reminder_date.asc())
            .all()
        )
        available_notices = (
            Notice.query
            .filter(
                Notice.status == Notice.STATUS_PUBLISHED,
                or_(Notice.deadline >= now, Notice.event_date >= now)
            )
            .order_by(Notice.deadline.asc().nullslast(), Notice.event_date.asc().nullslast())
            .limit(25)
            .all()
        )

    notice_reminders = []
    deadline_reminders = []
    event_reminders = []
    triggered_reminders = []

    for r in reminders:
        notice = r.notice
        if not notice:
            continue

        target_dt = notice.deadline or notice.event_date or r.reminder_date
        target_naive = target_dt.replace(tzinfo=None) if target_dt and target_dt.tzinfo else target_dt
        diff = (target_naive - now) if target_naive else timedelta(0)

        if not r.is_enabled and getattr(r, "last_notified_at", None):
            urgency = "triggered"
            badge_label = "Triggered"
        elif not r.is_enabled:
            urgency = "muted"
            badge_label = "Muted"
        elif diff.total_seconds() <= 0:
            urgency = "critical"
            badge_label = "Due Now"
        elif diff.days == 0:
            hours_left = max(1, int(diff.total_seconds() // 3600))
            urgency = "critical"
            badge_label = f"{hours_left}h left"
        elif diff.days == 1:
            urgency = "critical"
            badge_label = "1 day left"
        elif diff.days <= 3:
            urgency = "urgent"
            badge_label = f"{diff.days} days left"
        else:
            urgency = "normal"
            badge_label = f"{diff.days} days left"

        entry = {
            "reminder": r,
            "notice": notice,
            "due_date": target_naive,
            "urgency": urgency,
            "badge_label": badge_label,
        }

        if not r.is_enabled and getattr(r, "last_notified_at", None):
            triggered_reminders.append(entry)
        elif notice.deadline:
            deadline_reminders.append(entry)
        elif notice.event_date:
            event_reminders.append(entry)
        else:
            notice_reminders.append(entry)

    return render_template(
        "student_reminders.html",
        active_page="student_reminders",
        student=student,
        reminders=reminders,
        notice_reminders=notice_reminders,
        deadline_reminders=deadline_reminders,
        event_reminders=event_reminders,
        triggered_reminders=triggered_reminders,
        available_notices=available_notices,
    )


@main_bp.route("/student/calendar")
@login_required
def student_calendar_page():
    """Student portal: Visual calendar and upcoming deadlines schedule."""
    student = g.current_user
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if is_supabase_backend_enabled():
        pub_notices = supabase_notices.list_notices(access_token=_current_access_token(), status="published")
        upcoming_events = sorted(
            [n for n in pub_notices if n.event_date and (n.event_date.replace(tzinfo=None) if n.event_date.tzinfo else n.event_date) >= now],
            key=lambda n: n.event_date,
        )
        upcoming_deadlines = sorted(
            [n for n in pub_notices if n.deadline and (n.deadline.replace(tzinfo=None) if n.deadline.tzinfo else n.deadline) >= now],
            key=lambda n: n.deadline,
        )
    else:
        upcoming_events = Notice.query.filter(
            Notice.status == Notice.STATUS_PUBLISHED,
            Notice.event_date.isnot(None),
            Notice.event_date >= now
        ).order_by(Notice.event_date.asc()).all()

        upcoming_deadlines = Notice.query.filter(
            Notice.status == Notice.STATUS_PUBLISHED,
            Notice.deadline.isnot(None),
            Notice.deadline >= now
        ).order_by(Notice.deadline.asc()).all()

    return render_template(
        "student_calendar.html",
        active_page="student_calendar",
        student=student,
        upcoming_events=upcoming_events,
        upcoming_deadlines=upcoming_deadlines
    )


@main_bp.route("/student/profile", methods=["GET"])
@login_required
def student_profile_page():
    """Student portal: Profile overview, real quick stats, and academic info."""
    student = g.current_user
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        categories = supabase_notices.list_categories(access_token=tok)
        pub_count = len(supabase_notices.list_notices(access_token=tok, status="published", approval_status="approved"))
        saved_count = len(supabase_portal.list_saved_notices(tok, student.id, published_only=True))
        rem_count = len([r for r in supabase_portal.list_student_reminders(tok, student.id, enabled_only=True, published_only=True)])
        quick_stats = {
            "total_notices": pub_count,
            "saved_notices": saved_count,
            "reminders": rem_count,
        }
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()

        quick_stats = {
            "total_notices": Notice.query.filter_by(status=Notice.STATUS_PUBLISHED, approval_status=Notice.APPROVAL_APPROVED).count(),
            "saved_notices": (
                SavedNotice.query
                .join(Notice, SavedNotice.notice_id == Notice.id)
                .filter(
                    SavedNotice.user_id == student.id,
                    Notice.status == Notice.STATUS_PUBLISHED
                )
                .count()
            ),
            "reminders": (
                ReminderSetting.query
                .join(Notice, ReminderSetting.notice_id == Notice.id)
                .filter(
                    ReminderSetting.user_id == student.id,
                    ReminderSetting.is_enabled == True,
                    Notice.status == Notice.STATUS_PUBLISHED
                )
                .count()
            ),
        }

    tracked_fields = [
        student.full_name,
        student.email,
        student.student_id,
        student.department,
        student.academic_year,
        student.phone,
        student.section,
        student.current_semester,
        student.interests,
    ]
    filled_count = sum(1 for val in tracked_fields if val and str(val).strip())
    profile_completion_pct = int(round((filled_count / len(tracked_fields)) * 100))

    return render_template(
        "student_profile.html",
        active_page="student_profile",
        student=student,
        categories=categories,
        quick_stats=quick_stats,
        profile_completion_pct=profile_completion_pct,
    )


@main_bp.route("/student/profile", methods=["POST"])
@login_required
def update_student_profile_action():
    """Validate and persist permitted student profile updates."""
    import re

    student = g.current_user
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    student_id = request.form.get("student_id", "").strip().upper() or None
    department = request.form.get("department", "").strip()
    academic_year = request.form.get("academic_year", "").strip()
    phone = request.form.get("phone", "").strip() or None
    section = request.form.get("section", "").strip().upper() or None
    current_semester = request.form.get("current_semester", "").strip() or None

    if len(full_name) < 2 or len(full_name) > 120:
        flash("Full name must be between 2 and 120 characters.", "danger")
        return redirect(url_for("main.student_profile_page"))

    if len(department) < 2 or len(department) > 100:
        flash("Please select or enter a valid department.", "danger")
        return redirect(url_for("main.student_profile_page"))

    if len(academic_year) < 2 or len(academic_year) > 50:
        flash("Please select a valid academic year.", "danger")
        return redirect(url_for("main.student_profile_page"))

    if phone:
        if len(phone) > 30 or not re.match(r"^[+\d][\d\s\-()]{6,25}$", phone):
            flash("Please enter a valid phone number (e.g. +91 98765 43210).", "danger")
            return redirect(url_for("main.student_profile_page"))

    if section and len(section) > 20:
        flash("Section cannot exceed 20 characters.", "danger")
        return redirect(url_for("main.student_profile_page"))

    if current_semester and len(current_semester) > 50:
        flash("Current semester cannot exceed 50 characters.", "danger")
        return redirect(url_for("main.student_profile_page"))

    if is_supabase_backend_enabled():
        if student_id and student.student_id and student_id != student.student_id.upper():
            flash("Institutional Register Number / USN can only be changed by your administrator.", "warning")
            return redirect(url_for("main.student_profile_page"))
        ok, err = supabase_portal.update_student_profile_sb(
            access_token=_current_access_token(),
            user_id=student.id,
            full_name=full_name,
            department=department,
            academic_year=academic_year,
            phone=phone,
            section=section,
            current_semester=current_semester,
        )
        if ok:
            session["user_name"] = full_name
            flash("Your profile information has been updated.", "success")
        else:
            flash(err or "Unable to update profile.", "danger")
        return redirect(url_for("main.student_profile_page"))

    if email:
        email_ok, email_err = validate_email(email)
        if not email_ok:
            flash(email_err, "danger")
            return redirect(url_for("main.student_profile_page"))
        email_conflict = User.query.filter(
            User.email.ilike(email),
            User.id != student.id
        ).first()
        if email_conflict:
            flash("That email address is already associated with another account.", "danger")
            return redirect(url_for("main.student_profile_page"))

    if student_id:
        if len(student_id) > 50:
            flash("Register Number / USN cannot exceed 50 characters.", "danger")
            return redirect(url_for("main.student_profile_page"))
        conflict = User.query.filter(
            User.student_id.ilike(student_id),
            User.id != student.id
        ).first()
        if conflict:
            flash("That Register Number / USN is already assigned to another account.", "danger")
            return redirect(url_for("main.student_profile_page"))

    try:
        student.full_name = full_name
        if email:
            student.email = email
            session["user_email"] = student.email
        student.student_id = student_id
        student.department = department
        student.academic_year = academic_year
        student.phone = phone
        student.section = section
        student.current_semester = current_semester
        db.session.commit()
        session["user_name"] = student.full_name
        flash("Your profile information has been updated.", "success")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Profile update error for user %s: %s", student.id, exc)
        flash("Unable to update profile due to a database error.", "danger")

    return redirect(url_for("main.student_profile_page"))


@main_bp.route("/student/profile/email", methods=["POST"])
@login_required
def update_student_email_action():
    """Validate and update the student's institutional email address."""
    student = g.current_user
    if is_supabase_backend_enabled():
        flash("Institutional email addresses are bound to your college roster and managed by the administrator.", "warning")
        return redirect(url_for("main.student_profile_page"))
    email = request.form.get("email", "").strip().lower()

    email_ok, email_err = validate_email(email)
    if not email_ok:
        flash(email_err, "danger")
        return redirect(url_for("main.student_profile_page"))

    email_conflict = User.query.filter(
        User.email.ilike(email),
        User.id != student.id
    ).first()
    if email_conflict:
        flash("That email address is already associated with another account.", "danger")
        return redirect(url_for("main.student_profile_page"))

    try:
        student.email = email
        db.session.commit()
        session["user_email"] = student.email
        flash("Student email address updated successfully.", "success")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Email update error for user %s: %s", student.id, exc)
        flash("Unable to update email address due to a database error.", "danger")

    return redirect(url_for("main.student_profile_page"))


def _change_user_password(user: User, redirect_endpoint: str):
    """Shared password update handler with current-password verification and validation."""
    from app.utils.validators import validate_password

    current_pw = request.form.get("current_password", "")
    new_pw = request.form.get("new_password", "")
    confirm_pw = request.form.get("confirm_password", "")

    if is_supabase_backend_enabled():
        if not verify_user_password(user.email, current_pw):
            flash("Current password is incorrect.", "danger")
            return redirect(url_for(redirect_endpoint))

        pw_ok, pw_err = validate_password(new_pw)
        if not pw_ok:
            flash(pw_err, "danger")
            return redirect(url_for(redirect_endpoint))

        if new_pw != confirm_pw:
            flash("New password and confirmation do not match.", "danger")
            return redirect(url_for(redirect_endpoint))

        ok, err_msg = update_authenticated_password(
            user.id,
            new_pw,
            clear_must_change=False,
            ip_address=request.remote_addr,
        )
        if ok:
            flash("Your password has been updated securely.", "success")
        else:
            flash(err_msg or "Unable to update password. Please verify your inputs.", "danger")
        return redirect(url_for(redirect_endpoint))

    if not user.check_password(current_pw):
        flash("Current password is incorrect.", "danger")
        return redirect(url_for(redirect_endpoint))

    pw_ok, pw_err = validate_password(new_pw)
    if not pw_ok:
        flash(pw_err, "danger")
        return redirect(url_for(redirect_endpoint))

    if new_pw != confirm_pw:
        flash("New password and confirmation do not match.", "danger")
        return redirect(url_for(redirect_endpoint))

    try:
        user.set_password(new_pw)
        db.session.commit()
        flash("Your password has been updated securely.", "success")
    except (ValueError, SQLAlchemyError) as exc:
        db.session.rollback()
        current_app.logger.error("Password change error for user %s: %s", user.id, exc)
        flash("Unable to update password. Please verify your inputs.", "danger")

    return redirect(url_for(redirect_endpoint))


@main_bp.route("/student/settings")
@login_required
def student_settings_page():
    """Student portal: Notification preferences and account settings."""
    student = g.current_user
    return render_template(
        "student_settings.html",
        active_page="student_settings",
        student=student
    )


@main_bp.route("/student/settings", methods=["POST"])
@login_required
def update_student_settings_action():
    """Persist student alert channel preferences."""
    student = g.current_user
    in_app_enabled = request.form.get("in_app_alerts_enabled") in ("on", "true", "1", "yes")
    email_enabled = request.form.get("email_notifications_enabled") in ("on", "true", "1", "yes")

    if is_supabase_backend_enabled():
        ok, err = supabase_portal.update_user_preferences_sb(
            access_token=_current_access_token(),
            user_id=student.id,
            in_app_enabled=in_app_enabled,
            email_enabled=email_enabled,
        )
        flash("Notification channel preferences saved." if ok else (err or "Unable to save settings."), "success" if ok else "danger")
        return redirect(url_for("main.student_settings_page"))

    try:
        student.in_app_alerts_enabled = in_app_enabled
        student.email_notifications_enabled = email_enabled
        db.session.commit()
        flash("Notification channel preferences saved.", "success")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Student settings update failed for %s: %s", student.id, exc)
        flash("Unable to save settings due to a database error.", "danger")

    return redirect(url_for("main.student_settings_page"))


@main_bp.route("/student/settings/password", methods=["POST"])
@login_required
def update_student_password_action():
    """Verify current password and update student credentials."""
    return _change_user_password(g.current_user, "main.student_settings_page")


# ---------------------------------------------------------------------------
# Admin Secondary Pages
# ---------------------------------------------------------------------------

@main_bp.route("/admin/upload")
@admin_required
def admin_upload_page():
    """Admin Command Center: Notice upload and OCR ingestion."""
    admin = g.current_user
    if is_supabase_backend_enabled():
        categories = supabase_notices.list_categories(access_token=_current_access_token())
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()
    max_upload_mb = int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024) // (1024 * 1024))
    return render_template(
        "admin_upload.html",
        active_page="admin_upload",
        admin=admin,
        categories=categories,
        max_upload_mb=max_upload_mb,
    )


def _query_admin_filtered_notices(categories: list):
    """Shared admin notice search, category normalization, status, and date-range query helper."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip().lower()
    selected_category = request.args.get("category", "").strip()
    date_range = request.args.get("date_range", "").strip().lower()

    if status_filter == "active":
        status_filter = Notice.STATUS_PUBLISHED
    elif status_filter and status_filter not in Notice.VALID_STATUSES:
        status_filter = ""

    effective_category = selected_category
    if effective_category:
        low = effective_category.lower()
        existing_lower = {c.category_name.lower() for c in categories}
        if low == "events" and "events" not in existing_lower and "college events" in existing_lower:
            effective_category = "College Events"
        elif low == "others" and "others" not in existing_lower and "other" in existing_lower:
            effective_category = "Other"
        elif low == "academic" and "academic" not in existing_lower and "academic announcements" in existing_lower:
            effective_category = "Academic Announcements"

    if is_supabase_backend_enabled():
        notices = supabase_notices.search_and_filter_notices(
            access_token=_current_access_token(),
            query_str=search_query,
            category_name=effective_category if effective_category and effective_category.lower() != "all" else None,
            status=status_filter or None,
            date_range=date_range or None,
            include_uploader=True,
        )
    else:
        from sqlalchemy import or_

        query = Notice.query.outerjoin(Category, Notice.category_id == Category.id)
        if search_query:
            term = f"%{search_query}%"
            query = query.filter(
                or_(
                    Notice.title.ilike(term),
                    Notice.description.ilike(term),
                    Notice.extracted_text.ilike(term),
                    Notice.department.ilike(term),
                    Notice.venue.ilike(term),
                    Category.category_name.ilike(term),
                )
            )
        if status_filter:
            query = query.filter(Notice.status == status_filter)
        if effective_category and effective_category.lower() != "all":
            query = query.filter(Category.category_name.ilike(effective_category))

        if date_range == "today":
            today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            query = query.filter(Notice.created_at >= today_start)
        elif date_range == "7d":
            query = query.filter(Notice.created_at >= now - timedelta(days=7))
        elif date_range == "30d":
            query = query.filter(Notice.created_at >= now - timedelta(days=30))
        elif date_range == "6m":
            query = query.filter(Notice.created_at >= now - timedelta(days=180))

        notices = query.order_by(Notice.created_at.desc()).all()

    return {
        "notices": notices,
        "search_query": search_query,
        "status_filter": status_filter,
        "selected_category": selected_category,
        "effective_category": effective_category,
        "date_range": date_range,
    }


@main_bp.route("/admin/notices/all")
@admin_required
def admin_all_notices_page():
    """Admin Command Center: All Notices directory with filters and pagination."""
    admin = g.current_user
    if is_supabase_backend_enabled():
        categories = supabase_notices.list_categories(access_token=_current_access_token())
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()
    res = _query_admin_filtered_notices(categories)

    per_page = 6
    page = request.args.get("page", 1, type=int) or 1
    total_count = len(res["notices"])
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    start_idx = (page - 1) * per_page
    paged_notices = res["notices"][start_idx:start_idx + per_page]

    return render_template(
        "admin_all_notices.html",
        active_page="admin_all_notices",
        admin=admin,
        notices=paged_notices,
        categories=categories,
        search_query=res["search_query"],
        status_filter=res["status_filter"],
        selected_category=res["selected_category"],
        effective_category=res["effective_category"],
        date_range=res["date_range"],
        page=page,
        total_pages=total_pages,
        total_count=total_count,
        start_num=start_idx + 1 if total_count > 0 else 0,
        end_num=min(start_idx + len(paged_notices), total_count),
    )


@main_bp.route("/admin/notices")
@admin_required
def admin_notices_page():
    """Admin Command Center: Create, update, and manage all notices."""
    admin = g.current_user
    sb_mode = is_supabase_backend_enabled()
    tok = _current_access_token() if sb_mode else None
    if sb_mode:
        categories = supabase_notices.list_categories(access_token=tok)
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()
    res = _query_admin_filtered_notices(categories)

    per_page = 5
    page = request.args.get("page", 1, type=int) or 1
    total_count = len(res["notices"])
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    start_idx = (page - 1) * per_page
    paged_notices = res["notices"][start_idx:start_idx + per_page]

    edit_id = _parse_entity_id(request.args.get("edit"))
    if sb_mode:
        edit_notice = supabase_notices.get_notice_by_id(edit_id, access_token=tok, include_uploader=True) if edit_id else None
    else:
        edit_notice = db.session.get(Notice, edit_id) if edit_id else None
    max_upload_mb = int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024) // (1024 * 1024))
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    return render_template(
        "admin_notices.html",
        active_page="admin_notices",
        admin=admin,
        notices=paged_notices,
        categories=categories,
        search_query=res["search_query"],
        status_filter=res["status_filter"],
        selected_category=res["selected_category"],
        effective_category=res["effective_category"],
        date_range=res["date_range"],
        page=page,
        total_pages=total_pages,
        total_count=total_count,
        start_num=start_idx + 1 if total_count > 0 else 0,
        end_num=min(start_idx + len(paged_notices), total_count),
        edit_notice=edit_notice,
        max_upload_mb=max_upload_mb,
        today_str=today_str,
    )


def _parse_manage_notice_form(require_content_when_no_file: bool = True, has_file: bool = False):
    """Validate and parse Manage Notices Add/Edit form fields."""
    title = request.form.get("title", "").strip()
    category_id = _parse_entity_id(request.form.get("category_id"))
    raw_status = request.form.get("status", Notice.STATUS_PUBLISHED).strip().lower()
    publish_date_str = request.form.get("publish_date", "").strip()
    description = request.form.get("description", "").strip()

    if len(title) < 2 or len(title) > 255:
        return None, "Notice title must be between 2 and 255 characters."

    if is_supabase_backend_enabled():
        cat = supabase_notices.get_category_by_id(category_id, access_token=_current_access_token()) if category_id else None
    else:
        cat = db.session.get(Category, category_id) if category_id else None
    if not cat:
        return None, "Please select a valid notice category."

    status_val = Notice.STATUS_PUBLISHED if raw_status == "active" else raw_status
    if status_val not in Notice.VALID_STATUSES:
        return None, "Invalid notice status selected."

    if not publish_date_str:
        return None, "Please select a publish / circular date."
    try:
        publish_dt = datetime.strptime(publish_date_str, "%Y-%m-%d")
    except ValueError:
        return None, "Invalid date format. Please use YYYY-MM-DD."

    if require_content_when_no_file and not has_file and len(description) < 3:
        return None, "Notice content is required (or attach a document file for OCR extraction)."

    return {
        "title": title,
        "category_id": cat.id,
        "status": status_val,
        "event_date": publish_dt,
        "description": description or None,
    }, None


@main_bp.route("/admin/notices/manual", methods=["POST"])
@admin_required
def create_manual_notice_action():
    """Create a notice from Manage Notices with optional attachment OCR extraction."""
    admin = g.current_user
    uploaded_file = request.files.get("notice_file") or request.files.get("file")
    has_file = bool(uploaded_file and uploaded_file.filename and uploaded_file.filename.strip())

    cleaned, err = _parse_manage_notice_form(require_content_when_no_file=True, has_file=has_file)
    if err:
        flash(err, "danger")
        return redirect(url_for("main.admin_notices_page"))

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        ingest = None
        if has_file:
            ingest, file_err = supabase_notices.ingest_file_for_ocr(
                uploaded_file,
                allowed_extensions=current_app.config.get("ALLOWED_EXTENSIONS", {"pdf", "png", "jpg", "jpeg"}),
                max_content_length=int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)),
                tesseract_cmd=current_app.config.get("TESSERACT_CMD"),
            )
            if file_err:
                flash(file_err, "danger")
                return redirect(url_for("main.admin_notices_page"))

        extracted_text = ingest["extracted_text"] if ingest else None
        description = cleaned["description"] or (extracted_text[:400] if extracted_text else None)
        if not description and not extracted_text:
            flash("Notice content could not be extracted; please enter notice details manually.", "danger")
            return redirect(url_for("main.admin_notices_page"))

        metadata = ingest.get("metadata", {}) if ingest else {}
        final_status = cleaned["status"]
        redirect_to_review = False
        if has_file and metadata.get("deadline") and final_status == Notice.STATUS_PUBLISHED:
            final_status = Notice.STATUS_DRAFT
            redirect_to_review = True

        try:
            notice = supabase_notices.create_notice_record(
                access_token=tok,
                admin_id=admin.id,
                title=cleaned["title"],
                description=description,
                extracted_text=extracted_text,
                event_date=cleaned["event_date"],
                deadline=metadata.get("deadline"),
                venue=metadata.get("venue"),
                department=metadata.get("department"),
                eligibility=metadata.get("eligibility"),
                category_id=cleaned["category_id"],
                status=final_status,
                ingest=ingest,
                ip_address=request.remote_addr,
            )
        except Exception as exc:
            current_app.logger.error("Supabase manual notice creation failed: %s", exc)
            flash("Unable to create notice in cloud database/storage.", "danger")
            return redirect(url_for("main.admin_notices_page"))

        if redirect_to_review:
            flash("Document uploaded & OCR detected a deadline. Please verify candidate details before publishing live.", "warning")
            return redirect(url_for("main.review_notice", notice_id=notice.id))

        if ingest and ingest.get("warning"):
            flash(f"Notice saved ({ingest['warning']}).", "warning")
        elif final_status == Notice.STATUS_PUBLISHED:
            flash(f"Notice '{notice.title}' has been published live.", "success")
        else:
            flash(f"Notice '{notice.title}' saved as {final_status}.", "info")

        return redirect(url_for("main.admin_notices_page"))

    ingest = None
    if has_file:
        ingest, file_err = _ingest_uploaded_notice_file(uploaded_file)
        if file_err:
            flash(file_err, "danger")
            return redirect(url_for("main.admin_notices_page"))

    extracted_text = ingest["extracted_text"] if ingest else None
    description = cleaned["description"] or (extracted_text[:400] if extracted_text else None)
    if not description and not extracted_text:
        if ingest and ingest.get("stored_filename"):
            (Path(current_app.config["UPLOAD_FOLDER"]) / ingest["stored_filename"]).unlink(missing_ok=True)
        flash("Notice content could not be extracted; please enter notice details manually.", "danger")
        return redirect(url_for("main.admin_notices_page"))

    metadata = ingest.get("metadata", {}) if ingest else {}
    # Preserve OCR review safety: if uploaded document contains extracted deadlines and status wasn't already draft,
    # stage in DRAFT when unverified deadlines are detected unless admin entered explicit text review.
    final_status = cleaned["status"]
    redirect_to_review = False
    if has_file and metadata.get("deadline") and final_status == Notice.STATUS_PUBLISHED:
        final_status = Notice.STATUS_DRAFT
        redirect_to_review = True

    notice = Notice(
        title=cleaned["title"],
        description=description,
        original_filename=ingest["original_filename"] if ingest else None,
        stored_filename=ingest["stored_filename"] if ingest else None,
        file_type=ingest["file_type"] if ingest else None,
        extracted_text=extracted_text,
        event_date=cleaned["event_date"],
        deadline=metadata.get("deadline"),
        venue=metadata.get("venue"),
        department=metadata.get("department"),
        eligibility=metadata.get("eligibility"),
        category_id=cleaned["category_id"],
        status=final_status,
        uploaded_by=admin.id,
    )

    try:
        db.session.add(notice)
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        if ingest and ingest.get("stored_filename"):
            (Path(current_app.config["UPLOAD_FOLDER"]) / ingest["stored_filename"]).unlink(missing_ok=True)
        current_app.logger.error("Manual notice creation failed: %s", exc)
        flash("Unable to create notice due to a database error.", "danger")
        return redirect(url_for("main.admin_notices_page"))

    if redirect_to_review:
        flash("Document uploaded & OCR detected a deadline. Please verify candidate details before publishing live.", "warning")
        return redirect(url_for("main.review_notice", notice_id=notice.id))

    if ingest and ingest.get("warning"):
        flash(f"Notice saved ({ingest['warning']}).", "warning")
    elif final_status == Notice.STATUS_PUBLISHED:
        flash(f"Notice '{notice.title}' has been published live.", "success")
    else:
        flash(f"Notice '{notice.title}' saved as {final_status}.", "info")

    return redirect(url_for("main.admin_notices_page"))


@main_bp.route("/admin/notices/<notice_id>/manage-update", methods=["POST"])
@admin_required
def update_managed_notice_action(notice_id: str):
    """Update an existing notice from the Manage Notices workspace."""
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        abort(404)

    if is_supabase_backend_enabled():
        admin = g.current_user
        tok = _current_access_token()
        notice = supabase_notices.get_notice_by_id(parsed_id, access_token=tok, include_uploader=True)
        if not notice:
            abort(404)

        uploaded_file = request.files.get("notice_file") or request.files.get("file")
        has_new_file = bool(uploaded_file and uploaded_file.filename and uploaded_file.filename.strip())

        cleaned, err = _parse_manage_notice_form(
            require_content_when_no_file=True,
            has_file=has_new_file or bool(notice.extracted_text),
        )
        if err:
            flash(err, "danger")
            return redirect(url_for("main.admin_notices_page", edit=notice.id))

        ingest = None
        if has_new_file:
            ingest, file_err = supabase_notices.ingest_file_for_ocr(
                uploaded_file,
                allowed_extensions=current_app.config.get("ALLOWED_EXTENSIONS", {"pdf", "png", "jpg", "jpeg"}),
                max_content_length=int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)),
                tesseract_cmd=current_app.config.get("TESSERACT_CMD"),
            )
            if file_err:
                flash(file_err, "danger")
                return redirect(url_for("main.admin_notices_page", edit=notice.id))

        updates = {
            "title": cleaned["title"],
            "category_id": cleaned["category_id"],
            "status": cleaned["status"],
            "event_date": cleaned["event_date"],
            "description": cleaned["description"],
        }
        if ingest and ingest.get("extracted_text"):
            updates["extracted_text"] = ingest["extracted_text"]

        try:
            updated = supabase_notices.update_notice_record(
                notice.id,
                access_token=tok,
                admin_id=admin.id,
                updates=updates,
                ingest=ingest,
                ip_address=request.remote_addr,
            )
            flash(f"Notice '{updated.title}' updated successfully.", "success")
        except Exception as exc:
            current_app.logger.error("Supabase notice update failed for %s: %s", notice.id, exc)
            flash("Unable to update notice due to a database/storage error.", "danger")
            return redirect(url_for("main.admin_notices_page", edit=notice.id))

        return redirect(url_for("main.admin_notices_page"))

    notice = db.session.get(Notice, parsed_id)
    if not notice:
        abort(404)

    uploaded_file = request.files.get("notice_file") or request.files.get("file")
    has_new_file = bool(uploaded_file and uploaded_file.filename and uploaded_file.filename.strip())

    cleaned, err = _parse_manage_notice_form(
        require_content_when_no_file=True,
        has_file=has_new_file or bool(notice.extracted_text),
    )
    if err:
        flash(err, "danger")
        return redirect(url_for("main.admin_notices_page", edit=notice.id))

    ingest = None
    old_stored_filename = notice.stored_filename
    if has_new_file:
        ingest, file_err = _ingest_uploaded_notice_file(uploaded_file)
        if file_err:
            flash(file_err, "danger")
            return redirect(url_for("main.admin_notices_page", edit=notice.id))

    notice.title = cleaned["title"]
    notice.category_id = cleaned["category_id"]
    notice.status = cleaned["status"]
    notice.event_date = cleaned["event_date"]
    notice.description = cleaned["description"]
    notice.updated_at = datetime.now(timezone.utc)

    if ingest:
        notice.original_filename = ingest["original_filename"]
        notice.stored_filename = ingest["stored_filename"]
        notice.file_type = ingest["file_type"]
        if ingest["extracted_text"]:
            notice.extracted_text = ingest["extracted_text"]

    try:
        db.session.commit()
        if ingest and old_stored_filename and old_stored_filename != notice.stored_filename:
            (Path(current_app.config["UPLOAD_FOLDER"]) / old_stored_filename).unlink(missing_ok=True)
        flash(f"Notice '{notice.title}' updated successfully.", "success")
    except SQLAlchemyError as exc:
        db.session.rollback()
        if ingest and ingest.get("stored_filename"):
            (Path(current_app.config["UPLOAD_FOLDER"]) / ingest["stored_filename"]).unlink(missing_ok=True)
        current_app.logger.error("Notice update failed for %s: %s", notice.id, exc)
        flash("Unable to update notice due to a database error.", "danger")
        return redirect(url_for("main.admin_notices_page", edit=notice.id))

    return redirect(url_for("main.admin_notices_page"))


@main_bp.route("/admin/categories")
@admin_required
def admin_categories_page():
    """Admin Command Center: Category Management & taxonomy CRUD."""
    admin = g.current_user
    if is_supabase_backend_enabled():
        categories = supabase_notices.list_categories(access_token=_current_access_token(), with_counts=True)
        category_counts = {c.id: c.to_dict()["notice_count"] for c in categories}
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()
        category_counts = {c.id: c.notices.count() for c in categories}
    return render_template(
        "admin_categories.html",
        active_page="admin_categories",
        admin=admin,
        categories=categories,
        category_counts=category_counts,
    )


@main_bp.route("/admin/categories/create", methods=["POST"])
@admin_required
def create_category_action():
    """Create a new notice taxonomy category."""
    name = request.form.get("category_name", "").strip()
    description = request.form.get("description", "").strip() or None

    if len(name) < 2 or len(name) > 100:
        flash("Category name must be between 2 and 100 characters.", "danger")
        return redirect(url_for("main.admin_categories_page"))

    if is_supabase_backend_enabled():
        cat, err, status_code = supabase_notices.create_category(
            name=name,
            description=description,
            access_token=_current_access_token(),
            actor_id=g.current_user.id,
            ip_address=request.remote_addr,
        )
        if err:
            flash(err, "warning" if status_code == 409 else "danger")
        else:
            flash(f"Category '{cat.category_name}' created successfully.", "success")
        return redirect(url_for("main.admin_categories_page"))

    existing = Category.query.filter(Category.category_name.ilike(name)).first()
    if existing:
        flash(f"Category '{existing.category_name}' already exists.", "warning")
        return redirect(url_for("main.admin_categories_page"))

    try:
        cat = Category(category_name=name, description=description)
        db.session.add(cat)
        db.session.commit()
        flash(f"Category '{cat.category_name}' created successfully.", "success")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Category creation error: %s", exc)
        flash("Failed to create category due to a database error.", "danger")

    return redirect(url_for("main.admin_categories_page"))


@main_bp.route("/admin/categories/<category_id>/edit", methods=["POST"])
@admin_required
def edit_category_action(category_id: str):
    """Update an existing notice taxonomy category."""
    parsed_id = _parse_entity_id(category_id)
    if parsed_id is None:
        abort(404)

    if is_supabase_backend_enabled():
        name = request.form.get("category_name", "").strip()
        description = request.form.get("description", "").strip() or None
        if len(name) < 2 or len(name) > 100:
            flash("Category name must be between 2 and 100 characters.", "danger")
            return redirect(url_for("main.admin_categories_page"))

        cat, err, status_code = supabase_notices.update_category(
            category_id=parsed_id,
            name=name,
            description=description,
            access_token=_current_access_token(),
            actor_id=g.current_user.id,
            ip_address=request.remote_addr,
        )
        if status_code == 404:
            abort(404)
        if err:
            flash(err, "danger")
        else:
            flash(f"Category '{cat.category_name}' updated.", "success")
        return redirect(url_for("main.admin_categories_page"))

    cat = db.session.get(Category, parsed_id)
    if not cat:
        abort(404)

    name = request.form.get("category_name", "").strip()
    description = request.form.get("description", "").strip() or None

    if len(name) < 2 or len(name) > 100:
        flash("Category name must be between 2 and 100 characters.", "danger")
        return redirect(url_for("main.admin_categories_page"))

    conflict = Category.query.filter(
        Category.category_name.ilike(name),
        Category.id != cat.id,
    ).first()
    if conflict:
        flash(f"Another category named '{conflict.category_name}' already exists.", "danger")
        return redirect(url_for("main.admin_categories_page"))

    try:
        cat.category_name = name
        cat.description = description
        db.session.commit()
        flash(f"Category '{cat.category_name}' updated.", "success")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Category update error: %s", exc)
        flash("Failed to update category due to a database error.", "danger")

    return redirect(url_for("main.admin_categories_page"))


@main_bp.route("/admin/categories/<category_id>/delete", methods=["POST"])
@admin_required
def delete_category_action(category_id: str):
    """Delete a notice category while safely unassigning linked notices."""
    parsed_id = _parse_entity_id(category_id)
    if parsed_id is None:
        abort(404)

    if is_supabase_backend_enabled():
        cat_name, err, status_code = supabase_notices.delete_category(
            category_id=parsed_id,
            access_token=_current_access_token(),
            actor_id=g.current_user.id,
            ip_address=request.remote_addr,
        )
        if status_code == 404:
            abort(404)
        if err:
            flash(err, "danger")
        else:
            flash(f"Category '{cat_name}' deleted. Any linked circulars were kept without a category.", "info")
        return redirect(url_for("main.admin_categories_page"))

    cat = db.session.get(Category, parsed_id)
    if not cat:
        abort(404)

    cat_name = cat.category_name
    try:
        Notice.query.filter_by(category_id=cat.id).update({"category_id": None})
        db.session.delete(cat)
        db.session.commit()
        flash(f"Category '{cat_name}' deleted. Any linked circulars were kept without a category.", "info")
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Category delete error: %s", exc)
        flash("Failed to delete category due to a database error.", "danger")

    return redirect(url_for("main.admin_categories_page"))


def _format_last_login(dt: Optional[datetime]) -> str:
    """Format a UTC or naive datetime into a clear local display timestamp."""
    if not dt:
        return "Not recorded yet"
    try:
        aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
        local_dt = aware.astimezone()
        return local_dt.strftime("%b %d, %Y \u2022 %I:%M %p")
    except Exception:
        return dt.strftime("%b %d, %Y \u2022 %I:%M %p")


def _save_validated_avatar(uploaded_file):
    """Validate an uploaded profile image (PNG/JPG/JPEG <= 5MB) and store safely under UPLOAD_FOLDER/avatars."""
    if not uploaded_file or not uploaded_file.filename or not uploaded_file.filename.strip():
        return None, None

    allowed_img_exts = {"png", "jpg", "jpeg"}
    is_valid_file, file_err = validate_file_upload(uploaded_file, allowed_img_exts)
    if not is_valid_file:
        return None, file_err or "Please upload a valid PNG or JPG/JPEG image."

    uploaded_file.stream.seek(0, 2)
    size_bytes = uploaded_file.stream.tell()
    uploaded_file.stream.seek(0)
    if size_bytes > 5 * 1024 * 1024:
        return None, "Profile picture exceeds the maximum size of 5 MB."

    original_name = secure_filename(uploaded_file.filename)
    stored_name = f"avatar_{generate_stored_filename(original_name)}"
    avatars_dir = Path(current_app.config["UPLOAD_FOLDER"]) / "avatars"
    avatars_dir.mkdir(parents=True, exist_ok=True)
    saved_path = avatars_dir / stored_name
    uploaded_file.save(str(saved_path))

    try:
        from PIL import Image
        with Image.open(str(saved_path)) as img:
            img.verify()
    except Exception:
        try:
            saved_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None, "Uploaded profile image appears corrupted or invalid."

    return stored_name, None


def _remove_avatar_file(filename: Optional[str]) -> None:
    """Safely remove an obsolete avatar image from disk."""
    if not filename:
        return
    clean_name = secure_filename(filename)
    if not clean_name:
        return
    try:
        avatars_dir = (Path(current_app.config["UPLOAD_FOLDER"]) / "avatars").resolve()
        target = (avatars_dir / clean_name).resolve()
        if target.is_relative_to(avatars_dir) and target.is_file():
            target.unlink(missing_ok=True)
    except OSError:
        pass


@main_bp.route("/media/avatars/<path:filename>")
@login_required
def serve_avatar_file(filename: str):
    """Securely serve authenticated user profile pictures from Supabase Storage or avatars folder."""
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        if not tok:
            abort(401)
        data, mime = supabase_portal.download_avatar_from_storage(tok, filename)
        if data is not None:
            return Response(data, mimetype=mime or "image/png", headers={"Cache-Control": "private, max-age=300"})

    clean_filename = secure_filename(filename)
    if not clean_filename:
        abort(404)

    owner = User.query.filter_by(avatar_filename=clean_filename).first()
    if not owner:
        abort(404)

    avatars_dir = (Path(current_app.config["UPLOAD_FOLDER"]) / "avatars").resolve()
    target_path = (avatars_dir / clean_filename).resolve()
    if not target_path.is_relative_to(avatars_dir) or not target_path.is_file():
        abort(404)

    return send_from_directory(str(avatars_dir), clean_filename)


@main_bp.route("/admin/profile")
@admin_required
def admin_profile_page():
    """Admin Command Center: Administrator profile overview, personal details, and account status."""
    admin = g.current_user
    edit_mode = request.args.get("edit") == "1"
    ref_url = request.referrer or ""
    back_url = url_for("main.admin_dashboard")
    if ref_url and is_safe_redirect_url(ref_url):
        parsed_ref = urlparse(ref_url).path
        if parsed_ref and parsed_ref != request.path and parsed_ref.startswith("/admin"):
            back_url = parsed_ref

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        all_n = supabase_notices.list_notices(access_token=tok)
        all_cats = supabase_notices.list_categories(access_token=tok)
        admin_stats = {
            "notices_uploaded": sum(1 for n in all_n if str(n.uploaded_by or "") == str(admin.id)),
            "published_count": sum(1 for n in all_n if n.status == Notice.STATUS_PUBLISHED),
            "draft_count": sum(1 for n in all_n if n.status == Notice.STATUS_DRAFT),
            "categories_count": len(all_cats),
        }
    else:
        admin_stats = {
            "notices_uploaded": Notice.query.filter_by(uploaded_by=admin.id).count(),
            "published_count": Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).count(),
            "draft_count": Notice.query.filter_by(status=Notice.STATUS_DRAFT).count(),
            "categories_count": Category.query.count(),
        }
    return render_template(
        "admin_profile.html",
        active_page="admin_profile",
        admin=admin,
        admin_stats=admin_stats,
        edit_mode=edit_mode,
        back_url=back_url,
        last_login_display=_format_last_login(getattr(admin, "last_login_at", None)),
    )


@main_bp.route("/admin/profile", methods=["POST"])
@admin_required
def update_admin_profile_action():
    """Validate and persist administrator profile changes including optional avatar upload."""
    import io
    import re

    admin = g.current_user
    full_name = request.form.get("full_name", "").strip()
    has_designation = "designation" in request.form
    designation = request.form.get("designation", "").strip() or None
    department = request.form.get("department", "").strip() or None
    phone = request.form.get("phone", "").strip() or None
    has_email = "email" in request.form
    raw_email = request.form.get("email", "").strip().lower()
    remove_avatar = request.form.get("remove_avatar") == "1"

    if len(full_name) < 2 or len(full_name) > 120:
        flash("Full name must be between 2 and 120 characters.", "danger")
        return redirect(url_for("main.admin_profile_page", edit=1))

    if has_designation and designation and len(designation) > 100:
        flash("Designation cannot exceed 100 characters.", "danger")
        return redirect(url_for("main.admin_profile_page", edit=1))

    if department and len(department) > 100:
        flash("Department unit cannot exceed 100 characters.", "danger")
        return redirect(url_for("main.admin_profile_page", edit=1))

    if has_email:
        valid_email, email_err = validate_email(raw_email)
        if not valid_email:
            flash(email_err or "Please enter a valid email address.", "danger")
            return redirect(url_for("main.admin_profile_page", edit=1))
        if not is_supabase_backend_enabled():
            duplicate = User.query.filter(User.email.ilike(raw_email), User.id != admin.id).first()
            if duplicate:
                flash("That email address is already associated with another account.", "danger")
                return redirect(url_for("main.admin_profile_page", edit=1))

    if phone:
        digit_count = sum(1 for ch in phone if ch.isdigit())
        if len(phone) > 30 or digit_count < 7 or digit_count > 15 or not re.match(r"^[+\d][\d\s\-()]{6,25}$", phone):
            flash("Please enter a valid phone number (7–15 digits, e.g. +91 98765 43210).", "danger")
            return redirect(url_for("main.admin_profile_page", edit=1))

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        payload = {
            "full_name": full_name,
            "department": department,
            "phone": phone,
        }
        if has_designation:
            payload["designation"] = designation
        if has_email:
            payload["email"] = raw_email

        avatar_file = request.files.get("avatar")
        if avatar_file and avatar_file.filename and avatar_file.filename.strip():
            is_valid_file, file_err = validate_file_upload(avatar_file, {"png", "jpg", "jpeg"})
            if not is_valid_file:
                flash(file_err or "Please upload a valid PNG or JPG/JPEG image.", "danger")
                return redirect(url_for("main.admin_profile_page", edit=1))
            raw_bytes = avatar_file.read()
            if len(raw_bytes) > 5 * 1024 * 1024:
                flash("Profile picture exceeds the maximum size of 5 MB.", "danger")
                return redirect(url_for("main.admin_profile_page", edit=1))
            try:
                from PIL import Image
                with Image.open(io.BytesIO(raw_bytes)) as img:
                    img.verify()
            except Exception:
                flash("Uploaded profile image appears corrupted or invalid.", "danger")
                return redirect(url_for("main.admin_profile_page", edit=1))
            ext = Path(secure_filename(avatar_file.filename)).suffix.lstrip(".").lower() or "png"
            mime = "image/png" if ext == "png" else "image/jpeg"
            obj_path, up_err = supabase_portal.upload_avatar_to_storage(
                tok, admin.id, raw_bytes, ext, mime, old_avatar_path=getattr(admin, "avatar_path", None)
            )
            if up_err:
                flash(up_err, "danger")
                return redirect(url_for("main.admin_profile_page", edit=1))
            payload["avatar_path"] = obj_path
        elif remove_avatar and getattr(admin, "avatar_path", None):
            supabase_portal.remove_avatar_from_storage(tok, admin.id, admin.avatar_path)
            payload["avatar_path"] = None

        ok, err = supabase_portal.update_admin_profile_sb(tok, admin.id, payload)
        if ok:
            session["user_name"] = full_name
            if has_email:
                session["user_email"] = raw_email
            flash("Administrator profile updated successfully.", "success")
        else:
            flash(err or "Unable to update administrator profile.", "danger")
            return redirect(url_for("main.admin_profile_page", edit=1))
        return redirect(url_for("main.admin_profile_page"))

    new_avatar_name = None
    avatar_file = request.files.get("avatar")
    if avatar_file and avatar_file.filename and avatar_file.filename.strip():
        new_avatar_name, avatar_err = _save_validated_avatar(avatar_file)
        if avatar_err:
            flash(avatar_err, "danger")
            return redirect(url_for("main.admin_profile_page", edit=1))

    old_avatar_to_delete = None
    try:
        admin.full_name = full_name
        if has_designation:
            admin.designation = designation
        admin.department = department
        admin.phone = phone
        if has_email:
            admin.email = raw_email

        if new_avatar_name:
            if admin.avatar_filename and admin.avatar_filename != new_avatar_name:
                old_avatar_to_delete = admin.avatar_filename
            admin.avatar_filename = new_avatar_name
        elif remove_avatar and admin.avatar_filename:
            old_avatar_to_delete = admin.avatar_filename
            admin.avatar_filename = None

        db.session.commit()
        session["user_name"] = admin.full_name
        session["user_email"] = admin.email
        if old_avatar_to_delete:
            _remove_avatar_file(old_avatar_to_delete)
        flash("Administrator profile updated successfully.", "success")
    except SQLAlchemyError as exc:
        db.session.rollback()
        if new_avatar_name:
            _remove_avatar_file(new_avatar_name)
        current_app.logger.error("Admin profile update error for %s: %s", admin.id, exc)
        flash("Unable to update administrator profile due to a database error.", "danger")
        return redirect(url_for("main.admin_profile_page", edit=1))

    return redirect(url_for("main.admin_profile_page"))


@main_bp.route("/admin/profile/password", methods=["POST"])
@admin_required
def update_admin_password_action():
    """Verify current password and update administrator password."""
    return _change_user_password(g.current_user, "main.admin_profile_page")


def _collect_system_diagnostics() -> dict:
    """Gather real live diagnostics without exposing sensitive configuration secrets."""
    from sqlalchemy import text

    ocr = OCRService(tesseract_cmd=current_app.config.get("TESSERACT_CMD"))
    tesseract_ready = ocr.is_tesseract_available

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        conn = check_supabase_connection()
        all_n = supabase_notices.list_notices(access_token=tok) if tok else []
        all_cats = supabase_notices.list_categories(access_token=tok) if tok else []
        stu_cnt = supabase_notices.count_students_admin(tok) if tok else 0
        total_bytes = sum(getattr(n.documents[0], "file_size_bytes", 0) or 0 for n in all_n if getattr(n, "documents", None))
        return {
            "tesseract_ready": tesseract_ready,
            "db_connected": bool(conn.get("reachable")),
            "db_dialect": "SUPABASE POSTGRESQL",
            "counts": {
                "notices": len(all_n),
                "students": stu_cnt,
                "categories": len(all_cats),
                "reminders": 0,
            },
            "upload_exists": True,
            "disk_file_count": sum(len(getattr(n, "documents", None) or []) for n in all_n),
            "storage_used_mb": round(total_bytes / (1024 * 1024), 2),
            "max_upload_mb": int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024) // (1024 * 1024)),
            "allowed_extensions": sorted(current_app.config.get("ALLOWED_EXTENSIONS", {"pdf", "png", "jpg", "jpeg"})),
            "orphan_count": 0,
            "csrf_enabled": bool(current_app.config.get("CSRF_ENABLED", True) and current_app.config.get("WTF_CSRF_ENABLED", True)),
            "cookie_httponly": bool(current_app.config.get("SESSION_COOKIE_HTTPONLY", True)),
            "cookie_samesite": current_app.config.get("SESSION_COOKIE_SAMESITE", "Lax"),
        }

    db_connected = False
    try:
        db.session.execute(text("SELECT 1"))
        db_connected = True
    except Exception:
        db_connected = False

    db_uri = current_app.config.get("SQLALCHEMY_DATABASE_URI", "")
    dialect = db_uri.split(":")[0] if ":" in db_uri else "unknown"

    upload_folder = Path(current_app.config["UPLOAD_FOLDER"])
    upload_exists = upload_folder.is_dir()
    disk_files = [p for p in upload_folder.iterdir() if p.is_file()] if upload_exists else []
    total_bytes = sum(p.stat().st_size for p in disk_files)

    referenced_files = {
        n.stored_filename for n in Notice.query.with_entities(Notice.stored_filename).all()
        if n.stored_filename
    }
    orphan_files = [p.name for p in disk_files if p.name not in referenced_files]

    return {
        "tesseract_ready": tesseract_ready,
        "db_connected": db_connected,
        "db_dialect": dialect.upper(),
        "counts": {
            "notices": Notice.query.count(),
            "students": User.query.filter_by(role=User.ROLE_STUDENT).count(),
            "categories": Category.query.count(),
            "reminders": ReminderSetting.query.count(),
        },
        "upload_exists": upload_exists,
        "disk_file_count": len(disk_files),
        "storage_used_mb": round(total_bytes / (1024 * 1024), 2),
        "max_upload_mb": int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024) // (1024 * 1024)),
        "allowed_extensions": sorted(current_app.config.get("ALLOWED_EXTENSIONS", {"pdf", "png", "jpg", "jpeg"})),
        "orphan_count": len(orphan_files),
        "csrf_enabled": bool(current_app.config.get("CSRF_ENABLED", True) and current_app.config.get("WTF_CSRF_ENABLED", True)),
        "cookie_httponly": bool(current_app.config.get("SESSION_COOKIE_HTTPONLY", True)),
        "cookie_samesite": current_app.config.get("SESSION_COOKIE_SAMESITE", "Lax"),
    }


@main_bp.route("/admin/settings")
@admin_required
def admin_settings_page():
    """Admin Command Center: Account preferences, security, data management, and diagnostics."""
    import os

    admin = g.current_user
    diag = _collect_system_diagnostics()
    support_email = (
        os.getenv("SUPPORT_EMAIL")
        or os.getenv("MAIL_DEFAULT_SENDER")
        or "notifications@noticelens.edu"
    )
    return render_template(
        "admin_settings.html",
        active_page="admin_settings",
        admin=admin,
        diag=diag,
        support_email=support_email,
    )


@main_bp.route("/admin/settings/preferences", methods=["POST"])
@admin_required
def update_admin_preferences_action():
    """Persist Notification Preferences and Theme Preference for the authenticated Admin."""
    admin = g.current_user
    payload = request.get_json(silent=True) if request.is_json else None

    if payload is not None:
        if "notifications_enabled" in payload:
            enabled = bool(payload.get("notifications_enabled"))
            admin.in_app_alerts_enabled = enabled
            admin.email_notifications_enabled = enabled
        if "theme_preference" in payload:
            raw_theme = str(payload.get("theme_preference", "light")).strip().lower()
            if raw_theme not in ("light", "dark"):
                return jsonify({"error": "Invalid theme selection."}), 400
            admin.theme_preference = raw_theme
    else:
        if "notifications_submitted" in request.form:
            enabled = request.form.get("notifications_enabled") in ("on", "true", "1")
            admin.in_app_alerts_enabled = enabled
            admin.email_notifications_enabled = enabled
        if "theme_preference" in request.form:
            raw_theme = request.form.get("theme_preference", "light").strip().lower()
            if raw_theme not in ("light", "dark"):
                flash("Invalid theme option selected.", "danger")
                return redirect(url_for("main.admin_settings_page"))
            admin.theme_preference = raw_theme

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        in_app = None
        email_en = None
        theme_val = None
        if payload is not None:
            if "notifications_enabled" in payload:
                in_app = bool(payload.get("notifications_enabled"))
                email_en = in_app
            if "theme_preference" in payload:
                raw_theme = str(payload.get("theme_preference", "light")).strip().lower()
                if raw_theme not in ("light", "dark"):
                    return jsonify({"error": "Invalid theme selection."}), 400
                theme_val = raw_theme
        else:
            if "notifications_submitted" in request.form:
                in_app = request.form.get("notifications_enabled") in ("on", "true", "1")
                email_en = in_app
            if "theme_preference" in request.form:
                raw_theme = request.form.get("theme_preference", "light").strip().lower()
                if raw_theme not in ("light", "dark"):
                    flash("Invalid theme option selected.", "danger")
                    return redirect(url_for("main.admin_settings_page"))
                theme_val = raw_theme

        ok, err = supabase_portal.update_user_preferences_sb(
            access_token=tok,
            user_id=admin.id,
            in_app_enabled=in_app,
            email_enabled=email_en,
            theme_preference=theme_val,
        )
        if not ok:
            if payload is not None:
                return jsonify({"error": err or "Unable to save preferences."}), 500
            flash(err or "Unable to save settings.", "danger")
            return redirect(url_for("main.admin_settings_page"))
        if payload is not None:
            return jsonify({
                "status": "ok",
                "notifications_enabled": bool(in_app if in_app is not None else admin.in_app_alerts_enabled),
                "theme_preference": theme_val or admin.theme_preference or "light",
            }), 200
        flash("Settings preferences saved.", "success")
        return redirect(url_for("main.admin_settings_page"))

    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error("Admin preferences update error for %s: %s", admin.id, exc)
        if payload is not None:
            return jsonify({"error": "Unable to save preferences."}), 500
        flash("Unable to save settings due to a database error.", "danger")
        return redirect(url_for("main.admin_settings_page"))

    if payload is not None:
        return jsonify({
            "status": "ok",
            "notifications_enabled": bool(admin.in_app_alerts_enabled),
            "theme_preference": admin.theme_preference or "light",
        }), 200

    flash("Settings preferences saved.", "success")
    return redirect(url_for("main.admin_settings_page"))


@main_bp.route("/admin/settings/password", methods=["POST"])
@admin_required
def update_admin_settings_password_action():
    """Verify current password and update administrator password from Admin Settings."""
    return _change_user_password(g.current_user, "main.admin_settings_page")


def _safe_csv_cell(value) -> str:
    """Neutralize leading spreadsheet formula characters in exported CSV cells."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


@main_bp.route("/admin/settings/export", methods=["GET"])
@admin_required
def export_admin_data_action():
    """Export authorized notice & category records as CSV without exposing sensitive user secrets."""
    import csv
    import io
    from flask import Response

    notices = Notice.query.order_by(Notice.created_at.desc()).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Notice ID",
        "Title",
        "Category",
        "Status",
        "Published / Event Date",
        "Deadline",
        "Venue",
        "Department",
        "Eligibility",
        "File Type",
        "Created At",
    ])
    for n in notices:
        pub_dt = n.event_date or n.created_at
        writer.writerow([
            n.id,
            _safe_csv_cell(n.title),
            _safe_csv_cell(n.category.category_name if n.category else "Uncategorized"),
            _safe_csv_cell(n.status),
            pub_dt.strftime("%Y-%m-%d") if pub_dt else "",
            n.deadline.strftime("%Y-%m-%d %H:%M") if n.deadline else "",
            _safe_csv_cell(n.venue or ""),
            _safe_csv_cell(n.department or ""),
            _safe_csv_cell(n.eligibility or ""),
            _safe_csv_cell(n.file_type or "text"),
            n.created_at.strftime("%Y-%m-%d %H:%M") if n.created_at else "",
        ])

    filename = f"noticelens_notices_export_{datetime.now().strftime('%Y%m%d')}.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@main_bp.route("/admin/settings/clear-cache", methods=["POST"])
@admin_required
def clear_admin_cache_action():
    """Clear only safe transient template/session UI caches without touching DB rows or uploaded files."""
    cleared_items = []

    jinja_cache = getattr(current_app.jinja_env, "cache", None)
    if jinja_cache is not None and hasattr(jinja_cache, "clear"):
        try:
            jinja_cache.clear()
            cleared_items.append("template cache")
        except Exception:
            pass

    preserve_keys = {"user_id", "user_role", "user_name", "user_email", "_csrf_token", "_flashes", "_permanent"}
    for key in list(session.keys()):
        if key not in preserve_keys:
            session.pop(key, None)
    cleared_items.append("transient session cache")

    temp_cache_dir = Path(current_app.config["UPLOAD_FOLDER"]) / ".cache"
    if temp_cache_dir.is_dir():
        for entry in temp_cache_dir.iterdir():
            try:
                if entry.is_file():
                    entry.unlink(missing_ok=True)
            except OSError:
                pass
        cleared_items.append("scratch temp cache")

    current_app.logger.info("Admin %s cleared safe caches: %s", g.current_user.id, ", ".join(cleared_items))
    flash("Application caches cleared safely. All database notices and uploaded files remain intact.", "success")
    return redirect(url_for("main.admin_settings_page"))


@main_bp.route("/admin/settings/cleanup-orphans", methods=["POST"])
@admin_required
def cleanup_orphan_uploads_action():
    """Remove unreferenced files in UPLOAD_FOLDER that are not attached to any Notice record."""
    upload_folder = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    if not upload_folder.is_dir():
        flash("Upload directory does not exist.", "warning")
        return redirect(url_for("main.admin_settings_page"))

    referenced_files = {
        n.stored_filename for n in Notice.query.with_entities(Notice.stored_filename).all()
        if n.stored_filename
    }
    removed = 0
    for item in upload_folder.iterdir():
        if item.is_file() and item.name not in referenced_files and item.resolve().is_relative_to(upload_folder):
            try:
                item.unlink()
                removed += 1
            except OSError as exc:
                current_app.logger.warning("Failed to remove orphan upload %s: %s", item.name, exc)

    if removed > 0:
        flash(f"Cleaned up {removed} orphaned upload file(s).", "success")
    else:
        flash("No orphaned upload files were found.", "info")
    return redirect(url_for("main.admin_settings_page"))


# ---------------------------------------------------------------------------
# Notice Details & Attachment Serving
# ---------------------------------------------------------------------------

def _can_view_notice(notice) -> bool:
    """Allow viewing approved+published notices to members, own notices to faculty, and all to admins."""
    approval = str(getattr(notice, "approval_status", "approved") or "approved").lower()
    if notice.status == Notice.STATUS_PUBLISHED and approval == "approved":
        return True
    current = getattr(g, "current_user", None)
    if not current:
        return False
    if current.is_admin:
        return True
    if getattr(current, "is_faculty", False):
        return str(getattr(notice, "uploaded_by", "")) == str(current.id)
    return False


@main_bp.route("/notices/<notice_id>")
def notice_details(notice_id: str):
    """Render comprehensive notice intelligence details."""
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        abort(404)

    current_user = getattr(g, "current_user", None)
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        if not current_user or not tok:
            flash("Please log in with an approved institutional account to view notice details.", "warning")
            return redirect(url_for("main.login_page", next=request.path))
        is_adm = bool(current_user and current_user.is_admin)
        notice = supabase_notices.get_notice_by_id(parsed_id, access_token=tok, include_uploader=is_adm)
        if not notice or not _can_view_notice(notice):
            abort(404)

        related_notices = []
        if notice.category_id:
            candidates = supabase_notices.list_notices(
                access_token=tok,
                status="published",
                category_id=notice.category_id,
                limit=5,
                include_uploader=is_adm,
            )
            related_notices = [n for n in candidates if n.id != notice.id][:4]

        is_saved = False
        if current_user and tok:
            try:
                from app.services.supabase_client import get_supabase_user_client
                sb_user = get_supabase_user_client(tok)
                saved_resp = (
                    sb_user.table("saved_notices")
                    .select("id")
                    .eq("user_id", current_user.id)
                    .eq("notice_id", notice.id)
                    .limit(1)
                    .execute()
                )
                is_saved = bool(getattr(saved_resp, "data", None))
            except Exception:
                is_saved = False

        return render_template(
            "notice_details.html",
            active_page="notice_details",
            notice=notice,
            related_notices=related_notices,
            is_saved=is_saved,
        )

    notice = db.session.get(Notice, parsed_id)
    if not notice or not _can_view_notice(notice):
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
    """Securely serve uploaded notice files preventing directory traversal and draft leaks."""
    clean_filename = secure_filename(filename)
    if not clean_filename:
        abort(404)

    if is_supabase_backend_enabled():
        current_user = getattr(g, "current_user", None)
        access_token = _current_access_token()
        if not current_user or not access_token:
            if request.is_json:
                return jsonify({"error": "Unauthorized", "message": "Authentication required to access documents."}), 401
            flash("Please log in to view or download notice documents.", "warning")
            return redirect(url_for("main.login_page", next=request.path))

        doc = supabase_notices.get_notice_document_by_filename(clean_filename, access_token)
        if not doc:
            abort(404)

        try:
            file_bytes = supabase_notices.download_notice_document_bytes(doc, access_token)
        except Exception as exc:
            current_app.logger.warning("Private storage download denied/failed for %s: %s", clean_filename, exc)
            abort(404)

        download_flag = request.args.get("download") in ("1", "true", "yes")
        disposition = "attachment" if download_flag else "inline"
        dl_name = secure_filename(doc.original_filename) or clean_filename
        return Response(
            file_bytes,
            mimetype=doc.mime_type or "application/octet-stream",
            headers={
                "Content-Disposition": f'{disposition}; filename="{dl_name}"',
                "Cache-Control": "private, no-store",
            },
        )

    upload_folder = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    target_path = (upload_folder / clean_filename).resolve()

    if not target_path.is_relative_to(upload_folder) or not target_path.is_file():
        abort(404)

    linked_notice = Notice.query.filter_by(stored_filename=clean_filename).first()
    if linked_notice and not _can_view_notice(linked_notice):
        abort(404)

    return send_from_directory(str(upload_folder), clean_filename)


# ---------------------------------------------------------------------------
# Step 1 & 2 & 3: Notice Ingestion & OCR Processing Pipeline
# ---------------------------------------------------------------------------

def _ingest_uploaded_notice_file(uploaded_file):
    """Validate, securely persist, and run OCR/metadata extraction on an uploaded notice file."""
    allowed_exts = current_app.config.get("ALLOWED_EXTENSIONS", {"pdf", "png", "jpg", "jpeg"})
    is_valid_file, file_err = validate_file_upload(uploaded_file, allowed_exts)
    if not is_valid_file:
        return None, file_err or "Please select a valid notice document (PDF, PNG, JPG)."

    original_name = secure_filename(uploaded_file.filename)
    stored_name = generate_stored_filename(original_name)
    upload_folder = Path(current_app.config["UPLOAD_FOLDER"])
    upload_folder.mkdir(parents=True, exist_ok=True)
    saved_path = upload_folder / stored_name
    uploaded_file.save(str(saved_path))

    ocr_service = OCRService(tesseract_cmd=current_app.config.get("TESSERACT_CMD"))
    ocr_result = ocr_service.process_document(str(saved_path))
    if not ocr_result.get("success") and not ocr_result.get("text"):
        try:
            saved_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None, ocr_result.get("error") or "Uploaded document could not be parsed. Please upload a valid PDF or image."

    extracted_text = (ocr_result.get("text") or "").strip()
    return {
        "original_filename": original_name,
        "stored_filename": stored_name,
        "file_type": ocr_result.get("file_type", original_name.rsplit(".", 1)[-1].lower()),
        "extracted_text": extracted_text or None,
        "metadata": ocr_result.get("candidate_metadata", {}),
        "warning": ocr_result.get("warning"),
    }, None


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

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        ingest, file_err = supabase_notices.ingest_file_for_ocr(
            uploaded_file,
            allowed_extensions=current_app.config.get("ALLOWED_EXTENSIONS", {"pdf", "png", "jpg", "jpeg"}),
            max_content_length=int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)),
            tesseract_cmd=current_app.config.get("TESSERACT_CMD"),
        )
        if file_err:
            flash(file_err, "danger")
            next_url = request.form.get("next") or request.referrer
            if next_url and is_safe_redirect_url(next_url):
                return redirect(next_url)
            return redirect(url_for("main.admin_dashboard"))

        extracted_text = ingest["extracted_text"] or ""
        metadata = ingest["metadata"]
        original_name = ingest["original_filename"]
        provided_title = request.form.get("title", "").strip()
        candidate_title = provided_title or metadata.get("event_name") or Path(original_name).stem.replace("_", " ").title()
        category_id = _parse_entity_id(request.form.get("category_id"))

        try:
            notice = supabase_notices.create_notice_record(
                access_token=tok,
                admin_id=admin.id,
                title=candidate_title,
                description=request.form.get("description", "").strip() or None,
                extracted_text=extracted_text or None,
                event_date=metadata.get("event_date"),
                deadline=metadata.get("deadline"),
                venue=metadata.get("venue"),
                department=metadata.get("department") or request.form.get("department", "").strip() or None,
                eligibility=metadata.get("eligibility"),
                category_id=category_id,
                status=Notice.STATUS_DRAFT,
                ingest=ingest,
                ip_address=request.remote_addr,
            )
        except Exception as exc:
            current_app.logger.error("Supabase notice ingestion failed: %s", exc)
            flash("Unable to store uploaded notice in cloud database/storage.", "danger")
            return redirect(url_for("main.admin_dashboard"))

        if ingest.get("warning"):
            flash(f"Document ingested: {ingest['warning']}", "warning")
        else:
            flash("Document processed with OCR! Review candidate fields and verify deadlines before publishing.", "info")

        return redirect(url_for("main.review_notice", notice_id=notice.id))

    ingest, file_err = _ingest_uploaded_notice_file(uploaded_file)
    if file_err:
        flash(file_err, "danger")
        next_url = request.form.get("next") or request.referrer
        if next_url and is_safe_redirect_url(next_url):
            return redirect(next_url)
        return redirect(url_for("main.admin_dashboard"))

    extracted_text = ingest["extracted_text"] or ""
    metadata = ingest["metadata"]
    original_name = ingest["original_filename"]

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
        stored_filename=ingest["stored_filename"],
        file_type=ingest["file_type"],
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

    if ingest.get("warning"):
        flash(f"Document ingested: {ingest['warning']}", "warning")
    else:
        flash("Document processed with OCR! Review candidate fields and verify deadlines before publishing.", "info")

    return redirect(url_for("main.review_notice", notice_id=notice.id))


# ---------------------------------------------------------------------------
# Step 5: Review and Publishing
# ---------------------------------------------------------------------------

@main_bp.route("/admin/notices/<notice_id>/review", methods=["GET"])
@admin_required
def review_notice(notice_id: str):
    """Review and verify extracted OCR text and candidate metadata before publishing."""
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        abort(404)

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        notice = supabase_notices.get_notice_by_id(parsed_id, access_token=tok, include_uploader=True)
        if not notice:
            abort(404)
        categories = supabase_notices.list_categories(access_token=tok)
    else:
        notice = db.session.get(Notice, parsed_id)
        if not notice:
            abort(404)
        categories = Category.query.order_by(Category.category_name.asc()).all()

    return render_template(
        "admin_review.html",
        active_page="admin_dashboard",
        notice=notice,
        categories=categories
    )


@main_bp.route("/admin/notices/<notice_id>/publish", methods=["POST"])
@admin_required
def publish_reviewed_notice(notice_id: str):
    """Update verified fields and publish notice live or save changes as draft."""
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        abort(404)

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        notice = supabase_notices.get_notice_by_id(parsed_id, access_token=tok, include_uploader=True)
        if not notice:
            abort(404)

        title = request.form.get("title", "").strip()
        if not title:
            flash("Notice title cannot be empty.", "danger")
            return redirect(url_for("main.review_notice", notice_id=notice.id))

        submitted_cat_id = _parse_entity_id(request.form.get("category_id"))
        if request.form.get("category_id") and not submitted_cat_id:
            flash("Selected category does not exist.", "danger")
            return redirect(url_for("main.review_notice", notice_id=notice.id))
        if submitted_cat_id and not supabase_notices.get_category_by_id(submitted_cat_id, access_token=tok):
            flash("Selected category does not exist.", "danger")
            return redirect(url_for("main.review_notice", notice_id=notice.id))

        event_date_str = request.form.get("event_date", "").strip()
        deadline_str = request.form.get("deadline", "").strip()
        parsed_event_date = None
        parsed_deadline = None
        if event_date_str:
            try:
                parsed_event_date = datetime.strptime(event_date_str, "%Y-%m-%d")
            except ValueError:
                flash("Invalid event date format. Please use YYYY-MM-DD.", "danger")
                return redirect(url_for("main.review_notice", notice_id=notice.id))
        if deadline_str:
            try:
                parsed_deadline = datetime.strptime(deadline_str, "%Y-%m-%d")
            except ValueError:
                flash("Invalid submission deadline format. Please use YYYY-MM-DD.", "danger")
                return redirect(url_for("main.review_notice", notice_id=notice.id))

        action = request.form.get("action", "publish")
        if action == "publish":
            target_status = Notice.STATUS_PUBLISHED
        elif action == "archive":
            target_status = Notice.STATUS_ARCHIVED
        else:
            target_status = Notice.STATUS_DRAFT

        updates = {
            "title": title,
            "category_id": submitted_cat_id or notice.category_id,
            "department": request.form.get("department", "").strip() or None,
            "venue": request.form.get("venue", "").strip() or None,
            "eligibility": request.form.get("eligibility", "").strip() or None,
            "description": request.form.get("description", "").strip() or None,
            "extracted_text": request.form.get("extracted_text", "").strip() or None,
            "event_date": parsed_event_date,
            "deadline": parsed_deadline,
            "status": target_status,
        }
        updated = supabase_notices.update_notice_record(
            notice.id,
            access_token=tok,
            admin_id=g.current_user.id,
            updates=updates,
            ip_address=request.remote_addr,
        )
        if target_status == Notice.STATUS_PUBLISHED:
            try:
                supabase_portal.notify_college_students_on_notice(tok, updated)
            except Exception:
                pass
            flash(f"Notice '{updated.title}' has been verified and published live to students!", "success")
        elif target_status == Notice.STATUS_ARCHIVED:
            flash(f"Notice '{updated.title}' has been moved to archives.", "info")
        else:
            flash(f"Draft changes saved for notice '{updated.title}'.", "info")
        return redirect(url_for("main.admin_dashboard"))

    notice = db.session.get(Notice, parsed_id)
    if not notice:
        abort(404)

    title = request.form.get("title", "").strip()
    if not title:
        flash("Notice title cannot be empty.", "danger")
        return redirect(url_for("main.review_notice", notice_id=notice.id))

    notice.title = title
    submitted_cat_id = request.form.get("category_id", type=int)
    if submitted_cat_id:
        cat_obj = db.session.get(Category, submitted_cat_id)
        if not cat_obj:
            flash("Selected category does not exist.", "danger")
            return redirect(url_for("main.review_notice", notice_id=notice.id))
        notice.category_id = submitted_cat_id

    notice.department = request.form.get("department", "").strip() or None
    notice.venue = request.form.get("venue", "").strip() or None
    notice.eligibility = request.form.get("eligibility", "").strip() or None
    notice.description = request.form.get("description", "").strip() or None
    notice.extracted_text = request.form.get("extracted_text", "").strip() or None

    # Parse verified dates safely with explicit validation feedback
    event_date_str = request.form.get("event_date", "").strip()
    deadline_str = request.form.get("deadline", "").strip()
    if event_date_str:
        try:
            notice.event_date = datetime.strptime(event_date_str, "%Y-%m-%d")
        except ValueError:
            flash("Invalid event date format. Please use YYYY-MM-DD.", "danger")
            return redirect(url_for("main.review_notice", notice_id=notice.id))
    else:
        notice.event_date = None

    if deadline_str:
        try:
            notice.deadline = datetime.strptime(deadline_str, "%Y-%m-%d")
        except ValueError:
            flash("Invalid submission deadline format. Please use YYYY-MM-DD.", "danger")
            return redirect(url_for("main.review_notice", notice_id=notice.id))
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


@main_bp.route("/admin/notices/<notice_id>/edit", methods=["GET"])
@admin_required
def edit_notice_action(notice_id: str):
    """Alias for review_notice to edit notice details."""
    return review_notice(notice_id)


@main_bp.route("/admin/notices/<notice_id>/archive", methods=["POST"])
@admin_required
def archive_notice_action(notice_id: str):
    """Archive or un-archive a notice circular."""
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        abort(404)

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        notice = supabase_notices.get_notice_by_id(parsed_id, access_token=tok, include_uploader=True)
        if not notice:
            abort(404)
        new_status = Notice.STATUS_PUBLISHED if notice.status == Notice.STATUS_ARCHIVED else Notice.STATUS_ARCHIVED
        updated = supabase_notices.update_notice_record(
            notice.id,
            access_token=tok,
            admin_id=g.current_user.id,
            updates={"status": new_status},
            ip_address=request.remote_addr,
        )
        if new_status == Notice.STATUS_PUBLISHED:
            try:
                supabase_portal.notify_college_students_on_notice(tok, updated)
            except Exception:
                pass
            flash(f"Notice '{updated.title}' restored to published stream.", "success")
        else:
            flash(f"Notice '{updated.title}' has been archived.", "info")
        next_url = request.form.get("next") or request.args.get("next")
        if next_url and is_safe_redirect_url(next_url):
            return redirect(next_url)
        return redirect(url_for("main.admin_dashboard"))

    notice = db.session.get(Notice, parsed_id)
    if not notice:
        abort(404)

    if notice.status == Notice.STATUS_ARCHIVED:
        notice.status = Notice.STATUS_PUBLISHED
        flash(f"Notice '{notice.title}' restored to published stream.", "success")
    else:
        notice.status = Notice.STATUS_ARCHIVED
        flash(f"Notice '{notice.title}' has been archived.", "info")

    db.session.commit()
    next_url = request.form.get("next") or request.args.get("next")
    if next_url and is_safe_redirect_url(next_url):
        return redirect(next_url)
    return redirect(url_for("main.admin_dashboard"))


@main_bp.route("/admin/notices/<notice_id>/delete", methods=["POST"])
@admin_required
def delete_notice_action(notice_id: str):
    """Delete a notice and clean up uploaded attachment."""
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        abort(404)

    if is_supabase_backend_enabled():
        deleted_title = supabase_notices.delete_notice_and_storage(
            parsed_id,
            access_token=_current_access_token(),
            admin_id=g.current_user.id,
            ip_address=request.remote_addr,
        )
        if deleted_title is None:
            abort(404)
        flash(f"Notice '{deleted_title}' was deleted successfully.", "info")
        next_url = request.form.get("next") or request.args.get("next")
        if next_url and is_safe_redirect_url(next_url):
            return redirect(next_url)
        return redirect(url_for("main.admin_dashboard"))

    notice = db.session.get(Notice, parsed_id)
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
    next_url = request.form.get("next") or request.args.get("next")
    if next_url and is_safe_redirect_url(next_url):
        return redirect(next_url)
    return redirect(url_for("main.admin_dashboard"))


# ---------------------------------------------------------------------------
# Student Actions, Reminders & Calendar Exports (Phase 7)
# ---------------------------------------------------------------------------

@main_bp.route("/notices/<notice_id>/reminder", methods=["POST"])
@main_bp.route("/notices/<notice_id>/reminders", methods=["POST"])
@login_required
def create_reminder_action(notice_id: str):
    """
    Handle student reminder configuration with flexible timing presets:
    - 24 hours before (1d)
    - 3 days before (3d)
    - 1 hour before (1h)
    - Custom date & time
    Validates notice is published, has a date, and is not in the past.
    """
    student = g.current_user
    sb_mode = is_supabase_backend_enabled()
    tok = _current_access_token() if sb_mode else None
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        abort(404)
    if sb_mode:
        notice = supabase_notices.get_notice_by_id(parsed_id, access_token=tok)
    else:
        notice = db.session.get(Notice, parsed_id)
    if not notice:
        abort(404)

    def _reminder_redirect():
        next_url = request.form.get("next") or request.args.get("next")
        if next_url and is_safe_redirect_url(next_url):
            return redirect(next_url)
        return redirect(url_for("main.notice_details", notice_id=notice_id))

    if notice.status != Notice.STATUS_PUBLISHED:
        flash("Reminders can only be scheduled for published circulars.", "warning")
        return _reminder_redirect()

    target_date = notice.deadline or notice.event_date
    if target_date and target_date.tzinfo is not None:
        target_date = target_date.astimezone(timezone.utc).replace(tzinfo=None)
    if not target_date:
        flash("This circular does not contain a verified date or deadline to configure reminders.", "warning")
        return _reminder_redirect()

    timing_preset = request.form.get("timing_preset") or request.form.get("reminder_timing", "1d")
    reminder_type = request.form.get("reminder_type", ReminderSetting.TYPE_IN_APP)
    if reminder_type not in ReminderSetting.VALID_TYPES:
        reminder_type = ReminderSetting.TYPE_IN_APP

    if timing_preset == "custom":
        reminder_date_str = request.form.get("custom_reminder_date") or request.form.get("reminder_date")
        if not reminder_date_str:
            flash("Please specify a custom reminder date and time.", "danger")
            return _reminder_redirect()
        try:
            reminder_date = datetime.fromisoformat(reminder_date_str)
        except ValueError:
            flash("Invalid date format for custom reminder.", "danger")
            return _reminder_redirect()
        tz_offset = request.form.get("tz_offset_minutes", type=int)
        if tz_offset is not None and reminder_date.tzinfo is None:
            reminder_date = reminder_date + timedelta(minutes=tz_offset)
        elif reminder_date.tzinfo is not None:
            reminder_date = reminder_date.astimezone(timezone.utc).replace(tzinfo=None)
    elif timing_preset == "3d":
        reminder_date = target_date - timedelta(days=3)
    elif timing_preset == "1h":
        reminder_date = target_date - timedelta(hours=1)
    else:
        reminder_date = target_date - timedelta(days=1)

    try:
        if sb_mode:
            supabase_portal.create_or_update_reminder(
                access_token=tok,
                user_id=student.id,
                notice_id=parsed_id,
                reminder_date=reminder_date,
                reminder_type=reminder_type,
                is_enabled=True,
            )
        else:
            notification_service.create_reminder(
                user_id=student.id,
                notice_id=parsed_id,
                reminder_date=reminder_date,
                reminder_type=reminder_type,
                is_enabled=True
            )
        flash("Deadline reminder scheduled successfully! You will receive an alert when it is due.", "success")
    except ValueError as val_err:
        flash(str(val_err), "danger")
    except Exception:
        flash("Failed to configure reminder alert.", "danger")

    return _reminder_redirect()


@main_bp.route("/notices/<notice_id>/calendar.ics", methods=["GET"])
def export_notice_ics(notice_id: str):
    """
    Export notice event details into an RFC 5545 iCalendar (.ics) file.
    Only generates calendar events when notice is accessible and a verified date is available.
    """
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        abort(404)
    if is_supabase_backend_enabled():
        current_user = getattr(g, "current_user", None)
        tok = _current_access_token()
        if not current_user or not tok:
            return redirect(url_for("main.login_page", next=request.path))
        notice = supabase_notices.get_notice_by_id(parsed_id, access_token=tok)
    else:
        notice = db.session.get(Notice, parsed_id)
    if not notice or not _can_view_notice(notice):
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


@main_bp.route("/api/reminders/<reminder_id>/toggle", methods=["POST"])
@login_required
def toggle_reminder_api(reminder_id: str):
    """Toggle a student reminder setting on or off."""
    student = g.current_user
    parsed_id = _parse_entity_id(reminder_id)
    if parsed_id is None:
        return jsonify({"success": False, "error": "Reminder not found"}), 404
    if is_supabase_backend_enabled():
        rem = supabase_portal.toggle_reminder(_current_access_token(), parsed_id, student.id)
    else:
        rem = notification_service.toggle_reminder(parsed_id, student.id)
    if not rem:
        return jsonify({"success": False, "error": "Reminder not found"}), 404
    return jsonify({"success": True, "is_enabled": rem.is_enabled})


@main_bp.route("/api/reminders/<reminder_id>/edit", methods=["POST"])
@login_required
def edit_reminder_api(reminder_id: str):
    """Edit the scheduled date/time or channel of an existing student reminder."""
    student = g.current_user
    parsed_id = _parse_entity_id(reminder_id)
    if parsed_id is None:
        return jsonify({"success": False, "error": "Reminder not found"}), 404

    payload = request.get_json(silent=True) if request.is_json else request.form
    raw_date = (payload.get("custom_reminder_date") or payload.get("reminder_date") or "").strip()
    raw_type = (payload.get("reminder_type") or ReminderSetting.TYPE_IN_APP).strip()
    if raw_type not in ReminderSetting.VALID_TYPES:
        raw_type = ReminderSetting.TYPE_IN_APP

    if not raw_date:
        return jsonify({"success": False, "error": "Reminder date and time are required."}), 400
    try:
        new_dt = datetime.fromisoformat(raw_date)
    except ValueError:
        return jsonify({"success": False, "error": "Invalid date/time format."}), 400

    try:
        tz_val = payload.get("tz_offset_minutes")
        if tz_val is not None and str(tz_val).strip() != "" and new_dt.tzinfo is None:
            new_dt = new_dt + timedelta(minutes=int(tz_val))
        elif new_dt.tzinfo is not None:
            new_dt = new_dt.astimezone(timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError):
        pass

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if new_dt < now_utc:
        return jsonify({"success": False, "error": "Reminder date and time cannot be in the past."}), 400

    if is_supabase_backend_enabled():
        rem = supabase_portal.edit_reminder(_current_access_token(), parsed_id, student.id, new_dt, raw_type)
        if not rem:
            return jsonify({"success": False, "error": "Reminder not found"}), 404
        if request.is_json:
            return jsonify({"success": True, "reminder": rem.to_dict()}), 200
        flash("Reminder schedule updated successfully.", "success")
        return redirect(url_for("main.student_reminders_page"))

    rem = db.session.get(ReminderSetting, parsed_id)
    if not rem or rem.user_id != student.id:
        return jsonify({"success": False, "error": "Reminder not found"}), 404

    try:
        rem.reminder_date = new_dt
        rem.reminder_type = raw_type
        rem.is_enabled = True
        rem.last_notified_at = None
        db.session.commit()
        if request.is_json:
            return jsonify({"success": True, "reminder": rem.to_dict()}), 200
        flash("Reminder schedule updated successfully.", "success")
        return redirect(url_for("main.student_reminders_page"))
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"success": False, "error": "Database error updating reminder."}), 500


@main_bp.route("/api/reminders/<reminder_id>/delete", methods=["POST"])
@login_required
def delete_reminder_api(reminder_id: str):
    """Delete a student reminder setting."""
    student = g.current_user
    parsed_id = _parse_entity_id(reminder_id)
    if parsed_id is None:
        return jsonify({"success": False, "error": "Reminder not found"}), 404
    if is_supabase_backend_enabled():
        ok = supabase_portal.delete_reminder(_current_access_token(), parsed_id, student.id)
    else:
        ok = notification_service.delete_reminder(parsed_id, student.id)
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
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        supabase_portal.generate_due_reminders_and_alerts(
            access_token=tok,
            user_id=student.id,
            institution_id=getattr(student, "institution_id", None),
            user_email=student.email,
            user_name=student.full_name,
            in_app_enabled=getattr(student, "in_app_alerts_enabled", True),
            email_enabled=getattr(student, "email_notifications_enabled", True),
        )
        notifs = supabase_portal.list_notifications(tok, student.id, unread_only=False, limit=20)
        unread_count = supabase_portal.count_unread_notifications(tok, student.id)
    else:
        notification_service.generate_reminders_and_alerts(user_id=student.id)
        notifs = notification_service.get_user_notifications(student.id, unread_only=False, limit=20)
        unread_count = student.unread_notification_count
    return jsonify({
        "success": True,
        "unread_count": unread_count,
        "data": [n.to_dict() for n in notifs]
    }), 200


@main_bp.route("/api/notifications/poll", methods=["GET"])
@login_required
def poll_notifications_api():
    """Evaluate pending due reminders and return newly triggered & unread notifications."""
    student = g.current_user
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        triggered = supabase_portal.generate_due_reminders_and_alerts(
            access_token=tok,
            user_id=student.id,
            institution_id=getattr(student, "institution_id", None),
            user_email=student.email,
            user_name=student.full_name,
            in_app_enabled=getattr(student, "in_app_alerts_enabled", True),
            email_enabled=getattr(student, "email_notifications_enabled", True),
        )
        unread = supabase_portal.list_notifications(tok, student.id, unread_only=True, limit=10)
        unread_count = supabase_portal.count_unread_notifications(tok, student.id)
    else:
        triggered = notification_service.generate_reminders_and_alerts(user_id=student.id)
        unread = notification_service.get_user_notifications(student.id, unread_only=True, limit=10)
        unread_count = student.unread_notification_count
    return jsonify({
        "success": True,
        "unread_count": unread_count,
        "triggered": [n.to_dict() for n in triggered],
        "unread": [n.to_dict() for n in unread],
    }), 200


@main_bp.route("/sw.js", methods=["GET"])
def service_worker_js():
    """Serve NoticeLens browser notification Service Worker at root scope."""
    static_js = Path(current_app.static_folder) / "js"
    response = send_from_directory(str(static_js), "sw.js", mimetype="application/javascript")
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response


@main_bp.route("/api/notifications/<notification_id>/read", methods=["POST"])
@login_required
def mark_notification_read_api(notification_id: str):
    """Mark a specific notification as read."""
    student = g.current_user
    parsed_id = _parse_entity_id(notification_id)
    if parsed_id is None:
        return jsonify({"success": False, "error": "Notification not found"}), 404
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        ok = supabase_portal.mark_notification_as_read(tok, parsed_id, student.id)
        unread_count = supabase_portal.count_unread_notifications(tok, student.id)
    else:
        ok = notification_service.mark_notification_as_read(parsed_id, student.id)
        unread_count = student.unread_notification_count
    return jsonify({"success": ok, "unread_count": unread_count})


@main_bp.route("/api/notifications/mark-all-read", methods=["POST"])
@login_required
def mark_all_read_api():
    """Mark all notifications as read for current user."""
    student = g.current_user
    if is_supabase_backend_enabled():
        count = supabase_portal.mark_all_notifications_as_read(_current_access_token(), student.id)
    else:
        count = notification_service.mark_all_notifications_as_read(student.id)
    return jsonify({"success": True, "marked_count": count, "unread_count": 0})


# ---------------------------------------------------------------------------
# Asynchronous APIs (Bookmark Toggle & Diagnostics)
# ---------------------------------------------------------------------------

@main_bp.route("/api/notices/<notice_id>/toggle-save", methods=["POST"])
@login_required
def toggle_save_notice(notice_id: str):
    """Toggle bookmark on a notice for the authenticated user."""
    user = g.current_user
    parsed_id = _parse_entity_id(notice_id)
    if parsed_id is None:
        return jsonify({"success": False, "error": "Notice not found"}), 404

    if is_supabase_backend_enabled():
        ok, err, saved_state, status_code = supabase_portal.toggle_saved_notice(
            access_token=_current_access_token(),
            user_id=user.id,
            notice_id=parsed_id,
            ip_address=request.remote_addr,
        )
        if not ok:
            return jsonify({"success": False, "error": err or "Notice not found"}), status_code
        return jsonify({"success": True, "saved": bool(saved_state)}), 200

    notice = db.session.get(Notice, parsed_id)
    if not notice or not _can_view_notice(notice):
        return jsonify({"success": False, "error": "Notice not found"}), 404

    existing = SavedNotice.query.filter_by(user_id=user.id, notice_id=parsed_id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({"success": True, "saved": False})
    else:
        new_save = SavedNotice(user_id=user.id, notice_id=parsed_id)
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

    if request.is_json:
        data = request.get_json(silent=True) or {}
        raw_interests = data.get("interests", [])
        if isinstance(raw_interests, str):
            interest_list = [i.strip() for i in raw_interests.split(",") if i.strip()]
        elif isinstance(raw_interests, list):
            interest_list = [str(i).strip() for i in raw_interests if str(i).strip()]
        else:
            interest_list = []
    else:
        form_list = request.form.getlist("interests")
        if len(form_list) == 1 and "," in form_list[0]:
            interest_list = [i.strip() for i in form_list[0].split(",") if i.strip()]
        else:
            interest_list = [i.strip() for i in form_list if i.strip()]

    if is_supabase_backend_enabled():
        supabase_portal.update_student_interests_sb(_current_access_token(), student.id, interest_list)
        cleaned_list = [str(i).strip() for i in interest_list if str(i).strip()]
        flash("Your notice feed preferences and interests have been updated!", "success")
        if request.is_json:
            return jsonify({"success": True, "interests": cleaned_list})
    else:
        data_access.update_user_interests(student.id, interest_list)
        flash("Your notice feed preferences and interests have been updated!", "success")
        if request.is_json:
            return jsonify({"success": True, "interests": student.interest_list})

    next_url = request.form.get("next") or request.args.get("next")
    if next_url and is_safe_redirect_url(next_url):
        return redirect(next_url)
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

    if is_supabase_backend_enabled():
        current_user = getattr(g, "current_user", None)
        tok = _current_access_token()
        if not current_user or not tok:
            return jsonify({"success": False, "error": "Authentication required."}), 401
        notices = supabase_notices.search_and_filter_notices(
            access_token=tok,
            query_str=query_str,
            category_name=category_name if category_name and category_name.lower() != "all" else None,
            department=department if department and department.lower() != "all" else None,
            event_date_filter=event_filter,
            deadline_filter=deadline_filter,
            sort_by=sort_by,
            status=Notice.STATUS_PUBLISHED,
        )
    else:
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
    """Health check endpoint to verify frontend-backend communication and non-secret env status."""
    from config import is_vercel_runtime
    from app.services.supabase_client import get_supabase_settings

    sb_url, sb_pub_key, sb_srv_key, _ = get_supabase_settings()
    return jsonify({
        "status": "healthy",
        "service": "NoticeLens Intelligence Platform",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "phase": "Phase 6 - Notice Intelligence & Search Complete",
        "config": {
            "vercel_runtime": is_vercel_runtime(),
            "use_supabase_backend_flag": bool(current_app.config.get("USE_SUPABASE_BACKEND", False)),
            "supabase_url_set": bool(sb_url),
            "supabase_publishable_key_set": bool(sb_pub_key),
            "supabase_service_role_set": bool(sb_srv_key),
            "supabase_backend_enabled": is_supabase_backend_enabled(),
        },
    }), 200


@main_bp.route("/api/status", methods=["GET"])
def system_status():
    """Returns runtime database and service status."""
    if is_supabase_backend_enabled():
        conn = check_supabase_connection()
        current_user = getattr(g, "current_user", None)
        tok = _current_access_token()
        cats_count = len(supabase_notices.list_categories(access_token=tok)) if (current_user and tok) else None
        pubs_count = len(supabase_notices.list_notices(access_token=tok, status="published")) if (current_user and tok) else None
        counts_payload = (
            {"categories": cats_count, "published_notices": pubs_count}
            if current_user and tok
            else {"restricted": True}
        )
        return jsonify({
            "app_name": current_app.config.get("APP_NAME", "NoticeLens"),
            "environment": current_app.config.get("ENV", "development"),
            "database_dialect": "supabase_postgres",
            "database_connected": bool(conn.get("reachable")),
            "database_counts": counts_payload,
            "storage_bucket": conn.get("storage_bucket"),
            "max_upload_size_mb": current_app.config.get("MAX_CONTENT_LENGTH", 0) / (1024 * 1024),
            "status": "operational" if conn.get("reachable") else "degraded",
        }), 200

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
    """List notice categories for authenticated institutional members."""
    if is_supabase_backend_enabled():
        current_user = getattr(g, "current_user", None)
        tok = _current_access_token()
        if not current_user or not tok:
            return jsonify({"success": False, "error": "Authentication required."}), 401
        categories = supabase_notices.list_categories(access_token=tok)
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()
    return jsonify({
        "success": True,
        "count": len(categories),
        "data": [c.to_dict() for c in categories]
    }), 200


@main_bp.route("/api/notices", methods=["GET"])
def get_notices():
    """List published notices for authenticated institutional members."""
    if is_supabase_backend_enabled():
        current_user = getattr(g, "current_user", None)
        tok = _current_access_token()
        if not current_user or not tok:
            return jsonify({"success": False, "error": "Authentication required."}), 401
        notices = supabase_notices.list_notices(access_token=tok, status="published", approval_status="approved")
    else:
        notices = (
            Notice.query.filter_by(status=Notice.STATUS_PUBLISHED, approval_status=Notice.APPROVAL_APPROVED)
            .order_by(Notice.created_at.desc())
            .all()
        )
    return jsonify({
        "success": True,
        "count": len(notices),
        "data": [n.to_dict() for n in notices]
    }), 200


# ===========================================================================
# Three-Role Extension: Faculty Login, Admin Faculty Management,
# Notice Approval Workflow, and Dedicated Faculty Dashboard
# ===========================================================================

@main_bp.route("/login/faculty", methods=["GET", "POST"])
def faculty_login_page():
    """Dedicated faculty sign-in route."""
    if request.method == "POST":
        return _process_login(target_role="faculty", template_name="login.html")
    if getattr(g, "current_user", None):
        if g.current_user.is_faculty:
            return redirect(url_for("main.faculty_dashboard"))
        if g.current_user.is_admin:
            return redirect(url_for("main.admin_dashboard"))
        return redirect(url_for("main.student_dashboard"))
    return render_template("login.html", active_page="login", target_role="faculty", next_url=request.args.get("next", ""))


def _ingest_notice_file_local(uploaded_file) -> tuple[Optional[dict], Optional[str]]:
    """Save uploaded PDF/image locally and run OCRService for offline SQLAlchemy mode."""
    is_valid_file, file_err = validate_file_upload(uploaded_file, current_app.config["ALLOWED_EXTENSIONS"])
    if not is_valid_file:
        return None, file_err or "Please upload a valid PDF, PNG, or JPG document."
    original_name = secure_filename(uploaded_file.filename) or "notice_document.pdf"
    stored_name = generate_stored_filename(original_name)
    upload_dir = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    save_path = os.path.join(upload_dir, stored_name)
    uploaded_file.save(save_path)
    ext = original_name.rsplit(".", 1)[-1].lower() if "." in original_name else "pdf"
    ocr_svc = OCRService(tesseract_cmd=os.getenv("TESSERACT_CMD") or None)
    result = ocr_svc.process_document(save_path)
    meta = result.get("candidate_metadata") or {}
    return {
        "original_filename": original_name,
        "stored_filename": stored_name,
        "file_type": ext,
        "extracted_text": (result.get("extracted_text") or result.get("text") or "").strip(),
        "event_date": meta.get("event_date") or result.get("event_date"),
        "deadline": meta.get("deadline") or result.get("deadline"),
        "venue": meta.get("venue") or result.get("venue"),
    }, None


def _parse_optional_dt_input(value: Optional[str]) -> Optional[datetime]:
    """Parse HTML date/datetime-local input string into naive UTC datetime."""
    raw = (value or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Admin: Faculty Management
# ---------------------------------------------------------------------------

@main_bp.route("/admin/faculty", methods=["GET"])
@admin_required
def admin_faculty_page():
    """Main Admin Faculty Management view."""
    search = request.args.get("q", "").strip()
    department = request.args.get("department", "").strip()
    status_filter = request.args.get("status", "").strip().lower()

    if is_supabase_backend_enabled():
        faculty_list, counts, departments = supabase_faculty.list_faculty_for_admin(
            access_token=_current_access_token(),
            search=search,
            department=department,
            status=status_filter,
        )
    else:
        base_q = User.query.filter_by(role=User.ROLE_FACULTY)
        all_faculty = base_q.order_by(User.created_at.desc()).all()
        counts = {
            "total": len(all_faculty),
            "active": sum(1 for f in all_faculty if f.is_active),
            "inactive": sum(1 for f in all_faculty if not f.is_active),
        }
        departments = sorted({f.department for f in all_faculty if f.department})
        faculty_list = []
        q_low = search.lower()
        for fac in all_faculty:
            if q_low and not any(q_low in (val or "").lower() for val in (fac.full_name, fac.email, fac.department, fac.designation)):
                continue
            if department and (fac.department or "").lower() != department.lower():
                continue
            if status_filter == "active" and not fac.is_active:
                continue
            if status_filter == "inactive" and fac.is_active:
                continue
            faculty_list.append(fac)

    return render_template(
        "admin_faculty.html",
        active_page="admin_faculty",
        faculty_list=faculty_list,
        counts=counts,
        departments=departments,
        search_query=search,
        selected_department=department,
        selected_status=status_filter,
        open_add=request.args.get("add") == "1",
    )


@main_bp.route("/admin/faculty/create", methods=["POST"])
@admin_required
def admin_create_faculty_action():
    """Main Admin creates a new faculty/teacher account."""
    if is_supabase_backend_enabled():
        ok, err, fac = supabase_faculty.create_faculty_by_admin(
            access_token=_current_access_token(),
            form_data=request.form,
            ip_address=request.remote_addr,
        )
        if not ok or not fac:
            flash(err or "Unable to create faculty account.", "danger")
            return redirect(url_for("main.admin_faculty_page", add=1))
        flash(
            f"Faculty account created for {fac.full_name} ({fac.email}). First-login password change is required.",
            "success",
        )
        return redirect(url_for("main.admin_faculty_page"))

    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    department = request.form.get("department", "").strip() or None
    designation = request.form.get("designation", "").strip() or "Assistant Professor"
    phone_raw = request.form.get("phone", "").strip()
    temp_password = request.form.get("temp_password", "").strip()

    if len(full_name) < 2:
        flash("Faculty full name must be at least 2 characters.", "danger")
        return redirect(url_for("main.admin_faculty_page", add=1))
    email_ok, email_err = validate_email(email)
    if not email_ok:
        flash(email_err or "Please provide a valid email address.", "danger")
        return redirect(url_for("main.admin_faculty_page", add=1))
    pw_ok, pw_err = validate_password(temp_password)
    if not pw_ok:
        flash(pw_err or "Temporary password must be at least 6 characters.", "danger")
        return redirect(url_for("main.admin_faculty_page", add=1))
    if User.query.filter(User.email.ilike(email)).first():
        flash(f"An account with email '{email}' already exists.", "danger")
        return redirect(url_for("main.admin_faculty_page", add=1))

    canonical_phone = None
    if phone_raw:
        p_ok, p_err, canonical_phone = validate_indian_phone(phone_raw, required=False)
        if not p_ok:
            flash(p_err or "Invalid phone number.", "danger")
            return redirect(url_for("main.admin_faculty_page", add=1))

    fac = User(
        full_name=full_name,
        email=email,
        role=User.ROLE_FACULTY,
        college_name=ALLOWED_COLLEGE_NAME,
        department=department,
        designation=designation,
        phone=canonical_phone,
        password=temp_password,
        is_active=True,
        approval_status=User.APPROVAL_APPROVED,
        must_change_password=True,
    )
    db.session.add(fac)
    db.session.commit()
    flash(f"Faculty account created for {full_name} ({email}).", "success")
    return redirect(url_for("main.admin_faculty_page"))


@main_bp.route("/admin/faculty/<faculty_id>/edit", methods=["POST"])
@admin_required
def admin_edit_faculty_action(faculty_id: str):
    """Main Admin updates a faculty member's details."""
    if is_supabase_backend_enabled():
        ok, err = supabase_faculty.update_faculty_by_admin(
            access_token=_current_access_token(),
            faculty_id=faculty_id,
            form_data=request.form,
            ip_address=request.remote_addr,
        )
        flash("Faculty details updated." if ok else (err or "Unable to update faculty."), "success" if ok else "danger")
        return redirect(url_for("main.admin_faculty_page"))

    parsed_id = _parse_entity_id(faculty_id)
    fac = db.session.get(User, parsed_id) if parsed_id is not None else None
    if not fac or not fac.is_faculty:
        abort(404)
    full_name = request.form.get("full_name", "").strip()
    if len(full_name) < 2:
        flash("Faculty full name must be at least 2 characters.", "danger")
        return redirect(url_for("main.admin_faculty_page"))
    fac.full_name = full_name
    fac.department = request.form.get("department", "").strip() or None
    fac.designation = request.form.get("designation", "").strip() or None
    fac.phone = request.form.get("phone", "").strip() or None
    db.session.commit()
    flash(f"Updated faculty profile for {fac.full_name}.", "success")
    return redirect(url_for("main.admin_faculty_page"))


@main_bp.route("/admin/faculty/<faculty_id>/toggle-status", methods=["POST"])
@admin_required
def admin_toggle_faculty_status_action(faculty_id: str):
    """Main Admin activates or deactivates a faculty account."""
    if is_supabase_backend_enabled():
        ok, err, new_state = supabase_faculty.toggle_faculty_status_by_admin(
            access_token=_current_access_token(),
            faculty_id=faculty_id,
            ip_address=request.remote_addr,
        )
        if not ok:
            flash(err or "Unable to change faculty status.", "danger")
        else:
            flash(f"Faculty account {'activated' if new_state else 'deactivated'}.", "success")
        return redirect(url_for("main.admin_faculty_page"))

    parsed_id = _parse_entity_id(faculty_id)
    fac = db.session.get(User, parsed_id) if parsed_id is not None else None
    if not fac or not fac.is_faculty:
        abort(404)
    fac.is_active = not bool(fac.is_active)
    db.session.commit()
    flash(f"Faculty account for {fac.full_name} {'activated' if fac.is_active else 'deactivated'}.", "success")
    return redirect(url_for("main.admin_faculty_page"))


@main_bp.route("/admin/faculty/<faculty_id>/delete", methods=["POST"])
@admin_required
def admin_delete_faculty_action(faculty_id: str):
    """Main Admin deletes a faculty account."""
    if is_supabase_backend_enabled():
        ok, err = supabase_faculty.delete_faculty_by_admin(
            access_token=_current_access_token(),
            faculty_id=faculty_id,
            ip_address=request.remote_addr,
        )
        flash("Faculty account deleted." if ok else (err or "Unable to delete faculty account."), "success" if ok else "danger")
        return redirect(url_for("main.admin_faculty_page"))

    parsed_id = _parse_entity_id(faculty_id)
    fac = db.session.get(User, parsed_id) if parsed_id is not None else None
    if not fac or not fac.is_faculty:
        abort(404)
    name = fac.full_name
    # Preserve notices uploaded by faculty by detaching uploader FK before delete
    Notice.query.filter_by(uploaded_by=fac.id).update({"uploaded_by": None})
    db.session.delete(fac)
    db.session.commit()
    flash(f"Deleted faculty account for {name}.", "success")
    return redirect(url_for("main.admin_faculty_page"))


# ---------------------------------------------------------------------------
# Admin: Notice Approval Workflow (Pending / Approved / Rejected)
# ---------------------------------------------------------------------------

@main_bp.route("/admin/approvals", methods=["GET"])
@admin_required
def admin_approvals_page():
    """Main Admin Notice Approval Queue with Pending, Approved, and Rejected tabs."""
    active_tab = (request.args.get("tab") or "pending").strip().lower()
    if active_tab not in ("pending", "approved", "rejected"):
        active_tab = "pending"

    if is_supabase_backend_enabled():
        all_notices = supabase_notices.list_notices(access_token=_current_access_token(), include_uploader=True)
    else:
        all_notices = Notice.query.order_by(Notice.created_at.desc()).all()

    pending_notices = [n for n in all_notices if (getattr(n, "approval_status", "approved") or "approved") == "pending"]
    approved_notices = [n for n in all_notices if (getattr(n, "approval_status", "approved") or "approved") == "approved"]
    rejected_notices = [n for n in all_notices if (getattr(n, "approval_status", "approved") or "approved") == "rejected"]

    tab_map = {
        "pending": pending_notices,
        "approved": approved_notices,
        "rejected": rejected_notices,
    }
    return render_template(
        "admin_approvals.html",
        active_page="admin_approvals",
        active_tab=active_tab,
        notices=tab_map[active_tab],
        counts={
            "pending": len(pending_notices),
            "approved": len(approved_notices),
            "rejected": len(rejected_notices),
        },
    )


@main_bp.route("/admin/approvals/<notice_id>/approve", methods=["POST"])
@admin_required
def admin_approve_notice_action(notice_id: str):
    """Main Admin approves a notice and publishes it to students."""
    admin_user = g.current_user
    if is_supabase_backend_enabled():
        try:
            updated = supabase_notices.approve_notice_record(
                notice_id=notice_id,
                access_token=_current_access_token(),
                admin_id=admin_user.id,
                ip_address=request.remote_addr,
            )
            flash(f"Notice '{updated.title}' approved and published to students.", "success")
        except Exception as exc:
            current_app.logger.error("Notice approve error for %s: %s", notice_id, exc)
            flash("Unable to approve notice.", "danger")
        return redirect(url_for("main.admin_approvals_page", tab="pending"))

    parsed_id = _parse_entity_id(notice_id)
    notice = db.session.get(Notice, parsed_id) if parsed_id is not None else None
    if not notice:
        abort(404)
    notice.approval_status = Notice.APPROVAL_APPROVED
    notice.status = Notice.STATUS_PUBLISHED
    notice.rejection_reason = None
    notice.reviewed_by = admin_user.id
    notice.reviewed_at = datetime.now(timezone.utc)
    db.session.commit()
    flash(f"Notice '{notice.title}' approved and published to students.", "success")
    return redirect(url_for("main.admin_approvals_page", tab="pending"))


@main_bp.route("/admin/approvals/<notice_id>/reject", methods=["POST"])
@admin_required
def admin_reject_notice_action(notice_id: str):
    """Main Admin rejects a notice with an explanation."""
    admin_user = g.current_user
    reason = request.form.get("rejection_reason", "").strip()
    if not reason:
        flash("Please provide a rejection reason before rejecting a notice.", "danger")
        return redirect(url_for("main.admin_approvals_page", tab="pending"))

    if is_supabase_backend_enabled():
        try:
            updated = supabase_notices.reject_notice_record(
                notice_id=notice_id,
                access_token=_current_access_token(),
                admin_id=admin_user.id,
                reason=reason,
                ip_address=request.remote_addr,
            )
            flash(f"Notice '{updated.title}' has been rejected.", "warning")
        except Exception as exc:
            current_app.logger.error("Notice reject error for %s: %s", notice_id, exc)
            flash("Unable to reject notice.", "danger")
        return redirect(url_for("main.admin_approvals_page", tab="rejected"))

    parsed_id = _parse_entity_id(notice_id)
    notice = db.session.get(Notice, parsed_id) if parsed_id is not None else None
    if not notice:
        abort(404)
    notice.approval_status = Notice.APPROVAL_REJECTED
    notice.status = Notice.STATUS_DRAFT
    notice.rejection_reason = reason
    notice.reviewed_by = admin_user.id
    notice.reviewed_at = datetime.now(timezone.utc)
    db.session.commit()
    flash(f"Notice '{notice.title}' has been rejected.", "warning")
    return redirect(url_for("main.admin_approvals_page", tab="rejected"))


# ---------------------------------------------------------------------------
# Faculty / Teacher Dashboard & Notice Submission
# ---------------------------------------------------------------------------

@main_bp.route("/faculty/dashboard", methods=["GET"])
@faculty_required
def faculty_dashboard():
    """Dedicated dashboard for teachers showing their submitted notices & approval statuses."""
    faculty = g.current_user
    status_filter = (request.args.get("status") or "").strip().lower()

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        own_notices = supabase_notices.list_notices(
            access_token=tok,
            uploaded_by=faculty.id,
            include_uploader=True,
        )
        categories = supabase_notices.list_categories(access_token=tok)
    else:
        own_notices = (
            Notice.query.filter_by(uploaded_by=faculty.id)
            .order_by(Notice.created_at.desc())
            .all()
        )
        categories = Category.query.order_by(Category.category_name.asc()).all()

    counts = {
        "total": len(own_notices),
        "pending": sum(1 for n in own_notices if (getattr(n, "approval_status", "approved") or "approved") == "pending"),
        "approved": sum(1 for n in own_notices if (getattr(n, "approval_status", "approved") or "approved") == "approved"),
        "rejected": sum(1 for n in own_notices if (getattr(n, "approval_status", "approved") or "approved") == "rejected"),
    }
    filtered = (
        [n for n in own_notices if (getattr(n, "approval_status", "approved") or "approved") == status_filter]
        if status_filter in ("pending", "approved", "rejected")
        else own_notices
    )

    return render_template(
        "faculty_dashboard.html",
        active_page="faculty_dashboard",
        faculty=faculty,
        notices=filtered,
        counts=counts,
        categories=categories,
        selected_status=status_filter,
    )


@main_bp.route("/faculty/upload", methods=["GET"])
@faculty_required
def faculty_upload_page():
    """Render notice submission form for faculty."""
    if is_supabase_backend_enabled():
        categories = supabase_notices.list_categories(access_token=_current_access_token())
    else:
        categories = Category.query.order_by(Category.category_name.asc()).all()
    return render_template(
        "faculty_upload.html",
        active_page="faculty_upload",
        categories=categories,
        notice=None,
    )


@main_bp.route("/faculty/notices/create", methods=["POST"])
@faculty_required
def faculty_create_notice_action():
    """Faculty submits a notice for Main Admin approval (always forced to draft + pending)."""
    faculty = g.current_user
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip() or None
    department = request.form.get("department", "").strip() or faculty.department or None
    venue = request.form.get("venue", "").strip() or None
    eligibility = request.form.get("eligibility", "").strip() or None
    category_id = request.form.get("category_id", "").strip() or None
    event_date = _parse_optional_dt_input(request.form.get("event_date"))
    deadline = _parse_optional_dt_input(request.form.get("deadline"))
    uploaded_file = request.files.get("notice_file")

    if len(title) < 3:
        flash("Notice title must be at least 3 characters.", "danger")
        return redirect(url_for("main.faculty_upload_page"))

    if is_supabase_backend_enabled():
        ingest = None
        if uploaded_file and uploaded_file.filename:
            ingest, file_err = supabase_notices.ingest_file_for_ocr(
                uploaded_file,
                allowed_extensions=current_app.config["ALLOWED_EXTENSIONS"],
                max_content_length=current_app.config["MAX_CONTENT_LENGTH"],
                tesseract_cmd=os.getenv("TESSERACT_CMD") or None,
            )
            if file_err:
                flash(file_err, "danger")
                return redirect(url_for("main.faculty_upload_page"))
        try:
            supabase_notices.create_notice_record(
                access_token=_current_access_token(),
                admin_id=faculty.id,
                title=title,
                description=description,
                extracted_text=(ingest.get("extracted_text") if ingest else None),
                event_date=event_date or (ingest.get("event_date") if ingest else None),
                deadline=deadline or (ingest.get("deadline") if ingest else None),
                venue=venue or (ingest.get("venue") if ingest else None),
                department=department,
                eligibility=eligibility,
                category_id=category_id,
                status="draft",
                approval_status="pending",
                actor_role="faculty",
                ingest=ingest,
                ip_address=request.remote_addr,
            )
            flash("Notice submitted successfully and is pending Main Admin approval.", "success")
            return redirect(url_for("main.faculty_dashboard"))
        except Exception as exc:
            current_app.logger.error("Faculty notice submission error: %s", exc)
            flash("Unable to submit notice. Please try again.", "danger")
            return redirect(url_for("main.faculty_upload_page"))

    file_meta = None
    if uploaded_file and uploaded_file.filename:
        file_meta, file_err = _ingest_notice_file_local(uploaded_file)
        if file_err:
            flash(file_err, "danger")
            return redirect(url_for("main.faculty_upload_page"))

    parsed_cat_id = _parse_entity_id(category_id) if category_id else None
    notice = Notice(
        title=title,
        description=description,
        original_filename=file_meta["original_filename"] if file_meta else None,
        stored_filename=file_meta["stored_filename"] if file_meta else None,
        file_type=file_meta["file_type"] if file_meta else None,
        extracted_text=file_meta["extracted_text"] if file_meta else None,
        event_date=event_date,
        deadline=deadline,
        venue=venue,
        department=department,
        eligibility=eligibility,
        category_id=parsed_cat_id,
        status=Notice.STATUS_DRAFT,
        approval_status=Notice.APPROVAL_PENDING,
        uploaded_by=faculty.id,
    )
    db.session.add(notice)
    db.session.commit()
    flash("Notice submitted successfully and is pending Main Admin approval.", "success")
    return redirect(url_for("main.faculty_dashboard"))


@main_bp.route("/faculty/notices/<notice_id>/edit", methods=["GET", "POST"])
@faculty_required
def faculty_edit_notice_action(notice_id: str):
    """Faculty edits their own pending notice only."""
    faculty = g.current_user

    if is_supabase_backend_enabled():
        tok = _current_access_token()
        notice = supabase_notices.get_notice_by_id(notice_id, access_token=tok, include_uploader=True)
        if not notice or str(notice.uploaded_by) != str(faculty.id):
            abort(403)
        if notice.approval_status != "pending":
            flash("Only pending notices can be edited. Approved or rejected notices are locked.", "warning")
            return redirect(url_for("main.faculty_dashboard"))
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            if len(title) < 3:
                flash("Notice title must be at least 3 characters.", "danger")
                return redirect(url_for("main.faculty_edit_notice_action", notice_id=notice_id))
            ingest = None
            uploaded_file = request.files.get("notice_file")
            if uploaded_file and uploaded_file.filename:
                ingest, file_err = supabase_notices.ingest_file_for_ocr(
                    uploaded_file,
                    allowed_extensions=current_app.config["ALLOWED_EXTENSIONS"],
                    max_content_length=current_app.config["MAX_CONTENT_LENGTH"],
                    tesseract_cmd=os.getenv("TESSERACT_CMD") or None,
                )
                if file_err:
                    flash(file_err, "danger")
                    return redirect(url_for("main.faculty_edit_notice_action", notice_id=notice_id))
            updates = {
                "title": title,
                "description": request.form.get("description", "").strip() or None,
                "department": request.form.get("department", "").strip() or None,
                "venue": request.form.get("venue", "").strip() or None,
                "eligibility": request.form.get("eligibility", "").strip() or None,
                "category_id": request.form.get("category_id", "").strip() or None,
                "event_date": _parse_optional_dt_input(request.form.get("event_date")),
                "deadline": _parse_optional_dt_input(request.form.get("deadline")),
            }
            if ingest:
                updates["extracted_text"] = ingest.get("extracted_text")
            supabase_notices.update_notice_record(
                notice_id=notice_id,
                access_token=tok,
                admin_id=faculty.id,
                updates=updates,
                ingest=ingest,
                ip_address=request.remote_addr,
            )
            flash("Pending notice updated successfully.", "success")
            return redirect(url_for("main.faculty_dashboard"))
        categories = supabase_notices.list_categories(access_token=tok)
        return render_template("faculty_upload.html", active_page="faculty_upload", categories=categories, notice=notice)

    parsed_id = _parse_entity_id(notice_id)
    notice = db.session.get(Notice, parsed_id) if parsed_id is not None else None
    if not notice or str(notice.uploaded_by) != str(faculty.id):
        abort(403)
    if notice.approval_status != Notice.APPROVAL_PENDING:
        flash("Only pending notices can be edited. Approved or rejected notices are locked.", "warning")
        return redirect(url_for("main.faculty_dashboard"))
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if len(title) < 3:
            flash("Notice title must be at least 3 characters.", "danger")
            return redirect(url_for("main.faculty_edit_notice_action", notice_id=notice_id))
        notice.title = title
        notice.description = request.form.get("description", "").strip() or None
        notice.department = request.form.get("department", "").strip() or None
        notice.venue = request.form.get("venue", "").strip() or None
        notice.eligibility = request.form.get("eligibility", "").strip() or None
        cat_raw = request.form.get("category_id", "").strip()
        notice.category_id = _parse_entity_id(cat_raw) if cat_raw else None
        notice.event_date = _parse_optional_dt_input(request.form.get("event_date"))
        notice.deadline = _parse_optional_dt_input(request.form.get("deadline"))
        db.session.commit()
        flash("Pending notice updated successfully.", "success")
        return redirect(url_for("main.faculty_dashboard"))
    categories = Category.query.order_by(Category.category_name.asc()).all()
    return render_template("faculty_upload.html", active_page="faculty_upload", categories=categories, notice=notice)


@main_bp.route("/faculty/notices/<notice_id>/delete", methods=["POST"])
@faculty_required
def faculty_delete_notice_action(notice_id: str):
    """Faculty deletes their own pending notice only."""
    faculty = g.current_user
    if is_supabase_backend_enabled():
        tok = _current_access_token()
        notice = supabase_notices.get_notice_by_id(notice_id, access_token=tok, include_uploader=True)
        if not notice or str(notice.uploaded_by) != str(faculty.id):
            abort(403)
        if notice.approval_status != "pending":
            flash("Only pending notices can be deleted by faculty.", "warning")
            return redirect(url_for("main.faculty_dashboard"))
        supabase_notices.delete_notice_and_storage(notice_id=notice_id, access_token=tok, admin_id=faculty.id, ip_address=request.remote_addr)
        flash("Pending notice deleted.", "success")
        return redirect(url_for("main.faculty_dashboard"))

    parsed_id = _parse_entity_id(notice_id)
    notice = db.session.get(Notice, parsed_id) if parsed_id is not None else None
    if not notice or str(notice.uploaded_by) != str(faculty.id):
        abort(403)
    if notice.approval_status != Notice.APPROVAL_PENDING:
        flash("Only pending notices can be deleted by faculty.", "warning")
        return redirect(url_for("main.faculty_dashboard"))
    db.session.delete(notice)
    db.session.commit()
    flash("Pending notice deleted.", "success")
    return redirect(url_for("main.faculty_dashboard"))
