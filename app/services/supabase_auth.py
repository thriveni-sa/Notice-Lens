"""
Supabase Authentication, Session Verification & RBAC Service for NoticeLens.

Handles:
- Student registration (defaulting strictly to 'student' role + 'pending' approval)
- Email or Student USN login via Supabase Auth
- Server-side JWT verification and transparent refresh-token rotation
- Role and approval_status resolution strictly from public.profiles
- Password reset, email verification OTPs, and baseline account seeding
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from supabase_auth.errors import AuthApiError
from app.services.supabase_client import (
    get_supabase_admin_client,
    get_supabase_anon_client,
    get_supabase_user_client,
    is_supabase_configured,
)
from app.utils.validators import ALLOWED_COLLEGE_NAME

logger = logging.getLogger(__name__)


def _parse_iso_datetime(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp string from Postgres/Supabase into a datetime."""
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


class SupabaseUserProxy:
    """
    Lightweight user object hydrated strictly from Postgres `public.profiles`.
    Matches the interface expected by existing NoticeLens templates and route guards.
    """

    ROLE_ADMIN = "admin"
    ROLE_FACULTY = "faculty"
    ROLE_STUDENT = "student"
    VALID_ROLES = {ROLE_ADMIN, ROLE_FACULTY, ROLE_STUDENT}

    APPROVAL_PENDING = "pending"
    APPROVAL_APPROVED = "approved"
    APPROVAL_REJECTED = "rejected"
    VALID_APPROVAL_STATUSES = {APPROVAL_PENDING, APPROVAL_APPROVED, APPROVAL_REJECTED}

    def __init__(self, profile: Dict[str, Any], access_token: Optional[str] = None):
        self.id: str = str(profile.get("id") or "")
        self.full_name: str = profile.get("full_name") or ""
        self.email: str = (profile.get("email") or "").lower()
        raw_role = str(profile.get("role") or self.ROLE_STUDENT).lower()
        self.role: str = raw_role if raw_role in self.VALID_ROLES else self.ROLE_STUDENT
        raw_approval = str(profile.get("approval_status") or self.APPROVAL_PENDING).lower()
        self.approval_status: str = (
            raw_approval if raw_approval in self.VALID_APPROVAL_STATUSES else self.APPROVAL_PENDING
        )
        self.is_active: bool = bool(profile.get("is_active", False))
        self.must_change_password: bool = bool(profile.get("must_change_password", False))
        self.student_id: Optional[str] = profile.get("student_id")
        self.institution_id: Optional[str] = (
            str(profile["institution_id"]) if profile.get("institution_id") else None
        )
        self.roster_id: Optional[str] = (
            str(profile["roster_id"]) if profile.get("roster_id") else None
        )
        self.college_name: Optional[str] = profile.get("college_name") or ALLOWED_COLLEGE_NAME
        self.department: Optional[str] = profile.get("department")
        self.academic_year: Optional[str] = profile.get("academic_year")
        self.phone: Optional[str] = profile.get("phone")
        self.designation: Optional[str] = profile.get("designation")
        self.avatar_path: Optional[str] = profile.get("avatar_path")
        self.section: Optional[str] = profile.get("section")
        self.current_semester: Optional[str] = profile.get("current_semester")

        raw_interests = profile.get("interests")
        if isinstance(raw_interests, list):
            self._interests_list: List[str] = [str(i).strip() for i in raw_interests if str(i).strip()]
        elif isinstance(raw_interests, str):
            self._interests_list = [i.strip() for i in raw_interests.split(",") if i.strip()]
        else:
            self._interests_list = []
        self.interests: str = ", ".join(self._interests_list)

        self.in_app_alerts_enabled: bool = bool(profile.get("in_app_alerts_enabled", True))
        self.email_notifications_enabled: bool = bool(profile.get("email_notifications_enabled", True))
        self.theme_preference: str = "dark" if str(profile.get("theme_preference") or "light").lower() == "dark" else "light"
        self.last_login_at: Optional[datetime] = _parse_iso_datetime(profile.get("last_login_at"))
        self.created_at: Optional[datetime] = _parse_iso_datetime(profile.get("created_at"))
        self._access_token: Optional[str] = access_token

    @property
    def avatar_filename(self) -> Optional[str]:
        """Compatibility alias for existing templates expecting avatar_filename."""
        return self.avatar_path

    @property
    def interest_list(self) -> List[str]:
        return list(self._interests_list)

    @property
    def is_admin(self) -> bool:
        return self.role == self.ROLE_ADMIN

    @property
    def is_faculty(self) -> bool:
        return self.role == self.ROLE_FACULTY

    @property
    def is_student(self) -> bool:
        return self.role == self.ROLE_STUDENT

    @property
    def unread_notification_count(self) -> int:
        """Count unread notifications in Supabase under the user's JWT."""
        if not self._access_token or not self.id:
            return 0
        try:
            client = get_supabase_user_client(self._access_token)
            resp = (
                client.table("notifications")
                .select("id", count="exact")
                .eq("user_id", self.id)
                .eq("is_read", False)
                .execute()
            )
            if getattr(resp, "count", None) is not None:
                return int(resp.count)
            return len(getattr(resp, "data", None) or [])
        except Exception:
            return 0

    def can_manage_notices(self) -> bool:
        return self.is_admin

    def can_modify_notice(self, notice: Any = None) -> bool:
        if self.is_admin:
            return True
        if self.is_faculty and notice is not None:
            return (
                str(getattr(notice, "uploaded_by", "")) == str(self.id)
                and str(getattr(notice, "approval_status", "approved")).lower() == "pending"
            )
        return False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "student_id": self.student_id,
            "institution_id": self.institution_id,
            "roster_id": self.roster_id,
            "college_name": self.college_name,
            "role": self.role,
            "department": self.department,
            "academic_year": self.academic_year,
            "phone": self.phone,
            "designation": self.designation,
            "avatar_filename": self.avatar_filename,
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
            "is_active": self.is_active,
            "approval_status": self.approval_status,
            "must_change_password": self.must_change_password,
            "section": self.section,
            "current_semester": self.current_semester,
            "interests": self.interest_list,
            "in_app_alerts_enabled": self.in_app_alerts_enabled,
            "email_notifications_enabled": self.email_notifications_enabled,
            "theme_preference": self.theme_preference,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


