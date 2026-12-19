"""
Supabase Admin Faculty Account Management Service for NoticeLens.

Provides strict server-side Main Admin verification and CRUD operations for
institutional faculty/teacher accounts (role='faculty').
"""
import logging
from typing import Any, Dict, List, Optional, Tuple

from app.services.supabase_auth import (
    SupabaseUserProxy,
    log_activity,
)
from app.services.supabase_client import (
    get_supabase_admin_client,
)
from app.services.supabase_students import _verify_admin_and_institution
from app.utils.validators import (
    ALLOWED_COLLEGE_NAME,
    validate_email,
    validate_indian_phone,
    validate_password,
)

logger = logging.getLogger(__name__)


def list_faculty_for_admin(
    access_token: str,
    search: str = "",
    department: str = "",
    status: str = "",
) -> Tuple[List[SupabaseUserProxy], Dict[str, int], List[str]]:
    """Return filtered faculty profiles, summary counts, and known departments."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return [], {"total": 0, "active": 0, "inactive": 0}, []

    try:
        admin_client = get_supabase_admin_client()
        rows = (
            admin_client.table("profiles")
            .select("*")
            .eq("institution_id", inst_id)
            .eq("role", SupabaseUserProxy.ROLE_FACULTY)
            .order("created_at", desc=True)
            .execute()
            .data
            or []
        )
    except Exception as exc:
        logger.error("Failed listing faculty accounts: %s", exc)
        return [], {"total": 0, "active": 0, "inactive": 0}, []

    all_faculty = [SupabaseUserProxy(r) for r in rows]
    counts = {
        "total": len(all_faculty),
        "active": sum(1 for f in all_faculty if f.is_active),
        "inactive": sum(1 for f in all_faculty if not f.is_active),
    }
    departments = sorted({f.department for f in all_faculty if f.department})

    q = (search or "").strip().lower()
    dept_filter = (department or "").strip().lower()
    status_filter = (status or "").strip().lower()

    filtered = []
    for fac in all_faculty:
        if q and not any(q in (val or "").lower() for val in (fac.full_name, fac.email, fac.department, fac.designation)):
            continue
        if dept_filter and (fac.department or "").lower() != dept_filter:
            continue
        if status_filter == "active" and not fac.is_active:
            continue
        if status_filter == "inactive" and fac.is_active:
            continue
        filtered.append(fac)

    return filtered, counts, departments


def create_faculty_by_admin(
    access_token: str,
    form_data: Dict[str, Any],
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[SupabaseUserProxy]]:
    """Create a Supabase Auth + profiles record strictly scoped to role='faculty'."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Administrative privileges are required to add faculty accounts.", None

    full_name = str(form_data.get("full_name", "")).strip()
    email = str(form_data.get("email", "")).strip().lower()
    department = str(form_data.get("department", "")).strip() or None
    designation = str(form_data.get("designation", "")).strip() or "Assistant Professor"
    phone_raw = str(form_data.get("phone", "")).strip()
    temp_password = str(form_data.get("temp_password") or form_data.get("password") or "").strip()

    if len(full_name) < 2 or len(full_name) > 120:
        return False, "Faculty full name must be between 2 and 120 characters.", None

    email_ok, email_err = validate_email(email)
    if not email_ok:
        return False, email_err or "Please provide a valid email address.", None

    canonical_phone = None
    if phone_raw:
        phone_ok, phone_err, canonical_phone = validate_indian_phone(phone_raw, required=False)
        if not phone_ok:
            return False, phone_err or "Please provide a valid 10-digit Indian mobile number.", None

    pw_ok, pw_err = validate_password(temp_password)
    if not pw_ok:
        return False, pw_err or "Temporary password must be at least 6 characters.", None

    try:
        admin_client = get_supabase_admin_client()
        existing = (
            admin_client.table("profiles")
            .select("id")
            .ilike("email", email)
            .limit(1)
            .execute()
            .data
            or []
        )
        if existing:
            return False, f"An account with email '{email}' already exists.", None

        auth_resp = admin_client.auth.admin.create_user(
            {
                "email": email,
                "password": temp_password,
                "email_confirm": True,
                "user_metadata": {
                    "full_name": full_name,
                    "role": SupabaseUserProxy.ROLE_FACULTY,
                    "college_name": ALLOWED_COLLEGE_NAME,
                },
            }
        )
        created_user = getattr(auth_resp, "user", None)
        uid = str(getattr(created_user, "id", "") or "")
        if not uid:
            return False, "Unable to create authentication account for faculty member.", None

        profile_payload = {
            "id": uid,
            "full_name": full_name,
            "email": email,
            "role": SupabaseUserProxy.ROLE_FACULTY,
            "approval_status": SupabaseUserProxy.APPROVAL_APPROVED,
            "is_active": True,
            "must_change_password": True,
            "institution_id": inst_id,
            "college_name": ALLOWED_COLLEGE_NAME,
            "department": department,
            "designation": designation,
            "phone": canonical_phone,
        }
        up_rows = admin_client.table("profiles").upsert(profile_payload).execute().data or []
        fac_proxy = SupabaseUserProxy(up_rows[0] if up_rows else profile_payload)

        log_activity(
            action="create_faculty",
            entity_type="profile",
            actor_id=admin_proxy.id,
            actor_role=admin_proxy.role,
            entity_id=uid,
            metadata={"email": email, "department": department, "designation": designation},
            ip_address=ip_address,
        )
        return True, None, fac_proxy
    except Exception as exc:
        logger.error("Admin faculty creation error for %s: %s", email, exc)
        return False, "Unable to create faculty account. Verify email uniqueness and Supabase permissions.", None


