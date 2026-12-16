"""
Supabase Admin Student Management & Institutional Roster Service for NoticeLens.

Handles:
- Strict server-side admin + institution verification
- Viewing, searching, and filtering institutional students & roster entries
- Creating, editing, approving, rejecting, suspending, reactivating, and deleting students
- Student detail + registration timestamp + activity log retrieval
- Validated bulk CSV student roster enrollment preventing duplicate USNs & emails
"""
import csv
import io
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.services.supabase_auth import (
    SupabaseUserProxy,
    _get_canonical_institution_admin,
    log_activity,
)
from app.services.supabase_client import (
    get_supabase_admin_client,
    get_supabase_user_client,
)
from app.utils.validators import (
    ALLOWED_COLLEGE_NAME,
    normalize_indian_phone,
    validate_email,
    validate_indian_phone,
    validate_password,
)

logger = logging.getLogger(__name__)


def _parse_iso_dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


class StudentRosterEntryProxy:
    """Wrapper representing a roster-only pre-enrolled student (not yet registered on Auth)."""

    def __init__(self, row: Dict[str, Any]):
        self.id: str = f"roster:{row['id']}"
        self.roster_only: bool = True
        self.roster_id: str = str(row["id"])
        self.full_name: str = row.get("full_name") or ""
        self.email: str = (row.get("email") or "").lower()
        self.student_id: Optional[str] = row.get("usn")
        self.phone: Optional[str] = row.get("phone")
        self.department: Optional[str] = row.get("department")
        self.academic_year: Optional[str] = row.get("academic_year")
        self.current_semester: Optional[str] = row.get("semester")
        self.section: Optional[str] = row.get("section")
        self.college_name: str = ALLOWED_COLLEGE_NAME
        self.role: str = "student"
        status = str(row.get("status") or "enrolled").lower()
        self.approval_status: str = "roster_enrolled" if status == "enrolled" else status
        self.is_active: bool = status == "enrolled"
        self.must_change_password: bool = False
        self.last_login_at: Optional[datetime] = None
        self.created_at: Optional[datetime] = _parse_iso_dt(row.get("created_at"))


def _verify_admin_and_institution(access_token: str) -> Tuple[Optional[SupabaseUserProxy], Optional[str]]:
    """
    Re-verify the caller's Supabase JWT via PostgREST RLS (`profiles`) to guarantee
    active approved admin role and canonical institution membership.
    """
    if not access_token:
        return None, None

    try:
        user_client = get_supabase_user_client(access_token)
        auth_user = user_client.auth.get_user(access_token).user
        if not auth_user or not getattr(auth_user, "id", None):
            return None, None
        uid = str(auth_user.id)
        prof_rows = user_client.table("profiles").select("*").eq("id", uid).limit(1).execute().data or []
        if not prof_rows:
            return None, None
        admin_proxy = SupabaseUserProxy(prof_rows[0], access_token=access_token)
        if not admin_proxy.is_admin or not admin_proxy.is_active or admin_proxy.approval_status != "approved":
            return None, None

        inst = _get_canonical_institution_admin()
        if not inst or admin_proxy.institution_id != str(inst["id"]):
            return None, None
        return admin_proxy, str(inst["id"])
    except Exception as exc:
        logger.warning("Admin institution verification failed: %s", exc)
        return None, None