def log_activity(
    action: str,
    entity_type: str,
    actor_id: Optional[str] = None,
    actor_role: Optional[str] = None,
    entity_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> None:
    """Record an audit log entry in `public.activity_logs` without disrupting primary flow."""
    if not is_supabase_configured(require_service_role=True):
        return
    try:
        admin = get_supabase_admin_client()
        payload = {
            "actor_id": actor_id,
            "actor_role": actor_role,
            "action": action[:100],
            "entity_type": entity_type[:60],
            "entity_id": entity_id,
            "metadata": metadata or {},
            "ip_address": (ip_address or "")[:64] or None,
        }
        admin.table("activity_logs").insert(payload).execute()
    except Exception as exc:
        logger.debug("Activity log insert skipped (%s): %s", action, exc)


def _get_canonical_institution_admin() -> Optional[Dict[str, Any]]:
    """Resolve SJC Institute of Technology's canonical institution row from Postgres."""
    admin = get_supabase_admin_client()
    resp = (
        admin.table("institutions")
        .select("*")
        .ilike("name", ALLOWED_COLLEGE_NAME)
        .eq("is_active", True)
        .limit(1)
        .execute()
    )
    rows = getattr(resp, "data", None) or []
    return rows[0] if rows else None


def _verify_roster_and_institution(
    proxy: SupabaseUserProxy,
    access_token: Optional[str] = None,
) -> Tuple[bool, Optional[str]]:
    """
    Strictly enforce single-college membership (`institution_id`) and, for students,
    active enrollment in `public.student_roster`. Never trusts client-supplied metadata.
    """
    inst = _get_canonical_institution_admin()
    if not inst:
        return False, "Designated institution configuration is unavailable. Contact system administration."

    canonical_inst_id = str(inst["id"])
    if not proxy.institution_id or proxy.institution_id != canonical_inst_id:
        return (
            False,
            f"Access Denied: NoticeLens is restricted exclusively to authorized members of {ALLOWED_COLLEGE_NAME}.",
        )

    if proxy.is_admin or proxy.is_faculty:
        return True, None

    if not proxy.roster_id:
        return (
            False,
            f"Access Denied: No approved {ALLOWED_COLLEGE_NAME} student roster record is linked to this account.",
        )

    try:
        client = get_supabase_user_client(access_token) if access_token else get_supabase_admin_client()
        roster_resp = (
            client.table("student_roster")
            .select("id, institution_id, usn, email, status")
            .eq("id", proxy.roster_id)
            .limit(1)
            .execute()
        )
        rows = getattr(roster_resp, "data", None) or []
    except Exception as exc:
        logger.warning("Roster verification query failed for user %s: %s", proxy.id, exc)
        rows = []

    if not rows:
        return False, "Access Denied: Institutional student roster verification failed."

    roster_row = rows[0]
    if str(roster_row.get("institution_id") or "") != canonical_inst_id:
        return False, f"Access Denied: Your enrollment does not belong to {ALLOWED_COLLEGE_NAME}."

    r_status = str(roster_row.get("status") or "").lower()
    if r_status == "suspended":
        return False, "Your student account has been suspended by the administrator."
    if r_status != "enrolled":
        return False, "Your institutional enrollment is no longer active. Please contact the college administrator."

    if proxy.student_id and roster_row.get("usn"):
        if proxy.student_id.strip().upper() != str(roster_row["usn"]).strip().upper():
            return False, "Institutional USN mismatch detected. Please contact administration."

    return True, None


def _fetch_profile_by_id_admin(user_id: str) -> Optional[Dict[str, Any]]:
    admin = get_supabase_admin_client()
    resp = admin.table("profiles").select("*").eq("id", user_id).limit(1).execute()
    rows = getattr(resp, "data", None) or []
    return rows[0] if rows else None


def _resolve_login_email(identifier: str) -> Optional[str]:
    """Resolve an email address or Student ID/USN to an institutional email via service_role."""
    clean = (identifier or "").strip()
    if not clean:
        return None
    if "@" in clean:
        return clean.lower()

    inst = _get_canonical_institution_admin()
    admin = get_supabase_admin_client()
    query = admin.table("profiles").select("email").ilike("student_id", clean)
    if inst:
        query = query.eq("institution_id", str(inst["id"]))
    resp = query.limit(1).execute()
    rows = getattr(resp, "data", None) or []
    if rows:
        return str(rows[0].get("email") or "").lower() or None
    return None


def _check_duplicate_registration_fields(
    email: str,
    phone: Optional[str],
    student_id: Optional[str],
    roster_id: Optional[str] = None,
) -> Optional[str]:
    """Check profiles table for duplicate email, phone, student_id, or roster link prior to Auth signup."""
    admin = get_supabase_admin_client()
    if admin.table("profiles").select("id").ilike("email", email).limit(1).execute().data:
        return f"An account with email '{email}' already exists."
    if phone and admin.table("profiles").select("id").eq("phone", phone).limit(1).execute().data:
        return f"Phone number '{phone}' is already registered to another user."
    if student_id and admin.table("profiles").select("id").ilike("student_id", student_id).limit(1).execute().data:
        return f"Student ID/USN '{student_id}' is already registered."
    if roster_id and admin.table("profiles").select("id").eq("roster_id", roster_id).limit(1).execute().data:
        return f"Student ID/USN '{student_id or ''}' already has an active registration."
    return None


def register_student_account(
    cleaned: Dict[str, Any],
    email_redirect_to: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]], int]:
    """
    Register a student ONLY after verifying admin-maintained `student_roster` eligibility
    for SJC Institute of Technology. Never trusts client-supplied role or institution_id.
    Returns (success, error_message, profile_dict, http_status).
    """
    email = cleaned["email"].strip().lower()
    phone = cleaned.get("phone")
    raw_usn = (cleaned.get("student_id") or "").strip().upper()
    raw_college = (cleaned.get("college_name") or ALLOWED_COLLEGE_NAME).strip()

    if raw_college.lower() != ALLOWED_COLLEGE_NAME.lower():
        return (
            False,
            f"Registration rejected: NoticeLens is restricted exclusively to {ALLOWED_COLLEGE_NAME}.",
            None,
            403,
        )

    if not raw_usn:
        return (
            False,
            f"Valid college Register Number / USN enrolled by {ALLOWED_COLLEGE_NAME} is required to register.",
            None,
            400,
        )

    inst = _get_canonical_institution_admin()
    if not inst:
        return False, "Institution configuration is unavailable.", None, 500
    inst_id = str(inst["id"])

    admin = get_supabase_admin_client()
    roster_resp = (
        admin.table("student_roster")
        .select("*")
        .eq("institution_id", inst_id)
        .ilike("usn", raw_usn)
        .limit(1)
        .execute()
    )
    roster_rows = getattr(roster_resp, "data", None) or []
    if not roster_rows:
        log_activity(
            action="registration_rejected_unregistered_usn",
            entity_type="student_roster",
            metadata={"usn": raw_usn, "email": email},
            ip_address=ip_address,
        )
        return (
            False,
            f"Registration rejected: Register Number / USN '{raw_usn}' is not in the {ALLOWED_COLLEGE_NAME} student roster. Contact your administrator.",
            None,
            403,
        )

    roster = roster_rows[0]
    roster_status = str(roster.get("status") or "").lower()
    if roster_status == "suspended":
        return False, "Registration rejected: Your institutional enrollment is currently suspended.", None, 403
    if roster_status != "enrolled":
        return False, "Registration rejected: Your roster status is not eligible for registration.", None, 403

    roster_email = (roster.get("email") or "").strip().lower()
    if roster_email and roster_email != email:
        log_activity(
            action="registration_rejected_email_mismatch",
            entity_type="student_roster",
            entity_id=str(roster["id"]),
            metadata={"usn": raw_usn, "submitted_email": email},
            ip_address=ip_address,
        )
        return (
            False,
            "Registration rejected: The email address must match the email recorded by the college administrator for this USN.",
            None,
            403,
        )

    canonical_usn = str(roster["usn"]).strip().upper()
    dup_err = _check_duplicate_registration_fields(email, phone, canonical_usn, roster_id=str(roster["id"]))
    if dup_err:
        return False, dup_err, None, 409

    anon = get_supabase_anon_client()
    signup_payload: Dict[str, Any] = {
        "email": email,
        "password": cleaned["password"],
        "options": {
            "data": {
                "full_name": cleaned["full_name"],
                "phone": phone,
                "college_name": ALLOWED_COLLEGE_NAME,
            }
        },
    }
    if email_redirect_to:
        signup_payload["options"]["email_redirect_to"] = email_redirect_to

    try:
        auth_resp = anon.auth.sign_up(signup_payload)
    except AuthApiError as exc:
        msg = str(exc)
        low = msg.lower()
        if "already registered" in low or "already exists" in low:
            return False, f"An account with email '{email}' already exists.", None, 409
        if "rate limit" in low:
            return False, "Too many registration attempts. Please wait a moment and try again.", None, 429
        return False, msg or "Unable to complete registration.", None, 400
    except Exception as exc:
        logger.error("Supabase sign_up error for %s: %s", email, exc)
        return False, "Unable to complete registration due to an authentication service error.", None, 500

    auth_user = getattr(auth_resp, "user", None)
    if not auth_user or not getattr(auth_user, "id", None):
        return False, "Registration did not return a valid user account.", None, 400

    # Sync pending student profile bound server-side to canonical institution & verified roster row
    user_id = str(auth_user.id)
    profile_data = {
        "id": user_id,
        "full_name": cleaned["full_name"],
        "email": email,
        "role": SupabaseUserProxy.ROLE_STUDENT,
        "approval_status": SupabaseUserProxy.APPROVAL_PENDING,
        "is_active": False,
        "must_change_password": False,
        "phone": phone,
        "college_name": inst["name"],
        "institution_id": inst_id,
        "roster_id": str(roster["id"]),
        "department": cleaned.get("department") or roster.get("department"),
        "academic_year": cleaned.get("academic_year") or roster.get("academic_year"),
        "current_semester": roster.get("semester"),
        "section": roster.get("section"),
        "student_id": canonical_usn,
    }
    try:
        admin.table("profiles").upsert(profile_data, on_conflict="id").execute()
    except Exception as exc:
        logger.error("Failed syncing pending student profile %s: %s", user_id, exc)
        try:
            admin.auth.admin.delete_user(user_id)
        except Exception:
            pass
        return False, "Unable to complete registration profile setup. Please try again.", None, 500

    log_activity(
        action="student_registered",
        entity_type="profile",
        actor_id=user_id,
        actor_role="student",
        entity_id=user_id,
        metadata={"email": email, "usn": canonical_usn, "approval_status": "pending"},
        ip_address=ip_address,
    )
    return True, None, profile_data, 201


