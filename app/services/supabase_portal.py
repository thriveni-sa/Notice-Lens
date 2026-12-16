"""
Supabase Student Portal, Bookmarks, Reminders, Notifications & Profile Service.

All student/user operations execute via `get_supabase_user_client(access_token)` so
PostgreSQL and Storage Row Level Security (RLS) enforce ownership, institutional
membership, and active roster approval at the database layer.
"""
import logging
import mimetypes
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.supabase_auth import _parse_iso_datetime
from app.services.supabase_client import (
    get_supabase_admin_client,
    get_supabase_settings,
    get_supabase_user_client,
)
from app.services.supabase_notices import CategoryProxy, NoticeProxy, log_user_activity

logger = logging.getLogger(__name__)


def _naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _to_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


class SavedNoticeProxy:
    """Lightweight bookmark object compatible with existing Student templates."""

    def __init__(self, row: Dict[str, Any]):
        self.id: str = str(row.get("id") or "")
        self.user_id: str = str(row.get("user_id") or "")
        self.notice_id: str = str(row.get("notice_id") or "")
        self.saved_at: Optional[datetime] = _naive_utc(_parse_iso_datetime(row.get("saved_at")))
        notice_row = row.get("notice")
        self.notice: Optional[NoticeProxy] = NoticeProxy(notice_row) if isinstance(notice_row, dict) else None


class ReminderProxy:
    """Lightweight reminder object matching SQLAlchemy ReminderSetting properties & serialization."""

    TYPE_IN_APP = "in_app"
    TYPE_EMAIL = "email"
    VALID_TYPES = {TYPE_IN_APP, TYPE_EMAIL}

    def __init__(self, row: Dict[str, Any]):
        self.id: str = str(row.get("id") or "")
        self.user_id: str = str(row.get("user_id") or "")
        self.notice_id: str = str(row.get("notice_id") or "")
        self.reminder_date: Optional[datetime] = _naive_utc(_parse_iso_datetime(row.get("reminder_date")))
        self.reminder_type: str = str(row.get("reminder_type") or self.TYPE_IN_APP)
        self.is_enabled: bool = bool(row.get("is_enabled", True))
        self.last_notified_at: Optional[datetime] = _naive_utc(_parse_iso_datetime(row.get("last_notified_at")))
        self.created_at: Optional[datetime] = _naive_utc(_parse_iso_datetime(row.get("created_at")))
        notice_row = row.get("notice")
        self.notice: Optional[NoticeProxy] = NoticeProxy(notice_row) if isinstance(notice_row, dict) else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "notice_id": self.notice_id,
            "reminder_date": self.reminder_date.isoformat() if self.reminder_date else None,
            "reminder_type": self.reminder_type,
            "is_enabled": self.is_enabled,
            "last_notified_at": self.last_notified_at.isoformat() if self.last_notified_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class NotificationProxy:
    """Lightweight notification object matching SQLAlchemy Notification interface."""

    TYPE_DEADLINE = "deadline"
    TYPE_NEW_NOTICE = "new_notice"
    TYPE_REMINDER = "reminder"
    TYPE_NOTICE_PUBLISHED = "notice_published"
    TYPE_IMPORTANT_NOTICE = "important_notice"
    TYPE_NOTICE_UPDATED = "notice_updated"
    TYPE_ADMIN_ANNOUNCEMENT = "admin_announcement"

    def __init__(self, row: Dict[str, Any]):
        self.id: str = str(row.get("id") or "")
        self.user_id: str = str(row.get("user_id") or "")
        self.notice_id: Optional[str] = str(row["notice_id"]) if row.get("notice_id") else None
        self.institution_id: Optional[str] = str(row["institution_id"]) if row.get("institution_id") else None
        self.title: str = row.get("title") or ""
        self.message: str = row.get("message") or ""
        self.notification_type: str = row.get("notification_type") or self.TYPE_DEADLINE
        self.is_read: bool = bool(row.get("is_read", False))
        self.created_at: Optional[datetime] = _naive_utc(_parse_iso_datetime(row.get("created_at")))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "notice_id": self.notice_id,
            "title": self.title,
            "message": self.message,
            "notification_type": self.notification_type,
            "is_read": self.is_read,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


