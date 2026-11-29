"""
Input Validation and Sanitization Module for NoticeLens.
Validates user input on the backend to enforce security boundaries.
"""
import re
from typing import Tuple, Optional, Dict, Any

# Standard RFC 5322 compatible email pattern
EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")


def validate_email(email: Optional[str]) -> Tuple[bool, Optional[str]]:
    """Validate institutional or general email format and length."""
    if not email or not isinstance(email, str):
        return False, "Email address is required."

    cleaned = email.strip().lower()
    if len(cleaned) < 5 or len(cleaned) > 150:
        return False, "Email address must be between 5 and 150 characters."

    if not EMAIL_REGEX.match(cleaned):
        return False, "Please enter a valid email address format (e.g. name@college.edu)."

    return True, None


def validate_password(password: Optional[str]) -> Tuple[bool, Optional[str]]:
    """Enforce minimum password security constraints."""
    if not password or not isinstance(password, str):
        return False, "Password is required."

    if len(password) < 6:
        return False, "Password must be at least 6 characters long."

    if len(password) > 128:
        return False, "Password cannot exceed 128 characters."

    return True, None


def validate_registration_data(data: Dict[str, Any]) -> Tuple[bool, Optional[str], Dict[str, str]]:
    """
    Validate all student registration input fields on the backend.
    Returns (is_valid, error_message, cleaned_dict).
    """
    full_name = data.get("full_name", "")
    email = data.get("email", "")
    password = data.get("password", "")
    department = data.get("department", "")
    academic_year = data.get("academic_year", "")

    # 1. Full Name validation
    if not full_name or not isinstance(full_name, str) or len(full_name.strip()) < 2:
        return False, "Please provide your full legal name (at least 2 characters).", {}

    cleaned_name = full_name.strip()
    if len(cleaned_name) > 120:
        return False, "Full name cannot exceed 120 characters.", {}

    # 2. Email validation
    email_ok, email_err = validate_email(email)
    if not email_ok:
        return False, email_err, {}
    cleaned_email = email.strip().lower()

    # 3. Password validation
    pass_ok, pass_err = validate_password(password)
    if not pass_ok:
        return False, pass_err, {}

    confirm_password = data.get("confirm_password")
    if confirm_password is not None and password != confirm_password:
        return False, "Passwords do not match. Please re-enter.", {}

    # 4. Department validation
    if not department or not isinstance(department, str) or len(department.strip()) < 2:
        return False, "Please select or specify your department.", {}
    cleaned_dept = department.strip()
    if len(cleaned_dept) > 100:
        return False, "Department name is too long.", {}

    # 5. Academic Year validation
    if not academic_year or not isinstance(academic_year, str) or len(academic_year.strip()) < 2:
        return False, "Please select your academic year.", {}
    cleaned_year = academic_year.strip()
    if len(cleaned_year) > 50:
        return False, "Academic year is too long.", {}

    student_id = data.get("student_id") or data.get("usn", "")
    cleaned_student_id = str(student_id).strip().upper() if student_id else None
    if cleaned_student_id and len(cleaned_student_id) > 50:
        return False, "Student ID/USN is too long.", {}

    cleaned_data = {
        "full_name": cleaned_name,
        "email": cleaned_email,
        "password": password,
        "department": cleaned_dept,
        "academic_year": cleaned_year,
        "student_id": cleaned_student_id
    }
    return True, None, cleaned_data


def validate_login_data(data: Dict[str, Any]) -> Tuple[bool, Optional[str], Dict[str, str]]:
    """Validate login form inputs on the backend."""
    raw_id = data.get("email") or data.get("student_id") or data.get("username", "")
    password = data.get("password", "")

    if not raw_id or not isinstance(raw_id, str) or not raw_id.strip():
        return False, "Please enter your email address or Student ID.", {}

    if not password or not isinstance(password, str):
        return False, "Please enter your password.", {}

    cleaned_id = raw_id.strip()
    return True, None, {
        "email": cleaned_id.lower(),
        "identifier": cleaned_id,
        "password": password
    }