def authenticate_with_supabase(
    identifier: str,
    password: str,
    target_role: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Tuple[Optional[SupabaseUserProxy], Optional[str], Optional[str], Optional[str], int]:
    """
    Authenticate credentials via Supabase Auth and verify `profiles` role/approval state.
    Returns (user_proxy, access_token, refresh_token, error_message, http_status).
    """
    login_email = _resolve_login_email(identifier)
    if not login_email:
        log_activity(
            action="login_failed",
            entity_type="auth",
            metadata={"identifier": identifier, "reason": "unknown_identifier"},
            ip_address=ip_address,
        )
        return None, None, None, "Invalid email address or password. Please verify your credentials.", 401

    anon = get_supabase_anon_client()
    try:
        auth_resp = anon.auth.sign_in_with_password({"email": login_email, "password": password})
    except AuthApiError as exc:
        msg = str(exc)
        low = msg.lower()
        if "email not confirmed" in low:
            return (
                None,
                None,
                None,
                "Please verify your email address using the confirmation link sent to your inbox before signing in.",
                403,
            )
        log_activity(
            action="login_failed",
            entity_type="auth",
            metadata={"email": login_email, "reason": "invalid_credentials"},
            ip_address=ip_address,
        )
        return None, None, None, "Invalid email address or password. Please verify your credentials.", 401
    except Exception as exc:
        logger.error("Supabase login error for %s: %s", login_email, exc)
        return None, None, None, "Authentication service temporarily unavailable. Please try again.", 503

    session_obj = getattr(auth_resp, "session", None)
    auth_user = getattr(auth_resp, "user", None)
    access_token = getattr(session_obj, "access_token", None) if session_obj else None
    refresh_token = getattr(session_obj, "refresh_token", None) if session_obj else None
    user_id = str(getattr(auth_user, "id", "") or "")
    if not access_token or not user_id:
        return None, None, None, "Invalid email address or password. Please verify your credentials.", 401

    # Query user's own profile using the verified JWT (RLS enforced)
    try:
        user_client = get_supabase_user_client(access_token)
        prof_resp = user_client.table("profiles").select("*").eq("id", user_id).limit(1).execute()
        rows = getattr(prof_resp, "data", None) or []
        profile = rows[0] if rows else None
    except Exception as exc:
        logger.error("Failed loading profile via user JWT for %s: %s", user_id, exc)
        profile = None

    if not profile:
        sign_out_supabase(access_token)
        return None, None, None, "Your NoticeLens profile could not be found. Contact administration.", 403

    proxy = SupabaseUserProxy(profile, access_token=access_token)

    if target_role == "admin" and not proxy.is_admin:
        sign_out_supabase(access_token)
        return (
            None,
            None,
            None,
            "Access Denied: Administrative credentials are required to enter the Admin Command Center.",
            403,
        )

    if target_role == "faculty" and not proxy.is_faculty:
        sign_out_supabase(access_token)
        return (
            None,
            None,
            None,
            "Access Denied: Faculty credentials are required to enter the Faculty Dashboard.",
            403,
        )

    if proxy.approval_status == SupabaseUserProxy.APPROVAL_PENDING:
        sign_out_supabase(access_token)
        return (
            None,
            None,
            None,
            f"Your student registration is currently pending administrator approval from {ALLOWED_COLLEGE_NAME}.",
            403,
        )

    if proxy.approval_status == SupabaseUserProxy.APPROVAL_REJECTED:
        sign_out_supabase(access_token)
        return (
            None,
            None,
            None,
            "Your student registration request was not approved by the administrator. Please contact your institution administrator.",
            403,
        )

    if not proxy.is_active:
        sign_out_supabase(access_token)
        return None, None, None, "Your account is currently inactive. Please contact system administration.", 403

    roster_ok, roster_err = _verify_roster_and_institution(proxy, access_token=access_token)
    if not roster_ok:
        sign_out_supabase(access_token)
        log_activity(
            action="login_blocked_college_policy",
            entity_type="profile",
            actor_id=proxy.id,
            actor_role=proxy.role,
            entity_id=proxy.id,
            metadata={"email": proxy.email, "reason": roster_err},
            ip_address=ip_address,
        )
        return None, None, None, roster_err or "Institutional access denied.", 403

    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        user_client.table("profiles").update({"last_login_at": now_iso}).eq("id", user_id).execute()
        proxy.last_login_at = _parse_iso_datetime(now_iso)
    except Exception as exc:
        logger.debug("Could not update last_login_at for %s: %s", user_id, exc)

    log_activity(
        action="login_success",
        entity_type="profile",
        actor_id=proxy.id,
        actor_role=proxy.role,
        entity_id=proxy.id,
        metadata={"email": proxy.email},
        ip_address=ip_address,
    )
    return proxy, access_token, refresh_token, None, 200


def resolve_authenticated_profile(
    access_token: Optional[str],
    refresh_token: Optional[str] = None,
) -> Tuple[Optional[SupabaseUserProxy], Optional[str], Optional[str]]:
    """
    Verify Supabase access token server-side with `get_user(jwt)`.
    Refreshes via `refresh_token` if needed. Resolves role strictly from `public.profiles`.
    Returns (user_proxy_or_None, active_access_token, active_refresh_token).
    """
    token = (access_token or "").strip()
    ref_token = (refresh_token or "").strip() or None
    if not token and not ref_token:
        return None, None, None

    anon = get_supabase_anon_client()
    user_id: Optional[str] = None

    if token:
        try:
            user_resp = anon.auth.get_user(token)
            auth_user = getattr(user_resp, "user", None)
            if auth_user and getattr(auth_user, "id", None):
                user_id = str(auth_user.id)
        except Exception:
            user_id = None

    if not user_id and ref_token:
        try:
            ref_resp = anon.auth.refresh_session(ref_token)
            sess = getattr(ref_resp, "session", None)
            usr = getattr(ref_resp, "user", None)
            if sess and getattr(sess, "access_token", None) and usr and getattr(usr, "id", None):
                token = str(sess.access_token)
                ref_token = str(getattr(sess, "refresh_token", None) or ref_token)
                user_id = str(usr.id)
        except Exception:
            return None, None, None

    if not user_id or not token:
        return None, None, None

    try:
        user_client = get_supabase_user_client(token)
        prof_resp = user_client.table("profiles").select("*").eq("id", user_id).limit(1).execute()
        rows = getattr(prof_resp, "data", None) or []
        profile = rows[0] if rows else None
    except Exception as exc:
        logger.warning("Failed fetching authenticated profile %s: %s", user_id, exc)
        return None, None, None

    if not profile:
        return None, None, None

    proxy = SupabaseUserProxy(profile, access_token=token)
    if not proxy.is_active or proxy.approval_status != SupabaseUserProxy.APPROVAL_APPROVED:
        return None, None, None

    roster_ok, _ = _verify_roster_and_institution(proxy, access_token=token)
    if not roster_ok:
        return None, None, None

    return proxy, token, ref_token


def resolve_authorized_oauth_profile(
    verified_email: str,
    ip_address: Optional[str] = None,
) -> Tuple[Optional[SupabaseUserProxy], Optional[str], int]:
    """
    Map a verified Google OAuth email strictly to a pre-authorized `profiles` row.
    Never auto-creates unauthorized accounts or elevates roles.
    """
    clean_email = (verified_email or "").strip().lower()
    if not clean_email:
        return None, "Verified email is required.", 400

    admin = get_supabase_admin_client()
    resp = admin.table("profiles").select("*").ilike("email", clean_email).limit(1).execute()
    rows = getattr(resp, "data", None) or []
    if not rows:
        return (
            None,
            f"Access Denied: Google account '{clean_email}' is not authorized on NoticeLens. Contact your {ALLOWED_COLLEGE_NAME} administrator.",
            403,
        )

    profile = rows[0]
    proxy = SupabaseUserProxy(profile)
    if proxy.approval_status == SupabaseUserProxy.APPROVAL_PENDING:
        return None, "Your registration is pending administrator approval. Please wait until an administrator approves your account.", 403
    if proxy.approval_status == SupabaseUserProxy.APPROVAL_REJECTED:
        return None, "Your registration request was not approved by the administrator.", 403
    if not proxy.is_active:
        return None, "Your NoticeLens account is currently deactivated. Please contact your administrator.", 403

    roster_ok, roster_err = _verify_roster_and_institution(proxy)
    if not roster_ok:
        return None, roster_err or "Institutional access denied.", 403

    try:
        admin.table("profiles").update({"last_login_at": datetime.now(timezone.utc).isoformat()}).eq("id", proxy.id).execute()
    except Exception:
        pass

    log_activity(
        action="oauth_login_success",
        entity_type="profile",
        actor_id=proxy.id,
        actor_role=proxy.role,
        entity_id=proxy.id,
        metadata={"email": proxy.email, "provider": "google"},
        ip_address=ip_address,
    )
    return proxy, None, 200


def mint_supabase_session_for_email(email: str) -> Tuple[Optional[str], Optional[str]]:
    """Mint a verified Supabase Auth session for an already-verified OAuth user."""
    try:
        admin = get_supabase_admin_client()
        anon = get_supabase_anon_client()
        link_resp = admin.auth.admin.generate_link({"type": "magiclink", "email": email.strip().lower()})
        props = getattr(link_resp, "properties", None)
        hashed_token = getattr(props, "hashed_token", None) if props else None
        if not hashed_token:
            return None, None
        otp_resp = anon.auth.verify_otp({"token_hash": hashed_token, "type": "magiclink"})
        sess = getattr(otp_resp, "session", None)
        if not sess:
            return None, None
        return getattr(sess, "access_token", None), getattr(sess, "refresh_token", None)
    except Exception as exc:
        logger.error("Failed minting Supabase session for OAuth user %s: %s", email, exc)
        return None, None


def send_password_reset(email: str, redirect_to: Optional[str] = None) -> Tuple[bool, Optional[str]]:
    """Trigger Supabase Auth password reset email without exposing whether the account exists."""
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return False, "Please enter your email address."

    anon = get_supabase_anon_client()
    try:
        opts = {"redirect_to": redirect_to} if redirect_to else {}
        anon.auth.reset_password_for_email(clean_email, opts)
        log_activity(
            action="password_reset_requested",
            entity_type="auth",
            metadata={"email": clean_email},
        )
        return True, None
    except AuthApiError as exc:
        logger.warning("Password reset request error for %s: %s", clean_email, exc)
        if "rate limit" in str(exc).lower():
            return False, "Too many reset requests. Please wait a minute before trying again."
        return True, None
    except Exception as exc:
        logger.error("Unexpected password reset error for %s: %s", clean_email, exc)
        return False, "Unable to send password reset email right now."


def verify_otp_token(token_hash: str, otp_type: str) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """
    Exchange a Supabase email confirmation / recovery `token_hash` for an authenticated session.
    Returns (user_id, access_token, refresh_token, error_message).
    """
    if not token_hash or not otp_type:
        return None, None, None, "Invalid or incomplete verification link."

    anon = get_supabase_anon_client()
    try:
        resp = anon.auth.verify_otp({"token_hash": token_hash, "type": otp_type})
        user = getattr(resp, "user", None)
        sess = getattr(resp, "session", None)
        uid = str(getattr(user, "id", "") or "") or None
        acc = getattr(sess, "access_token", None) if sess else None
        ref = getattr(sess, "refresh_token", None) if sess else None
        return uid, acc, ref, None
    except AuthApiError as exc:
        return None, None, None, str(exc) or "Verification link is invalid or has expired."
    except Exception as exc:
        logger.error("OTP verification failed: %s", exc)
        return None, None, None, "Unable to verify link."


def verify_user_password(email: str, candidate_password: str) -> bool:
    """Verify current password by attempting a stateless Supabase sign-in."""
    if not email or not candidate_password:
        return False
    try:
        anon = get_supabase_anon_client()
        resp = anon.auth.sign_in_with_password({"email": email.strip().lower(), "password": candidate_password})
        return bool(getattr(resp, "user", None))
    except Exception:
        return False


def update_authenticated_password(
    user_id: str,
    new_password: str,
    clear_must_change: bool = True,
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str]]:
    """Update a verified user's password in Supabase Auth and optionally clear must_change_password."""
    try:
        admin = get_supabase_admin_client()
        admin.auth.admin.update_user_by_id(user_id, {"password": new_password})
        if clear_must_change:
            admin.table("profiles").update({"must_change_password": False}).eq("id", user_id).execute()
        log_activity(
            action="password_updated",
            entity_type="profile",
            actor_id=user_id,
            entity_id=user_id,
            ip_address=ip_address,
        )
        return True, None
    except AuthApiError as exc:
        return False, str(exc) or "Unable to update password."
    except Exception as exc:
        logger.error("Password update failed for %s: %s", user_id, exc)
        return False, "Unable to update password right now."