# ---------------------------------------------------------------------------
# Bookmarks (`public.saved_notices`)
# ---------------------------------------------------------------------------

def get_saved_notice_ids(access_token: Optional[str], user_id: str) -> Set[str]:
    if not access_token or not user_id:
        return set()
    try:
        client = get_supabase_user_client(access_token)
        rows = client.table("saved_notices").select("notice_id").eq("user_id", str(user_id)).execute().data or []
        return {str(r["notice_id"]) for r in rows if r.get("notice_id")}
    except Exception as exc:
        logger.debug("Failed loading saved_notice_ids for %s: %s", user_id, exc)
        return set()


def list_saved_notices(
    access_token: Optional[str],
    user_id: str,
    published_only: bool = True,
) -> List[SavedNoticeProxy]:
    if not access_token or not user_id:
        return []
    try:
        client = get_supabase_user_client(access_token)
        rows = (
            client.table("saved_notices")
            .select("*, notice:notices(*, category:categories(*), documents:notice_documents(*))")
            .eq("user_id", str(user_id))
            .order("saved_at", desc=True)
            .execute()
            .data
            or []
        )
        items = [SavedNoticeProxy(r) for r in rows if isinstance(r.get("notice"), dict)]
        if published_only:
            items = [i for i in items if i.notice and i.notice.status == NoticeProxy.STATUS_PUBLISHED]
        return items
    except Exception as exc:
        logger.warning("Failed listing saved_notices for %s: %s", user_id, exc)
        return []


def toggle_saved_notice(
    access_token: str,
    user_id: str,
    notice_id: str,
    ip_address: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[bool], int]:
    """
    Toggle bookmark for a published institutional notice under user JWT RLS.
    Returns (success, error_message, saved_state, http_status).
    """
    if not access_token or not user_id or not notice_id:
        return False, "Invalid request.", None, 400

    client = get_supabase_user_client(access_token)
    n_rows = (
        client.table("notices")
        .select("id, status, institution_id")
        .eq("id", str(notice_id))
        .limit(1)
        .execute()
        .data
        or []
    )
    if not n_rows or n_rows[0].get("status") != NoticeProxy.STATUS_PUBLISHED:
        return False, "Notice not found", None, 404

    existing = (
        client.table("saved_notices")
        .select("id")
        .eq("user_id", str(user_id))
        .eq("notice_id", str(notice_id))
        .limit(1)
        .execute()
        .data
        or []
    )
    if existing:
        client.table("saved_notices").delete().eq("id", str(existing[0]["id"])).eq("user_id", str(user_id)).execute()
        log_user_activity(
            access_token,
            user_id,
            "student",
            "bookmark_removed",
            "notice",
            str(notice_id),
            ip_address=ip_address,
        )
        return True, None, False, 200

    try:
        client.table("saved_notices").insert(
            {"user_id": str(user_id), "notice_id": str(notice_id)}
        ).execute()
    except Exception as exc:
        if "duplicate" in str(exc).lower() or "23505" in str(exc):
            return True, None, True, 200
        logger.warning("Bookmark insert failed for user %s notice %s: %s", user_id, notice_id, exc)
        return False, "Could not bookmark notice.", None, 403

    log_user_activity(
        access_token,
        user_id,
        "student",
        "bookmark_added",
        "notice",
        str(notice_id),
        ip_address=ip_address,
    )
    return True, None, True, 200


# ---------------------------------------------------------------------------
# Reminders (`public.reminder_settings`)
# ---------------------------------------------------------------------------

