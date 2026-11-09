"""
Security, CSRF, and Role-Based Access Control Module for NoticeLens.
Enforces authentication hashing standards, session-based CSRF protection,
and strict route protection rules.
"""
import secrets
import hmac
from functools import wraps
from typing import Any, Callable, Optional
from flask import abort, g, jsonify, request, session, redirect, url_for, flash
from werkzeug.security import generate_password_hash, check_password_hash


# ---------------------------------------------------------------------------
# Password Hashing & Verification (Werkzeug PBKDF2:SHA256)
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    """Generate secure salted hash for password (never plaintext)."""
    if not password or len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")
    return generate_password_hash(password, method="pbkdf2:sha256")


def verify_password(stored_hash: str, candidate_password: str) -> bool:
    """Verify candidate password against stored hash."""
    if not stored_hash or not candidate_password:
        return False
    return check_password_hash(stored_hash, candidate_password)


# ---------------------------------------------------------------------------
# CSRF Synchronizer Token Protection
# ---------------------------------------------------------------------------

def generate_csrf_token() -> str:
    """Generate or retrieve cryptographically strong session CSRF token."""
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


def verify_csrf_token(token: Optional[str]) -> bool:
    """Verify candidate CSRF token against session token using constant-time comparison."""
    session_token = session.get("_csrf_token")
    if not session_token or not token:
        return False
    return hmac.compare_digest(session_token, token)


# ---------------------------------------------------------------------------
# Model & Business Logic Access Control Assertions
# ---------------------------------------------------------------------------

def assert_can_modify_notice(user: Any, notice: Any = None) -> None:
    """
    Ensure students cannot modify admin-only notice records.
    Raises PermissionError if the user lacks administrative clearance.
    """
    if not user:
        raise PermissionError("Authentication required.")

    # Only admin users can create, modify, or archive notice records
    if getattr(user, "role", None) != "admin":
        raise PermissionError("Access Denied: Students are not permitted to modify notices.")


def assert_can_manage_categories(user: Any) -> None:
    """Ensure only administrators can create or edit notice categories."""
    if not user:
        raise PermissionError("Authentication required.")
    if getattr(user, "role", None) != "admin":
        raise PermissionError("Access Denied: Category management is restricted to administrators.")


# ---------------------------------------------------------------------------
# Route Guards / Decorators
# ---------------------------------------------------------------------------

def login_required(f: Callable) -> Callable:
    """
    Ensure the user is authenticated in the current session.
    Redirects unauthenticated web requests to /login.
    Returns 401 Unauthorized for API/JSON requests.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        current_user = getattr(g, "current_user", None)
        if not current_user:
            if request.path.startswith("/api/") or request.is_json:
                return jsonify({
                    "error": "Unauthorized",
                    "message": "Authentication required to access this resource."
                }), 401

            flash("Please log in to access this page.", "warning")
            return redirect(url_for("main.login_page", next=request.path))

        return f(*args, **kwargs)
    return decorated_function


def admin_required(f: Callable) -> Callable:
    """
    Route decorator ensuring the authenticated user has the 'admin' role.
    Prevents students or unauthenticated users from accessing administrative functionality.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        current_user = getattr(g, "current_user", None)
        if not current_user:
            if request.path.startswith("/api/") or request.is_json:
                return jsonify({
                    "error": "Unauthorized",
                    "message": "Authentication required to access this resource."
                }), 401

            flash("Please log in with administrator credentials.", "warning")
            return redirect(url_for("main.login_page", next=request.path))

        if getattr(current_user, "role", None) != "admin":
            if request.path.startswith("/api/") or request.is_json:
                return jsonify({
                    "error": "Forbidden",
                    "message": "Access Denied: Administrative privileges required."
                }), 403

            flash("Access denied: Administrative privileges are required to access this page.", "danger")
            abort(403)

        return f(*args, **kwargs)
    return decorated_function
