"""
Security and Access Control Utilities for NoticeLens.
Enforces authentication hashing standards and role-based authorization constraints.
"""
from functools import wraps
from typing import Any, Callable
from flask import abort, g, jsonify, request
from werkzeug.security import generate_password_hash, check_password_hash


def hash_password(password: str) -> str:
    """Generate secure hash for password."""
    if not password or len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")
    return generate_password_hash(password, method="pbkdf2:sha256")


def verify_password(stored_hash: str, candidate_password: str) -> bool:
    """Verify candidate password against stored hash."""
    if not stored_hash or not candidate_password:
        return False
    return check_password_hash(stored_hash, candidate_password)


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


def admin_required(f: Callable) -> Callable:
    """
    Flask route decorator ensuring the authenticated user has the 'admin' role.
    Assumes current user is set in Flask `g.current_user` or provided in session.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        current_user = getattr(g, "current_user", None)
        if not current_user:
            return jsonify({
                "error": "Unauthorized",
                "message": "Authentication is required to access this resource."
            }), 401

        if getattr(current_user, "role", None) != "admin":
            return jsonify({
                "error": "Forbidden",
                "message": "Access Denied: This operation requires administrative privileges."
            }), 403

        return f(*args, **kwargs)
    return decorated_function