def list_student_reminders(
    access_token: Optional[str],
    user_id: str,
    enabled_only: bool = False,
    published_only: bool = True,
) -> List[ReminderProxy]:
    if not access_token or not user_id:
        return []
    try:
        client = get_supabase_user_client(access_token)
        query = (
            client.table("reminder_settings")
            .select("*, notice:notices(*, category:categories(*))")
            .eq("user_id", str(user_id))
        )
        if enabled_only:
            query = query.eq("is_enabled", True)
        rows = query.order("reminder_date", desc=False).execute().data or []
        items = [ReminderProxy(r) for r in rows if isinstance(r.get("notice"), dict)]
        if published_only:
            items = [i for i in items if i.notice and i.notice.status == NoticeProxy.STATUS_PUBLISHED]
        return items
    except Exception as exc:
        logger.warning("Failed listing reminder_settings for %s: %s", user_id, exc)
        return []


def create_or_update_reminder(
    access_token: str,
    user_id: str,
    notice_id: str,
    reminder_date: datetime,
    reminder_type: str = ReminderProxy.TYPE_IN_APP,
    is_enabled: bool = True,
) -> ReminderProxy:
    """Create or update a reminder setting in Supabase under user JWT RLS."""
    client = get_supabase_user_client(access_token)
    n_rows = (
        client.table("notices")
        .select("*, category:categories(*)")
        .eq("id", str(notice_id))
        .limit(1)
        .execute()
        .data
        or []
    )
    if not n_rows:
        raise ValueError("Notice does not exist or access is restricted.")
    notice = NoticeProxy(n_rows[0])
    if notice.status != NoticeProxy.STATUS_PUBLISHED:
        raise ValueError("Cannot schedule reminders for unpublished or draft notices.")
    if not notice.deadline and not notice.event_date:
        raise ValueError("Notice does not have a verified deadline or event date for reminder scheduling.")

    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    rem_naive = _naive_utc(reminder_date)
    if rem_naive is None or rem_naive < now_naive:
        raise ValueError("Cannot schedule a reminder in the past.")

    rtype = reminder_type if reminder_type in ReminderProxy.VALID_TYPES else ReminderProxy.TYPE_IN_APP

    existing = (
        client.table("reminder_settings")
        .select("id")
        .eq("user_id", str(user_id))
        .eq("notice_id", str(notice_id))
        .limit(1)
        .execute()
        .data
        or []
    )
    payload = {
        "reminder_date": _to_iso_utc(rem_naive),
        "reminder_type": rtype,
        "is_enabled": bool(is_enabled),
        "last_notified_at": None,
    }
    if existing:
        rows = (
            client.table("reminder_settings")
            .update(payload)
            .eq("id", str(existing[0]["id"]))
            .eq("user_id", str(user_id))
            .execute()
            .data
            or []
        )
    else:
        payload.update({"user_id": str(user_id), "notice_id": str(notice_id)})
        rows = client.table("reminder_settings").insert(payload).execute().data or []

    if not rows:
        raise RuntimeError("Failed saving reminder setting.")
    row = dict(rows[0])
    row["notice"] = n_rows[0]
    return ReminderProxy(row)


def toggle_reminder(access_token: str, reminder_id: str, user_id: str) -> Optional[ReminderProxy]:
    client = get_supabase_user_client(access_token)
    rows = (
        client.table("reminder_settings")
        .select("*")
        .eq("id", str(reminder_id))
        .eq("user_id", str(user_id))
        .limit(1)
        .execute()
        .data
        or []
    )
    if not rows:
        return None
    new_enabled = not bool(rows[0].get("is_enabled", True))
    upd = (
        client.table("reminder_settings")
        .update({"is_enabled": new_enabled})
        .eq("id", str(reminder_id))
        .eq("user_id", str(user_id))
        .execute()
        .data
        or []
    )
    return ReminderProxy(upd[0]) if upd else None