def list_students_admin(
    access_token: str,
    search_query: str = "",
    status_filter: str = "all",
    department_filter: str = "all",
    semester_filter: str = "all",
) -> Dict[str, Any]:
    """
    Return institutional students (registered profiles + pending/enrolled roster entries),
    available department/semester filter options, and summary stats.
    """
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return {
            "students": [],
            "stats": {"total": 0, "pending": 0, "rejected": 0, "active": 0, "inactive": 0, "pending_reset": 0, "roster_only": 0},
            "departments": [],
            "semesters": [],
        }

    user_client = get_supabase_user_client(access_token)
    prof_rows = (
        user_client.table("profiles")
        .select("*")
        .eq("role", "student")
        .eq("institution_id", inst_id)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    roster_rows = (
        user_client.table("student_roster")
        .select("*")
        .eq("institution_id", inst_id)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )

    students: List[Any] = [SupabaseUserProxy(r) for r in prof_rows]
    for s in students:
        s.roster_only = False

    linked_roster_ids = {str(r.get("roster_id")) for r in prof_rows if r.get("roster_id")}
    linked_usns = {str(r.get("student_id") or "").strip().upper() for r in prof_rows if r.get("student_id")}
    roster_only_entries: List[StudentRosterEntryProxy] = []
    for rr in roster_rows:
        rid = str(rr.get("id"))
        usn = str(rr.get("usn") or "").strip().upper()
        if rid not in linked_roster_ids and usn not in linked_usns and rr.get("status") != "removed":
            roster_only_entries.append(StudentRosterEntryProxy(rr))

    # Sort registered students pending first, then active/others by newest
    students.sort(key=lambda s: 0 if s.approval_status == "pending" else 1)

    total_all = len(students)
    pending_all = sum(1 for s in students if s.approval_status == "pending")
    rejected_all = sum(1 for s in students if s.approval_status == "rejected")
    active_all = sum(1 for s in students if s.approval_status == "approved" and s.is_active)
    inactive_all = sum(1 for s in students if s.approval_status == "approved" and not s.is_active)
    pending_reset_all = sum(1 for s in students if s.must_change_password)
    roster_only_all = len(roster_only_entries)

    combined_for_facets = students + roster_only_entries
    departments = sorted({(s.department or "").strip() for s in combined_for_facets if (s.department or "").strip()})
    semesters = sorted({(s.current_semester or s.academic_year or "").strip() for s in combined_for_facets if (s.current_semester or s.academic_year or "").strip()})

    st = (status_filter or "all").strip().lower()
    if st == "roster_only":
        filtered = list(roster_only_entries)
    elif st == "all":
        filtered = list(students) + list(roster_only_entries)
    else:
        filtered = list(students)
        if st == "pending":
            filtered = [s for s in filtered if s.approval_status == "pending"]
        elif st == "rejected":
            filtered = [s for s in filtered if s.approval_status == "rejected"]
        elif st == "active":
            filtered = [s for s in filtered if s.approval_status == "approved" and s.is_active]
        elif st == "inactive":
            filtered = [s for s in filtered if s.approval_status == "approved" and not s.is_active]
        elif st == "pending_reset":
            filtered = [s for s in filtered if s.must_change_password]

    q = (search_query or "").strip()
    if q:
        q_low = q.lower()
        q_digits = re.sub(r"[\s\-()+]+", "", q)
        filtered = [
            s
            for s in filtered
            if q_low in (s.full_name or "").lower()
            or q_low in (s.email or "").lower()
            or q_low in (s.phone or "").lower()
            or (q_digits and q_digits in re.sub(r"[\s\-()+]+", "", s.phone or ""))
            or q_low in (s.student_id or "").lower()
        ]

    dept = (department_filter or "all").strip()
    if dept and dept.lower() != "all":
        filtered = [s for s in filtered if (s.department or "").strip().lower() == dept.lower()]

    sem = (semester_filter or "all").strip()
    if sem and sem.lower() != "all":
        filtered = [
            s
            for s in filtered
            if (s.current_semester or "").strip().lower() == sem.lower()
            or (s.academic_year or "").strip().lower() == sem.lower()
        ]

    return {
        "students": filtered,
        "stats": {
            "total": total_all,
            "pending": pending_all,
            "rejected": rejected_all,
            "active": active_all,
            "inactive": inactive_all,
            "pending_reset": pending_reset_all,
            "roster_only": roster_only_all,
        },
        "departments": departments,
        "semesters": semesters,
    }


def _check_phone_conflict(admin_client, canonical_phone: Optional[str], exclude_profile_id: Optional[str] = None) -> bool:
    if not canonical_phone:
        return False
    rows = admin_client.table("profiles").select("id, phone").execute().data or []
    for r in rows:
        if exclude_profile_id and str(r.get("id")) == str(exclude_profile_id):
            continue
        p = r.get("phone")
        if p and (normalize_indian_phone(p) == canonical_phone or p.strip() == canonical_phone):
            return True
    return False


def create_student_by_admin(
    access_token: str,
    form_data: Dict[str, Any],
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Enroll student onto institutional `student_roster` and provision an approved Auth + Profile account
    with temporary password (`must_change_password=True`).
    Returns (success, error_message, created_user_id).
    """
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Unauthorized administrative session.", None

    full_name = str(form_data.get("full_name") or "").strip()
    email = str(form_data.get("email") or "").strip().lower()
    phone_raw = str(form_data.get("phone") or "").strip()
    temp_password = str(form_data.get("temp_password") or "")
    usn = str(form_data.get("student_id") or form_data.get("usn") or "").strip().upper()
    department = str(form_data.get("department") or "").strip() or None
    academic_year = str(form_data.get("academic_year") or "").strip() or None
    semester = str(form_data.get("current_semester") or form_data.get("semester") or "").strip() or None
    section = str(form_data.get("section") or "").strip().upper() or None

    if len(full_name) < 2 or len(full_name) > 120:
        return False, "Student full name must be between 2 and 120 characters.", None

    email_ok, email_err = validate_email(email)
    if not email_ok:
        return False, email_err or "Please provide a valid email address.", None

    if not usn or len(usn) > 50:
        return False, "A valid institutional Register Number / USN is required (max 50 characters).", None

    phone_ok, phone_err, canonical_phone = validate_indian_phone(phone_raw, required=True)
    if not phone_ok:
        return False, phone_err or "Please provide a valid 10-digit Indian mobile number.", None

    pw_ok, pw_err = validate_password(temp_password)
    if not pw_ok:
        return False, pw_err or "Temporary password must be at least 6 characters.", None

    admin_client = get_supabase_admin_client()
    user_client = get_supabase_user_client(access_token)

    if admin_client.table("profiles").select("id").ilike("email", email).limit(1).execute().data:
        return False, f"An account with email '{email}' already exists.", None

    if _check_phone_conflict(admin_client, canonical_phone):
        return False, f"Phone number '{canonical_phone}' is already registered to another user.", None

    if admin_client.table("profiles").select("id").ilike("student_id", usn).limit(1).execute().data:
        return False, f"Student USN '{usn}' is already registered.", None

    # Check or create institutional roster row via admin RLS client
    existing_roster = (
        user_client.table("student_roster")
        .select("*")
        .eq("institution_id", inst_id)
        .ilike("usn", usn)
        .limit(1)
        .execute()
        .data
        or []
    )
    if existing_roster:
        roster_row = existing_roster[0]
        if str(roster_row.get("email") or "").lower() != email:
            return False, f"USN '{usn}' already exists in roster with another email.", None
        roster_id = str(roster_row["id"])
        user_client.table("student_roster").update(
            {
                "full_name": full_name,
                "phone": canonical_phone,
                "department": department,
                "academic_year": academic_year,
                "semester": semester,
                "section": section,
                "status": "enrolled",
                "enrolled_by": admin_proxy.id,
            }
        ).eq("id", roster_id).execute()
    else:
        email_conflict_roster = (
            user_client.table("student_roster")
            .select("id")
            .eq("institution_id", inst_id)
            .ilike("email", email)
            .limit(1)
            .execute()
            .data
        )
        if email_conflict_roster:
            return False, f"Email '{email}' is already assigned to another USN on the college roster.", None

        r_ins = (
            user_client.table("student_roster")
            .insert(
                {
                    "institution_id": inst_id,
                    "usn": usn,
                    "full_name": full_name,
                    "email": email,
                    "phone": canonical_phone,
                    "department": department,
                    "academic_year": academic_year,
                    "semester": semester,
                    "section": section,
                    "status": "enrolled",
                    "enrolled_by": admin_proxy.id,
                }
            )
            .execute()
            .data
            or []
        )
        if not r_ins:
            return False, "Unable to create institutional student roster entry.", None
        roster_id = str(r_ins[0]["id"])

    try:
        created = admin_client.auth.admin.create_user(
            {
                "email": email,
                "password": temp_password,
                "email_confirm": True,
                "user_metadata": {
                    "full_name": full_name,
                    "college_name": ALLOWED_COLLEGE_NAME,
                },
            }
        )
        uid = str(created.user.id)
    except Exception as exc:
        logger.error("Auth create_user failed for student %s: %s", email, exc)
        return False, f"Unable to create authentication account: {exc}", None

    try:
        admin_client.table("profiles").upsert(
            {
                "id": uid,
                "full_name": full_name,
                "email": email,
                "role": "student",
                "approval_status": "approved",
                "is_active": True,
                "must_change_password": True,
                "student_id": usn,
                "college_name": ALLOWED_COLLEGE_NAME,
                "institution_id": inst_id,
                "roster_id": roster_id,
                "department": department,
                "academic_year": academic_year,
                "current_semester": semester,
                "section": section,
                "phone": canonical_phone,
            },
            on_conflict="id",
        ).execute()
    except Exception as exc:
        logger.error("Profile upsert failed for created student %s: %s", uid, exc)
        try:
            admin_client.auth.admin.delete_user(uid)
        except Exception:
            pass
        return False, "Unable to save student profile record.", None

    log_activity(
        action="admin_student_created",
        entity_type="profile",
        actor_id=admin_proxy.id,
        actor_role="admin",
        entity_id=uid,
        metadata={"email": email, "usn": usn, "roster_id": roster_id, "institution_id": inst_id},
        ip_address=ip_address,
    )
    return True, None, uid


def _get_student_profile_or_roster_admin(
    user_client,
    inst_id: str,
    target_id: str,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Fetch a student profile (and linked roster if any) or a roster-only row."""
    if str(target_id).startswith("roster:"):
        rid = str(target_id).split("roster:", 1)[1]
        r_rows = (
            user_client.table("student_roster")
            .select("*")
            .eq("id", rid)
            .eq("institution_id", inst_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        return None, (r_rows[0] if r_rows else None)

    p_rows = (
        user_client.table("profiles")
        .select("*")
        .eq("id", str(target_id))
        .eq("role", "student")
        .eq("institution_id", inst_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not p_rows:
        return None, None

    prof = p_rows[0]
    roster_row = None
    if prof.get("roster_id"):
        r_rows = (
            user_client.table("student_roster")
            .select("*")
            .eq("id", str(prof["roster_id"]))
            .eq("institution_id", inst_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        roster_row = r_rows[0] if r_rows else None
    return prof, roster_row


def update_student_by_admin(
    access_token: str,
    target_id: str,
    form_data: Dict[str, Any],
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str]]:
    """Edit student personal, academic, email, and USN details cleanly."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Unauthorized administrative session."

    user_client = get_supabase_user_client(access_token)
    admin_client = get_supabase_admin_client()
    prof, roster = _get_student_profile_or_roster_admin(user_client, inst_id, target_id)
    if not prof and not roster:
        return False, "Student record not found."

    full_name = str(form_data.get("full_name") or "").strip()
    email = str(form_data.get("email") or "").strip().lower()
    usn = str(form_data.get("student_id") or form_data.get("usn") or "").strip().upper()
    phone_raw = str(form_data.get("phone") or "").strip()
    department = str(form_data.get("department") or "").strip() or None
    academic_year = str(form_data.get("academic_year") or "").strip() or None
    semester = str(form_data.get("current_semester") or form_data.get("semester") or "").strip() or None
    section = str(form_data.get("section") or "").strip().upper() or None

    if len(full_name) < 2 or len(full_name) > 120:
        return False, "Full name must be between 2 and 120 characters."

    email_ok, email_err = validate_email(email)
    if not email_ok:
        return False, email_err or "Invalid email address."

    if not usn or len(usn) > 50:
        return False, "Register Number / USN is required (max 50 characters)."

    canonical_phone: Optional[str] = None
    if phone_raw:
        phone_ok, phone_err, canonical_phone = validate_indian_phone(phone_raw, required=False)
        if not phone_ok:
            return False, phone_err or "Invalid phone number."

    prof_id = str(prof["id"]) if prof else None
    roster_id = str(roster["id"]) if roster else None

    # Check duplicate email/USN/phone across profiles & roster
    other_prof_email = admin_client.table("profiles").select("id").ilike("email", email).limit(1).execute().data or []
    if other_prof_email and str(other_prof_email[0]["id"]) != (prof_id or ""):
        return False, f"Email '{email}' is already in use by another account."

    other_prof_usn = admin_client.table("profiles").select("id").ilike("student_id", usn).limit(1).execute().data or []
    if other_prof_usn and str(other_prof_usn[0]["id"]) != (prof_id or ""):
        return False, f"USN '{usn}' is already assigned to another student."

    other_r_usn = (
        user_client.table("student_roster").select("id").eq("institution_id", inst_id).ilike("usn", usn).limit(1).execute().data or []
    )
    if other_r_usn and str(other_r_usn[0]["id"]) != (roster_id or ""):
        return False, f"USN '{usn}' already exists on another institutional roster entry."

    other_r_email = (
        user_client.table("student_roster").select("id").eq("institution_id", inst_id).ilike("email", email).limit(1).execute().data or []
    )
    if other_r_email and str(other_r_email[0]["id"]) != (roster_id or ""):
        return False, f"Email '{email}' already exists on another institutional roster entry."

    if canonical_phone and _check_phone_conflict(admin_client, canonical_phone, exclude_profile_id=prof_id):
        return False, f"Phone '{canonical_phone}' is already registered to another user."

    # Update Auth email if profile email changed
    if prof and (prof.get("email") or "").lower() != email:
        try:
            admin_client.auth.admin.update_user_by_id(prof_id, {"email": email, "email_confirm": True})
        except Exception as exc:
            return False, f"Could not update Auth login email: {exc}"

    if roster_id:
        user_client.table("student_roster").update(
            {
                "usn": usn,
                "full_name": full_name,
                "email": email,
                "phone": canonical_phone,
                "department": department,
                "academic_year": academic_year,
                "semester": semester,
                "section": section,
            }
        ).eq("id", roster_id).execute()

    if prof_id:
        user_client.table("profiles").update(
            {
                "full_name": full_name,
                "email": email,
                "student_id": usn,
                "phone": canonical_phone,
                "department": department,
                "academic_year": academic_year,
                "current_semester": semester,
                "section": section,
            }
        ).eq("id", prof_id).execute()

    log_activity(
        action="admin_student_edited",
        entity_type="profile" if prof_id else "student_roster",
        actor_id=admin_proxy.id,
        actor_role="admin",
        entity_id=prof_id or roster_id,
        metadata={"email": email, "usn": usn, "full_name": full_name},
        ip_address=ip_address,
    )
    return True, None


def approve_student_by_admin(
    access_token: str,
    student_id: str,
    temp_password: str = "",
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]], bool]:
    """
    Approve a pending/rejected student profile, confirm their email in Auth, optionally
    set a temporary password (`must_change_password=True`), and activate their linked roster row.
    Returns (success, error_message, updated_profile_dict, issued_temp_pw).
    """
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Unauthorized administrative session.", None, False

    user_client = get_supabase_user_client(access_token)
    admin_client = get_supabase_admin_client()
    prof, roster = _get_student_profile_or_roster_admin(user_client, inst_id, student_id)
    if not prof:
        return False, "Student account not found or belongs to another institution.", None, False

    issued_temp_pw = False
    auth_updates: Dict[str, Any] = {"email_confirm": True}
    if temp_password:
        pw_ok, pw_err = validate_password(temp_password)
        if not pw_ok:
            return False, pw_err or "Temporary password must be at least 6 characters.", None, False
        auth_updates["password"] = temp_password
        issued_temp_pw = True

    try:
        admin_client.auth.admin.update_user_by_id(str(prof["id"]), auth_updates)
    except Exception as exc:
        logger.error("Auth approval update failed for %s: %s", prof["id"], exc)
        return False, "Unable to update student authentication status.", None, False

    # Ensure roster entry is enrolled if linked
    roster_id = prof.get("roster_id")
    if roster_id:
        user_client.table("student_roster").update({"status": "enrolled"}).eq("id", str(roster_id)).execute()

    update_payload: Dict[str, Any] = {
        "approval_status": "approved",
        "is_active": True,
    }
    if issued_temp_pw:
        update_payload["must_change_password"] = True

    updated_rows = (
        user_client.table("profiles")
        .update(update_payload)
        .eq("id", str(prof["id"]))
        .execute()
        .data
        or []
    )
    updated = updated_rows[0] if updated_rows else prof

    log_activity(
        action="admin_student_approved",
        entity_type="profile",
        actor_id=admin_proxy.id,
        actor_role="admin",
        entity_id=str(prof["id"]),
        metadata={"email": prof.get("email"), "usn": prof.get("student_id"), "issued_temp_pw": issued_temp_pw},
        ip_address=ip_address,
    )
    return True, None, updated, issued_temp_pw


def reject_student_by_admin(
    access_token: str,
    student_id: str,
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]]]:
    """Reject a student registration request."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Unauthorized administrative session.", None

    user_client = get_supabase_user_client(access_token)
    prof, _ = _get_student_profile_or_roster_admin(user_client, inst_id, student_id)
    if not prof:
        return False, "Student account not found.", None

    user_client.table("profiles").update(
        {"approval_status": "rejected", "is_active": False}
    ).eq("id", str(prof["id"])).execute()

    log_activity(
        action="admin_student_rejected",
        entity_type="profile",
        actor_id=admin_proxy.id,
        actor_role="admin",
        entity_id=str(prof["id"]),
        metadata={"email": prof.get("email"), "usn": prof.get("student_id")},
        ip_address=ip_address,
    )
    return True, None, prof


def toggle_student_status_by_admin(
    access_token: str,
    student_id: str,
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]], bool]:
    """Suspend or reactivate an existing approved student across both `profiles` and `student_roster`."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Unauthorized administrative session.", None, False

    user_client = get_supabase_user_client(access_token)
    prof, roster = _get_student_profile_or_roster_admin(user_client, inst_id, student_id)
    if not prof:
        if roster:
            new_status = "suspended" if roster.get("status") == "enrolled" else "enrolled"
            user_client.table("student_roster").update({"status": new_status}).eq("id", str(roster["id"])).execute()
            log_activity(
                action="admin_roster_suspended" if new_status == "suspended" else "admin_roster_reactivated",
                entity_type="student_roster",
                actor_id=admin_proxy.id,
                actor_role="admin",
                entity_id=str(roster["id"]),
                metadata={"usn": roster.get("usn"), "status": new_status},
                ip_address=ip_address,
            )
            return True, None, roster, (new_status == "enrolled")
        return False, "Student account not found.", None, False

    if prof.get("approval_status") != "approved":
        return False, "Please approve this student registration before suspending or reactivating the account.", None, False

    new_active = not bool(prof.get("is_active", True))
    new_roster_status = "enrolled" if new_active else "suspended"

    user_client.table("profiles").update({"is_active": new_active}).eq("id", str(prof["id"])).execute()
    if prof.get("roster_id"):
        user_client.table("student_roster").update({"status": new_roster_status}).eq("id", str(prof["roster_id"])).execute()

    log_activity(
        action="admin_student_reactivated" if new_active else "admin_student_suspended",
        entity_type="profile",
        actor_id=admin_proxy.id,
        actor_role="admin",
        entity_id=str(prof["id"]),
        metadata={"email": prof.get("email"), "usn": prof.get("student_id"), "is_active": new_active},
        ip_address=ip_address,
    )
    return True, None, prof, new_active


def delete_student_by_admin(
    access_token: str,
    student_id: str,
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Permanently delete a student Auth user, profile, avatar object, or roster-only entry."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Unauthorized administrative session.", None

    user_client = get_supabase_user_client(access_token)
    admin_client = get_supabase_admin_client()
    prof, roster = _get_student_profile_or_roster_admin(user_client, inst_id, student_id)
    if not prof and not roster:
        return False, "Student record not found.", None

    if not prof and roster:
        name = roster.get("full_name") or roster.get("usn") or "Roster Entry"
        user_client.table("student_roster").delete().eq("id", str(roster["id"])).execute()
        log_activity(
            action="admin_roster_deleted",
            entity_type="student_roster",
            actor_id=admin_proxy.id,
            actor_role="admin",
            entity_id=str(roster["id"]),
            metadata={"usn": roster.get("usn"), "email": roster.get("email")},
            ip_address=ip_address,
        )
        return True, None, name

    uid = str(prof["id"])
    name = prof.get("full_name") or prof.get("email") or "Student"
    avatar_path = prof.get("avatar_path")

    if avatar_path:
        try:
            from app.services.supabase_client import get_supabase_settings
            _, _, _, bucket = get_supabase_settings()
            admin_client.storage.from_(bucket).remove([avatar_path])
        except Exception:
            pass

    if prof.get("roster_id"):
        try:
            user_client.table("student_roster").delete().eq("id", str(prof["roster_id"])).execute()
        except Exception:
            pass

    try:
        admin_client.auth.admin.delete_user(uid)
    except Exception as exc:
        logger.error("Auth delete_user failed for %s: %s", uid, exc)
        return False, "Unable to delete student authentication record.", None

    log_activity(
        action="admin_student_deleted",
        entity_type="profile",
        actor_id=admin_proxy.id,
        actor_role="admin",
        entity_id=uid,
        metadata={"email": prof.get("email"), "usn": prof.get("student_id"), "full_name": name},
        ip_address=ip_address,
    )
    return True, None, name


def get_student_detail_and_activity(access_token: str, student_id: str) -> Optional[Dict[str, Any]]:
    """Return full profile, registration dates, roster record, and recent student activity."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return None

    user_client = get_supabase_user_client(access_token)
    admin_client = get_supabase_admin_client()
    prof, roster = _get_student_profile_or_roster_admin(user_client, inst_id, student_id)
    if not prof and not roster:
        return None

    if not prof and roster:
        logs = (
            user_client.table("activity_logs")
            .select("*")
            .eq("entity_id", str(roster["id"]))
            .order("created_at", desc=True)
            .limit(15)
            .execute()
            .data
            or []
        )
        return {
            "roster_only": True,
            "profile": StudentRosterEntryProxy(roster).to_dict() if hasattr(StudentRosterEntryProxy(roster), "to_dict") else {
                "id": f"roster:{roster['id']}",
                "full_name": roster.get("full_name"),
                "email": roster.get("email"),
                "student_id": roster.get("usn"),
                "department": roster.get("department"),
                "academic_year": roster.get("academic_year"),
                "current_semester": roster.get("semester"),
                "section": roster.get("section"),
                "phone": roster.get("phone"),
                "college_name": ALLOWED_COLLEGE_NAME,
                "approval_status": f"Roster ({roster.get('status')})",
                "created_at": roster.get("created_at"),
                "last_login_at": None,
            },
            "roster": roster,
            "counts": {"saved_notices": 0, "reminders": 0},
            "activities": logs,
        }

    uid = str(prof["id"])
    proxy = SupabaseUserProxy(prof)
    saved_cnt = len(admin_client.table("saved_notices").select("id").eq("user_id", uid).execute().data or [])
    rem_cnt = len(admin_client.table("reminder_settings").select("id").eq("user_id", uid).execute().data or [])

    logs_actor = (
        user_client.table("activity_logs")
        .select("*")
        .eq("actor_id", uid)
        .order("created_at", desc=True)
        .limit(15)
        .execute()
        .data
        or []
    )
    logs_entity = (
        user_client.table("activity_logs")
        .select("*")
        .eq("entity_id", uid)
        .order("created_at", desc=True)
        .limit(15)
        .execute()
        .data
        or []
    )
    merged: Dict[str, Dict[str, Any]] = {}
    for row in logs_actor + logs_entity:
        merged[str(row["id"])] = row
    activities = sorted(merged.values(), key=lambda r: str(r.get("created_at") or ""), reverse=True)[:20]

    return {
        "roster_only": False,
        "profile": proxy.to_dict(),
        "roster": roster,
        "counts": {"saved_notices": saved_cnt, "reminders": rem_cnt},
        "activities": activities,
    }


def import_students_csv(
    access_token: str,
    csv_text: str,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Validate and bulk-enroll college students into `public.student_roster` from CSV.
    Required columns: `usn` (or `student_id`), `full_name`, `email`.
    Optional columns: `phone`, `department`, `academic_year`, `semester`, `section`.
    Rejects duplicate USNs and duplicate emails (both inside the CSV and existing records).
    """
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return {"success": False, "imported": 0, "skipped": 0, "errors": ["Unauthorized administrative session."]}

    clean_text = (csv_text or "").strip()
    if not clean_text:
        return {"success": False, "imported": 0, "skipped": 0, "errors": ["Uploaded CSV file is empty."]}

    try:
        reader = csv.DictReader(io.StringIO(clean_text))
    except Exception as exc:
        return {"success": False, "imported": 0, "skipped": 0, "errors": [f"Invalid CSV format: {exc}"]}

    if not reader.fieldnames:
        return {"success": False, "imported": 0, "skipped": 0, "errors": ["CSV header row is missing."]}

    header_map = {str(h or "").strip().lower(): h for h in reader.fieldnames}
    usn_col = header_map.get("usn") or header_map.get("student_id") or header_map.get("register_number")
    name_col = header_map.get("full_name") or header_map.get("name")
    email_col = header_map.get("email")

    if not usn_col or not name_col or not email_col:
        return {
            "success": False,
            "imported": 0,
            "skipped": 0,
            "errors": ["CSV must contain required columns: usn (or student_id), full_name (or name), email."],
        }

    user_client = get_supabase_user_client(access_token)
    existing_roster = (
        user_client.table("student_roster")
        .select("usn, email")
        .eq("institution_id", inst_id)
        .execute()
        .data
        or []
    )
    existing_profiles = (
        user_client.table("profiles")
        .select("student_id, email")
        .eq("institution_id", inst_id)
        .execute()
        .data
        or []
    )
    seen_usns = {str(r.get("usn") or "").strip().upper() for r in existing_roster if r.get("usn")}
    seen_usns.update(str(p.get("student_id") or "").strip().upper() for p in existing_profiles if p.get("student_id"))

    seen_emails = {str(r.get("email") or "").strip().lower() for r in existing_roster if r.get("email")}
    seen_emails.update(str(p.get("email") or "").strip().lower() for p in existing_profiles if p.get("email"))

    to_insert: List[Dict[str, Any]] = []
    errors: List[str] = []
    skipped = 0

    for idx, row in enumerate(reader, start=2):
        raw_usn = str(row.get(usn_col) or "").strip().upper()
        raw_name = str(row.get(name_col) or "").strip()
        raw_email = str(row.get(email_col) or "").strip().lower()
        raw_phone = str(row.get(header_map.get("phone", ""), "") or "").strip()
        dept = str(row.get(header_map.get("department", ""), "") or "").strip() or None
        acad_yr = str(row.get(header_map.get("academic_year", ""), "") or "").strip() or None
        sem = str(row.get(header_map.get("semester", ""), "") or row.get(header_map.get("current_semester", ""), "") or "").strip() or None
        sec = str(row.get(header_map.get("section", ""), "") or "").strip().upper() or None

        if not raw_usn and not raw_name and not raw_email:
            continue

        if not raw_usn or len(raw_usn) > 50:
            errors.append(f"Row {idx}: Missing or invalid USN.")
            skipped += 1
            continue
        if len(raw_name) < 2 or len(raw_name) > 120:
            errors.append(f"Row {idx} ({raw_usn}): Full name must be 2–120 characters.")
            skipped += 1
            continue
        email_ok, email_err = validate_email(raw_email)
        if not email_ok:
            errors.append(f"Row {idx} ({raw_usn}): {email_err}")
            skipped += 1
            continue

        canonical_phone = None
        if raw_phone:
            ph_ok, ph_err, canonical_phone = validate_indian_phone(raw_phone, required=False)
            if not ph_ok:
                errors.append(f"Row {idx} ({raw_usn}): {ph_err}")
                skipped += 1
                continue

        if raw_usn in seen_usns:
            errors.append(f"Row {idx}: Duplicate USN '{raw_usn}' rejected.")
            skipped += 1
            continue
        if raw_email in seen_emails:
            errors.append(f"Row {idx}: Duplicate email '{raw_email}' rejected.")
            skipped += 1
            continue

        seen_usns.add(raw_usn)
        seen_emails.add(raw_email)
        to_insert.append(
            {
                "institution_id": inst_id,
                "usn": raw_usn,
                "full_name": raw_name,
                "email": raw_email,
                "phone": canonical_phone,
                "department": dept,
                "academic_year": acad_yr,
                "semester": sem,
                "section": sec,
                "status": "enrolled",
                "enrolled_by": admin_proxy.id,
            }
        )

    imported_count = 0
    if to_insert:
        res = user_client.table("student_roster").insert(to_insert).execute()
        imported_count = len(getattr(res, "data", None) or to_insert)
        log_activity(
            action="admin_students_csv_imported",
            entity_type="student_roster",
            actor_id=admin_proxy.id,
            actor_role="admin",
            metadata={"imported": imported_count, "skipped": skipped, "institution_id": inst_id},
            ip_address=ip_address,
        )

    return {
        "success": imported_count > 0 or not errors,
        "imported": imported_count,
        "skipped": skipped,
        "errors": errors,
    }