def sign_out_supabase(access_token: Optional[str]) -> None:
    """Revoke a Supabase session JWT server-side when present."""
    token = (access_token or "").strip()
    if not token:
        return
    try:
        if is_supabase_configured(require_service_role=True):
            admin = get_supabase_admin_client()
            admin.auth.admin.sign_out(token)
        else:
            user_client = get_supabase_user_client(token)
            user_client.auth.sign_out()
    except Exception as exc:
        logger.debug("Supabase sign_out ignored: %s", exc)


def seed_supabase_baseline_accounts() -> Dict[str, str]:
    """
    Idempotently provision default Admin and Student demo accounts in Supabase Auth + `profiles`.
    Returns mapping of email -> user UUID.
    """
    import os

    admin = get_supabase_admin_client()
    existing_users = admin.auth.admin.list_users()
    by_email: Dict[str, str] = {
        str(getattr(u, "email", "") or "").lower(): str(getattr(u, "id", ""))
        for u in existing_users
        if getattr(u, "email", None)
    }

    baseline_accounts = [
        {
            "email": os.getenv("ADMIN_EMAIL", "admin@college.edu").strip().lower(),
            "password": os.getenv("ADMIN_PASSWORD", "AdminPassword123!"),
            "full_name": "College Administrator",
            "role": SupabaseUserProxy.ROLE_ADMIN,
            "department": "Academic Affairs",
            "academic_year": None,
            "student_id": None,
            "phone": "+91 9800000001",
            "designation": "System Administrator",
        },
        {
            "email": os.getenv("STUDENT_EMAIL", "student@college.edu").strip().lower(),
            "password": os.getenv("STUDENT_PASSWORD", "StudentPassword123!"),
            "full_name": "Sharanya",
            "role": SupabaseUserProxy.ROLE_STUDENT,
            "department": "Computer Science",
            "academic_year": "3rd Year",
            "student_id": "1SJ22CS001",
            "phone": "+91 9800000002",
            "designation": None,
        },
    ]

    inst = _get_canonical_institution_admin()
    inst_id = str(inst["id"]) if inst else None

    result: Dict[str, str] = {}
    admin_uid: Optional[str] = None
    for acct in baseline_accounts:
        email = acct["email"]
        uid = by_email.get(email)
        if not uid:
            created = admin.auth.admin.create_user(
                {
                    "email": email,
                    "password": acct["password"],
                    "email_confirm": True,
                    "user_metadata": {
                        "full_name": acct["full_name"],
                        "college_name": ALLOWED_COLLEGE_NAME,
                    },
                }
            )
            uid = str(created.user.id)

        if acct["role"] == SupabaseUserProxy.ROLE_ADMIN and not admin_uid:
            admin_uid = uid

        roster_id: Optional[str] = None
        if acct["role"] == SupabaseUserProxy.ROLE_STUDENT and inst_id and acct.get("student_id"):
            usn = acct["student_id"].strip().upper()
            existing_r = (
                admin.table("student_roster")
                .select("id")
                .eq("institution_id", inst_id)
                .ilike("usn", usn)
                .limit(1)
                .execute()
                .data
            )
            if existing_r:
                roster_id = str(existing_r[0]["id"])
                admin.table("student_roster").update({"status": "enrolled", "email": email}).eq("id", roster_id).execute()
            else:
                r_ins = admin.table("student_roster").insert(
                    {
                        "institution_id": inst_id,
                        "usn": usn,
                        "full_name": acct["full_name"],
                        "email": email,
                        "phone": acct["phone"],
                        "department": acct["department"],
                        "academic_year": acct["academic_year"],
                        "status": "enrolled",
                        "enrolled_by": admin_uid,
                    }
                ).execute().data
                if r_ins:
                    roster_id = str(r_ins[0]["id"])

        admin.table("profiles").upsert(
            {
                "id": uid,
                "full_name": acct["full_name"],
                "email": email,
                "role": acct["role"],
                "approval_status": SupabaseUserProxy.APPROVAL_APPROVED,
                "is_active": True,
                "must_change_password": False,
                "student_id": acct["student_id"],
                "college_name": ALLOWED_COLLEGE_NAME,
                "institution_id": inst_id,
                "roster_id": roster_id,
                "department": acct["department"],
                "academic_year": acct["academic_year"],
                "phone": acct["phone"],
                "designation": acct["designation"],
            },
            on_conflict="id",
        ).execute()
        result[email] = uid

    return result