def edit_reminder(
    access_token: str,
    reminder_id: str,
    user_id: str,
    new_dt: datetime,
    reminder_type: str,
) -> Optional[ReminderProxy]:
    client = get_supabase_user_client(access_token)
    rows = (
        client.table("reminder_settings")
        .select("*")
        .eq("id", str(reminder_id))
        .eq("user_id", str(user_id))
        .limit(1)
        .execute()
        .data
        or []
    )
    if not rows:
        return None
    rtype = reminder_type if reminder_type in ReminderProxy.VALID_TYPES else ReminderProxy.TYPE_IN_APP
    upd = (
        client.table("reminder_settings")
        .update(
            {
                "reminder_date": _to_iso_utc(_naive_utc(new_dt)),
                "reminder_type": rtype,
                "is_enabled": True,
                "last_notified_at": None,
            }
        )
        .eq("id", str(reminder_id))
        .eq("user_id", str(user_id))
        .execute()
        .data
        or []
    )
    return ReminderProxy(upd[0]) if upd else None


def delete_reminder(access_token: str, reminder_id: str, user_id: str) -> bool:
    client = get_supabase_user_client(access_token)
    resp = (
        client.table("reminder_settings")
        .delete()
        .eq("id", str(reminder_id))
        .eq("user_id", str(user_id))
        .execute()
    )
    return bool(getattr(resp, "data", None))


# ---------------------------------------------------------------------------
# Notifications & Idempotent Due-Reminder Dispatch (`public.notifications`)
# ---------------------------------------------------------------------------

def create_in_app_notification(
    access_token: str,
    user_id: str,
    title: str,
    message: str,
    notice_id: Optional[str] = None,
    notification_type: str = NotificationProxy.TYPE_DEADLINE,
    institution_id: Optional[str] = None,
) -> Optional[NotificationProxy]:
    """
    Create an in-app notification with 24-hour deduplication for the same
    (user_id, notice_id, notification_type, title).
    """
    if not access_token or not user_id:
        return None
    client = get_supabase_user_client(access_token)
    since_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()

    try:
        dup_q = (
            client.table("notifications")
            .select("*")
            .eq("user_id", str(user_id))
            .eq("notification_type", notification_type)
            .gte("created_at", since_24h)
        )
        if notice_id:
            dup_q = dup_q.eq("notice_id", str(notice_id))
        else:
            dup_q = dup_q.eq("title", title)
        existing = dup_q.limit(1).execute().data or []
        if existing:
            return NotificationProxy(existing[0])

        payload: Dict[str, Any] = {
            "user_id": str(user_id),
            "notice_id": str(notice_id) if notice_id else None,
            "title": title[:255],
            "message": message,
            "notification_type": notification_type,
            "is_read": False,
        }
        if institution_id:
            payload["institution_id"] = str(institution_id)

        rows = client.table("notifications").insert(payload).execute().data or []
        return NotificationProxy(rows[0]) if rows else None
    except Exception as exc:
        logger.warning("Failed creating notification for user %s: %s", user_id, exc)
        return None