def update_faculty_by_admin(
    access_token: str,
    faculty_id: str,
    form_data: Dict[str, Any],
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str]]:
    """Update faculty profile metadata within the admin's institution."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Administrative privileges are required."

    full_name = str(form_data.get("full_name", "")).strip()
    department = str(form_data.get("department", "")).strip() or None
    designation = str(form_data.get("designation", "")).strip() or None
    phone_raw = str(form_data.get("phone", "")).strip()

    if len(full_name) < 2 or len(full_name) > 120:
        return False, "Faculty full name must be between 2 and 120 characters."

    canonical_phone = None
    if phone_raw:
        phone_ok, phone_err, canonical_phone = validate_indian_phone(phone_raw, required=False)
        if not phone_ok:
            return False, phone_err or "Please provide a valid 10-digit Indian mobile number."

    try:
        admin_client = get_supabase_admin_client()
        existing = (
            admin_client.table("profiles")
            .select("id,role,institution_id")
            .eq("id", faculty_id)
            .eq("role", SupabaseUserProxy.ROLE_FACULTY)
            .eq("institution_id", inst_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not existing:
            return False, "Faculty account not found."

        admin_client.table("profiles").update(
            {
                "full_name": full_name,
                "department": department,
                "designation": designation,
                "phone": canonical_phone,
            }
        ).eq("id", faculty_id).eq("role", SupabaseUserProxy.ROLE_FACULTY).execute()

        log_activity(
            action="update_faculty",
            entity_type="profile",
            actor_id=admin_proxy.id,
            actor_role=admin_proxy.role,
            entity_id=faculty_id,
            metadata={"department": department, "designation": designation},
            ip_address=ip_address,
        )
        return True, None
    except Exception as exc:
        logger.error("Failed updating faculty %s: %s", faculty_id, exc)
        return False, "Unable to update faculty account."


def toggle_faculty_status_by_admin(
    access_token: str,
    faculty_id: str,
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[bool]]:
    """Activate or deactivate a faculty account."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Administrative privileges are required.", None

    try:
        admin_client = get_supabase_admin_client()
        rows = (
            admin_client.table("profiles")
            .select("id,is_active,email")
            .eq("id", faculty_id)
            .eq("role", SupabaseUserProxy.ROLE_FACULTY)
            .eq("institution_id", inst_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            return False, "Faculty account not found.", None

        new_state = not bool(rows[0].get("is_active", True))
        admin_client.table("profiles").update({"is_active": new_state}).eq("id", faculty_id).execute()

        log_activity(
            action="activate_faculty" if new_state else "deactivate_faculty",
            entity_type="profile",
            actor_id=admin_proxy.id,
            actor_role=admin_proxy.role,
            entity_id=faculty_id,
            metadata={"email": rows[0].get("email"), "is_active": new_state},
            ip_address=ip_address,
        )
        return True, None, new_state
    except Exception as exc:
        logger.error("Failed toggling faculty status %s: %s", faculty_id, exc)
        return False, "Unable to update faculty status.", None


def delete_faculty_by_admin(
    access_token: str,
    faculty_id: str,
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str]]:
    """Delete a faculty account from Supabase Auth (cascade removes profile; notices keep uploaded_by=NULL)."""
    admin_proxy, inst_id = _verify_admin_and_institution(access_token)
    if not admin_proxy or not inst_id:
        return False, "Administrative privileges are required."

    try:
        admin_client = get_supabase_admin_client()
        rows = (
            admin_client.table("profiles")
            .select("id,email,full_name")
            .eq("id", faculty_id)
            .eq("role", SupabaseUserProxy.ROLE_FACULTY)
            .eq("institution_id", inst_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            return False, "Faculty account not found."

        admin_client.auth.admin.delete_user(faculty_id)
        log_activity(
            action="delete_faculty",
            entity_type="profile",
            actor_id=admin_proxy.id,
            actor_role=admin_proxy.role,
            entity_id=faculty_id,
            metadata={"email": rows[0].get("email"), "full_name": rows[0].get("full_name")},
            ip_address=ip_address,
        )
        return True, None
    except Exception as exc:
        logger.error("Failed deleting faculty %s: %s", faculty_id, exc)
        return False, "Unable to delete faculty account."
