"""
Input Validation and Sanitization Module for NoticeLens.
Validates user input on the backend to enforce security boundaries.
"""
import re
from typing import Tuple, Optional, Dict, Any

# Standard RFC 5322 compatible email pattern
EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")

# Exclusive Institution Constant
ALLOWED_COLLEGE_NAME = "SJC Institute of Technology"

# Valid Indian 10-digit mobile number pattern (after stripping optional +91 / 0 prefix)
INDIAN_MOBILE_REGEX = re.compile(r"^[6-9]\d{9}$")


def normalize_indian_phone(phone: Optional[str]) -> Optional[str]:
    """Normalize an Indian mobile number string into canonical '+91 XXXXXXXXXX' or None if invalid."""
    if not phone or not isinstance(phone, str):
        return None
    digits = re.sub(r"[\s\-()]+", "", phone.strip())
    if digits.startswith("+91"):
        digits = digits[3:]
    elif digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if not INDIAN_MOBILE_REGEX.match(digits):
        return None
    return f"+91 {digits}"


def validate_indian_phone(phone: Optional[str], required: bool = True) -> Tuple[bool, Optional[str], Optional[str]]:
    """Validate Indian mobile numbers (e.g. +91 9876543210 or 9876543210) cleanly."""
    raw = (phone or "").strip() if isinstance(phone, str) else ""
    if not raw:
        if required:
            return False, "Phone number is required (enter a valid 10-digit Indian mobile number).", None
        return True, None, None

    normalized = normalize_indian_phone(raw)
    if not normalized:
        return (
            False,
            "Please enter a valid 10-digit Indian mobile number starting with 6–9 (e.g. +91 9876543210).",
            None,
        )
    return True, None, normalized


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


def validate_registration_data(data: Dict[str, Any]) -> Tuple[bool, Optional[str], Dict[str, Any]]:
    """
    Validate all student registration input fields on the backend.
    Supports both the college-focused registration form (college_name)
    and extended academic profile payloads (department, academic_year).
    Returns (is_valid, error_message, cleaned_dict).
    """
    full_name = data.get("full_name", "")
    email = data.get("email", "")
    password = data.get("password", "")
    college_name = data.get("college_name", "")
    department = data.get("department", "")
    academic_year = data.get("academic_year", "")

    # 1. Full Name validation
    if not full_name or not isinstance(full_name, str) or len(full_name.strip()) < 2:
        return False, "Please provide your full name (at least 2 characters).", {}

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

    # 4. Phone Number validation (Indian mobile required)
    phone_raw = data.get("phone", "")
    phone_ok, phone_err, canonical_phone = validate_indian_phone(phone_raw, required=True)
    if not phone_ok:
        return False, phone_err, {}

    # 5. College Name strictly restricted to SJC Institute of Technology
    raw_college = college_name.strip() if isinstance(college_name, str) and college_name.strip() else ""
    if raw_college and raw_college.lower() != ALLOWED_COLLEGE_NAME.lower():
        return False, f"NoticeLens registration is exclusively restricted to {ALLOWED_COLLEGE_NAME}.", {}
    cleaned_college = ALLOWED_COLLEGE_NAME

    cleaned_dept = department.strip() if isinstance(department, str) and department.strip() else None
    cleaned_year = academic_year.strip() if isinstance(academic_year, str) and academic_year.strip() else None

    if cleaned_dept and len(cleaned_dept) > 100:
        return False, "Department name is too long.", {}

    if cleaned_year and len(cleaned_year) > 50:
        return False, "Academic year is too long.", {}

    student_id = data.get("student_id") or data.get("usn", "")
    cleaned_student_id = str(student_id).strip().upper() if student_id else None
    if cleaned_student_id and len(cleaned_student_id) > 50:
        return False, "Student ID/USN is too long.", {}

    cleaned_data = {
        "full_name": cleaned_name,
        "email": cleaned_email,
        "phone": canonical_phone,
        "password": password,
        "college_name": cleaned_college,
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