def generate_due_reminders_and_alerts(
    access_token: str,
    user_id: str,
    institution_id: Optional[str] = None,
    user_email: Optional[str] = None,
    user_name: Optional[str] = None,
    in_app_enabled: bool = True,
    email_enabled: bool = True,
    now: Optional[datetime] = None,
) -> List[NotificationProxy]:
    """
    Idempotently evaluate due reminders (`is_enabled=True AND reminder_date <= now`) and
    approaching 48h bookmarked notice deadlines, atomically flipping fired reminders before
    emitting deduplicated notifications.
    """
    if not access_token or not user_id:
        return []

    now_utc = (now.replace(tzinfo=timezone.utc) if now and now.tzinfo is None else now) or datetime.now(timezone.utc)
    now_naive = now_utc.astimezone(timezone.utc).replace(tzinfo=None)
    now_iso = now_utc.isoformat()

    client = get_supabase_user_client(access_token)
    created: List[NotificationProxy] = []

    try:
        due_rows = (
            client.table("reminder_settings")
            .select("*, notice:notices(*)")
            .eq("user_id", str(user_id))
            .eq("is_enabled", True)
            .lte("reminder_date", now_iso)
            .execute()
            .data
            or []
        )
    except Exception as exc:
        logger.debug("Due reminder query failed for %s: %s", user_id, exc)
        due_rows = []

    for row in due_rows:
        notice_row = row.get("notice")
        if not isinstance(notice_row, dict):
            continue
        notice = NoticeProxy(notice_row)
        if notice.status != NoticeProxy.STATUS_PUBLISHED:
            continue

        # Atomic conditional claim prevents concurrent duplicate firing
        claimed = (
            client.table("reminder_settings")
            .update({"is_enabled": False, "last_notified_at": now_iso})
            .eq("id", str(row["id"]))
            .eq("user_id", str(user_id))
            .eq("is_enabled", True)
            .execute()
            .data
            or []
        )
        if not claimed:
            continue

        deadline_str = notice.deadline.strftime("%b %d, %Y") if notice.deadline else "Upcoming"
        title = f"Reminder: {notice.title}"
        msg = f"Submission deadline or event is approaching on {deadline_str}. Venue: {notice.venue or 'Campus'}."

        if in_app_enabled:
            notif = create_in_app_notification(
                access_token=access_token,
                user_id=user_id,
                title=title,
                message=msg,
                notice_id=notice.id,
                notification_type=NotificationProxy.TYPE_REMINDER,
                institution_id=institution_id or notice.institution_id,
            )
            if notif:
                created.append(notif)

        if row.get("reminder_type") == ReminderProxy.TYPE_EMAIL and email_enabled and user_email:
            try:
                from app.services.email_service import send_deadline_email
                send_deadline_email(
                    recipient_email=user_email,
                    recipient_name=user_name or "Student",
                    notice_title=notice.title,
                    deadline_str=deadline_str,
                    notice_id=notice.id,
                    venue=notice.venue,
                )
            except Exception:
                pass

    # 2. Approaching deadline alerts for bookmarked notices within 48h
    if in_app_enabled:
        urgent_cutoff = now_naive + timedelta(days=2)
        for item in list_saved_notices(access_token, user_id, published_only=True):
            n = item.notice
            if not n or not n.deadline:
                continue
            dl = _naive_utc(n.deadline)
            if not dl or not (now_naive <= dl <= urgent_cutoff):
                continue
            hours_left = max(1, int((dl - now_naive).total_seconds() // 3600))
            time_str = f"in {hours_left} hours" if hours_left < 24 else "tomorrow"
            notif = create_in_app_notification(
                access_token=access_token,
                user_id=user_id,
                title=f"Urgent Deadline: {n.title}",
                message=f"Your bookmarked notice is due {time_str} ({dl.strftime('%b %d, %Y')}).",
                notice_id=n.id,
                notification_type=NotificationProxy.TYPE_DEADLINE,
                institution_id=institution_id or n.institution_id,
            )
            if notif and all(c.id != notif.id for c in created):
                created.append(notif)

    return created


def notify_college_students_on_notice(
    admin_access_token: str,
    notice: NoticeProxy,
    notification_type: str = NotificationProxy.TYPE_NOTICE_PUBLISHED,
) -> int:
    """
    Dispatch persistent institutional notifications to active, approved college students
    when an admin publishes or updates an important notice.
    """
    if not admin_access_token or not notice or notice.status != NoticeProxy.STATUS_PUBLISHED:
        return 0
    inst_id = notice.institution_id
    if not inst_id:
        return 0

    try:
        admin_client = get_supabase_user_client(admin_access_token)
        students = (
            admin_client.table("profiles")
            .select("id, in_app_alerts_enabled")
            .eq("institution_id", str(inst_id))
            .eq("role", "student")
            .eq("approval_status", "approved")
            .eq("is_active", True)
            .execute()
            .data
            or []
        )
    except Exception as exc:
        logger.debug("Skipping notice broadcast notifications: %s", exc)
        return 0

    cat_name = notice.category.category_name if notice.category else "Campus Circular"
    prefix = "Important Notice" if notification_type == NotificationProxy.TYPE_IMPORTANT_NOTICE else "New Notice"
    title = f"{prefix}: {notice.title}"
    dl_txt = f" Deadline: {notice.deadline.strftime('%b %d, %Y')}." if notice.deadline else ""
    msg = f"[{cat_name}] {notice.title} has been published for {notice.department or 'all departments'}.{dl_txt}"

    sent = 0
    for stu in students:
        if stu.get("in_app_alerts_enabled") is False:
            continue
        res = create_in_app_notification(
            access_token=admin_access_token,
            user_id=str(stu["id"]),
            title=title,
            message=msg,
            notice_id=notice.id,
            notification_type=notification_type,
            institution_id=inst_id,
        )
        if res:
            sent += 1
    return sent


def list_notifications(
    access_token: Optional[str],
    user_id: str,
    unread_only: bool = False,
    limit: int = 20,
) -> List[NotificationProxy]:
    if not access_token or not user_id:
        return []
    try:
        client = get_supabase_user_client(access_token)
        query = client.table("notifications").select("*").eq("user_id", str(user_id))
        if unread_only:
            query = query.eq("is_read", False)
        rows = query.order("created_at", desc=True).limit(limit).execute().data or []
        return [NotificationProxy(r) for r in rows]
    except Exception as exc:
        logger.warning("Failed listing notifications for %s: %s", user_id, exc)
        return []


def count_unread_notifications(access_token: Optional[str], user_id: str) -> int:
    if not access_token or not user_id:
        return 0
    try:
        client = get_supabase_user_client(access_token)
        resp = (
            client.table("notifications")
            .select("id", count="exact")
            .eq("user_id", str(user_id))
            .eq("is_read", False)
            .execute()
        )
        if getattr(resp, "count", None) is not None:
            return int(resp.count)
        return len(getattr(resp, "data", None) or [])
    except Exception:
        return 0


def mark_notification_as_read(access_token: str, notification_id: str, user_id: str) -> bool:
    client = get_supabase_user_client(access_token)
    resp = (
        client.table("notifications")
        .update({"is_read": True})
        .eq("id", str(notification_id))
        .eq("user_id", str(user_id))
        .execute()
    )
    return bool(getattr(resp, "data", None))


def mark_all_notifications_as_read(access_token: str, user_id: str) -> int:
    client = get_supabase_user_client(access_token)
    resp = (
        client.table("notifications")
        .update({"is_read": True})
        .eq("user_id", str(user_id))
        .eq("is_read", False)
        .execute()
    )
    return len(getattr(resp, "data", None) or [])


# ---------------------------------------------------------------------------
# Profiles, Interests, Preferences & Private Storage Avatars
# ---------------------------------------------------------------------------

def update_student_profile_sb(
    access_token: str,
    user_id: str,
    full_name: str,
    department: str,
    academic_year: str,
    phone: Optional[str],
    section: Optional[str],
    current_semester: Optional[str],
) -> Tuple[bool, Optional[str]]:
    """
    Update ONLY permitted student profile fields via user JWT RLS.
    Protected fields (`role`, `institution_id`, `roster_id`, `student_id`, `email`, `approval_status`, `is_active`)
    are intentionally excluded and blocked by Postgres trigger.
    """
    try:
        client = get_supabase_user_client(access_token)
        client.table("profiles").update(
            {
                "full_name": full_name,
                "department": department,
                "academic_year": academic_year,
                "phone": phone,
                "section": section,
                "current_semester": current_semester,
            }
        ).eq("id", str(user_id)).execute()
        return True, None
    except Exception as exc:
        logger.error("Student profile update failed for %s: %s", user_id, exc)
        return False, "Unable to update profile due to a database error."


def update_student_interests_sb(access_token: str, user_id: str, interest_list: List[str]) -> bool:
    try:
        client = get_supabase_user_client(access_token)
        cleaned = [str(i).strip() for i in interest_list if str(i).strip()]
        client.table("profiles").update({"interests": cleaned}).eq("id", str(user_id)).execute()
        return True
    except Exception as exc:
        logger.warning("Failed updating student interests for %s: %s", user_id, exc)
        return False


def update_user_preferences_sb(
    access_token: str,
    user_id: str,
    in_app_enabled: Optional[bool] = None,
    email_enabled: Optional[bool] = None,
    theme_preference: Optional[str] = None,
) -> Tuple[bool, Optional[str]]:
    payload: Dict[str, Any] = {}
    if in_app_enabled is not None:
        payload["in_app_alerts_enabled"] = bool(in_app_enabled)
    if email_enabled is not None:
        payload["email_notifications_enabled"] = bool(email_enabled)
    if theme_preference is not None:
        payload["theme_preference"] = "dark" if str(theme_preference).lower() == "dark" else "light"
    if not payload:
        return True, None
    try:
        client = get_supabase_user_client(access_token)
        client.table("profiles").update(payload).eq("id", str(user_id)).execute()
        return True, None
    except Exception as exc:
        logger.error("Preferences update failed for %s: %s", user_id, exc)
        return False, "Unable to save settings due to a database error."


def upload_avatar_to_storage(
    access_token: str,
    user_id: str,
    avatar_bytes: bytes,
    ext: str,
    mime_type: str,
    old_avatar_path: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Upload validated avatar bytes under `avatars/<uid>/<uuid>.<ext>` in private Storage."""
    _, _, _, bucket = get_supabase_settings()
    object_path = f"avatars/{user_id}/{uuid.uuid4().hex}.{ext}"
    client = get_supabase_user_client(access_token)
    try:
        client.storage.from_(bucket).upload(
            path=object_path,
            file=avatar_bytes,
            file_options={"content-type": mime_type, "upsert": "false"},
        )
        if old_avatar_path and old_avatar_path.startswith(f"avatars/{user_id}/"):
            try:
                client.storage.from_(bucket).remove([old_avatar_path])
            except Exception:
                pass
        return object_path, None
    except Exception as exc:
        logger.error("Avatar upload to storage failed for %s: %s", user_id, exc)
        return None, "Unable to upload avatar image."


def remove_avatar_from_storage(access_token: str, user_id: str, avatar_path: Optional[str]) -> None:
    if not avatar_path or not avatar_path.startswith(f"avatars/{user_id}/"):
        return
    _, _, _, bucket = get_supabase_settings()
    try:
        get_supabase_user_client(access_token).storage.from_(bucket).remove([avatar_path])
    except Exception:
        pass


def download_avatar_from_storage(
    access_token: str,
    avatar_path: str,
) -> Tuple[Optional[bytes], Optional[str]]:
    """Download private avatar bytes using the authenticated user's JWT (or admin if needed)."""
    clean_rel = (avatar_path or "").strip().lstrip("/")
    if not clean_rel or ".." in clean_rel or not clean_rel.startswith("avatars/"):
        return None, None
    _, _, _, bucket = get_supabase_settings()
    try:
        client = get_supabase_user_client(access_token)
        data = client.storage.from_(bucket).download(clean_rel)
        mime, _ = mimetypes.guess_type(clean_rel)
        return data, (mime or "image/png")
    except Exception:
        return None, None


def update_admin_profile_sb(
    access_token: str,
    admin_id: str,
    payload: Dict[str, Any],
) -> Tuple[bool, Optional[str]]:
    try:
        client = get_supabase_user_client(access_token)
        admin_client = get_supabase_admin_client()
        if "email" in payload:
            admin_client.auth.admin.update_user_by_id(str(admin_id), {"email": payload["email"], "email_confirm": True})
        client.table("profiles").update(payload).eq("id", str(admin_id)).execute()
        return True, None
    except Exception as exc:
        logger.error("Admin profile update failed for %s: %s", admin_id, exc)
        return False, "Unable to update administrator profile due to a database error."
