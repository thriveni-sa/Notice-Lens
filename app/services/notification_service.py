"""
Notification and Reminder Service for NoticeLens.
Handles in-app notification dispatching, proactive deadline alerts,
reminder preference management, duplicate elimination, and read states.
"""
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any
from sqlalchemy.exc import SQLAlchemyError

from app import db
from app.models import User, Notice, ReminderSetting, Notification, SavedNotice

logger = logging.getLogger(__name__)


def create_in_app_notification(user_id: int, title: str, message: str,
                               notice_id: Optional[int] = None,
                               notification_type: str = Notification.TYPE_DEADLINE) -> Optional[Notification]:
    """
    Create an in-app notification for a user.
    Eliminates duplicates: Prevents duplicate notifications for the same user,
    notice, and type within the same 24-hour window.
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    since_24h = now - timedelta(hours=24)

    # Check for existing duplicate notification within 24 hours
    existing = Notification.query.filter(
        Notification.user_id == user_id,
        Notification.notice_id == notice_id,
        Notification.notification_type == notification_type,
        Notification.created_at >= since_24h
    ).first()

    if existing:
        logger.debug("Duplicate notification suppressed for user %s, notice %s", user_id, notice_id)
        return existing

    notification = Notification(
        user_id=user_id,
        notice_id=notice_id,
        title=title,
        message=message,
        notification_type=notification_type,
        is_read=False
    )

    try:
        db.session.add(notification)
        db.session.commit()
        return notification
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to create notification for user %s: %s", user_id, exc)
        return None


def generate_reminders_and_alerts(user_id: Optional[int] = None, now: Optional[datetime] = None) -> list[Notification]:
    """
    Evaluate pending reminder preferences and approaching deadlines:
    1. Scans enabled ReminderSettings where reminder_date <= now.
    2. Dispatches in-app notifications and email alerts (if configured).
    3. Scans published notices with urgent deadlines for students who saved the notice.
    Returns the list of created or triggered Notification records.
    """
    if isinstance(user_id, datetime):
        now = user_id
        user_id = None

    if now is None:
        now = datetime.now(timezone.utc).replace(tzinfo=None)

    created_notifications: list[Notification] = []

    # 1. Process custom student ReminderSettings
    query = ReminderSetting.query.filter(
        ReminderSetting.is_enabled == True,
        ReminderSetting.reminder_date <= now
    )
    if user_id:
        query = query.filter(ReminderSetting.user_id == user_id)
    triggered_reminders = query.all()

    for rem in triggered_reminders:
        notice = rem.notice
        rem_user = rem.user or db.session.get(User, rem.user_id)
        if not notice or notice.status != Notice.STATUS_PUBLISHED:
            continue

        deadline_str = notice.deadline.strftime("%b %d, %Y") if notice.deadline else "Upcoming"
        title = f"Reminder: {notice.title}"
        msg = f"Submission deadline or event is approaching on {deadline_str}. Venue: {notice.venue or 'Campus'}."

        if not rem_user or getattr(rem_user, "in_app_alerts_enabled", True):
            notif = create_in_app_notification(
                user_id=rem.user_id,
                notice_id=rem.notice_id,
                title=title,
                message=msg,
                notification_type=Notification.TYPE_DEADLINE
            )
            if notif:
                created_notifications.append(notif)

        if (
            rem.reminder_type == ReminderSetting.TYPE_EMAIL
            and rem_user
            and getattr(rem_user, "email_notifications_enabled", True)
        ):
            from app.services.email_service import send_deadline_email
            send_deadline_email(
                recipient_email=rem_user.email,
                recipient_name=rem_user.full_name,
                notice_title=notice.title,
                deadline_str=deadline_str,
                notice_id=notice.id,
                venue=notice.venue
            )

        # Disable one-shot reminder after firing and record notification timestamp
        rem.is_enabled = False
        rem.last_notified_at = now

    # 2. Proactive alerts for Saved Notices with urgent deadlines (within 48 hours)
    urgent_cutoff = now + timedelta(days=2)
    saved_query = SavedNotice.query.join(Notice).filter(
        Notice.status == Notice.STATUS_PUBLISHED,
        Notice.deadline.isnot(None),
        Notice.deadline >= now,
        Notice.deadline <= urgent_cutoff
    )
    if user_id:
        saved_query = saved_query.filter(SavedNotice.user_id == user_id)
    saved_records = saved_query.all()

    for item in saved_records:
        notice = item.notice
        saved_user = item.user or db.session.get(User, item.user_id)
        if saved_user and not getattr(saved_user, "in_app_alerts_enabled", True):
            continue

        time_left = notice.deadline.replace(tzinfo=None) - now
        hours_left = max(1, int(time_left.total_seconds() // 3600))
        time_str = f"in {hours_left} hours" if hours_left < 24 else "tomorrow"

        title = f"Urgent Deadline: {notice.title}"
        msg = f"Your bookmarked notice is due {time_str} ({notice.deadline.strftime('%b %d, %Y')})."

        notif = create_in_app_notification(
            user_id=item.user_id,
            notice_id=notice.id,
            title=title,
            message=msg,
            notification_type=Notification.TYPE_DEADLINE
        )
        if notif and notif not in created_notifications:
            created_notifications.append(notif)

    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Error saving reminder updates: %s", exc)

    return created_notifications


def create_reminder(user_id: int, notice_id: int, reminder_date: datetime,
                    reminder_type: str = ReminderSetting.TYPE_IN_APP,
                    is_enabled: bool = True) -> ReminderSetting:
    """
    Configure a student reminder for a published notice.
    Validation rules:
    - User must exist.
    - Notice must exist and be PUBLISHED.
    - Notice must have a valid deadline or event date.
    - Reminder date cannot be in the past.
    - Updates existing setting if already created for this user and notice.
    """
    user = db.session.get(User, user_id)
    if not user:
        raise ValueError(f"User {user_id} does not exist.")

    notice = db.session.get(Notice, notice_id)
    if not notice:
        raise ValueError(f"Notice {notice_id} does not exist.")

    if notice.status != Notice.STATUS_PUBLISHED:
        raise ValueError("Cannot schedule reminders for unpublished or draft notices.")

    if not notice.deadline and not notice.event_date:
        raise ValueError("Notice does not have a verified deadline or event date for reminder scheduling.")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    reminder_naive = reminder_date.replace(tzinfo=None) if reminder_date.tzinfo else reminder_date

    # Validate against past reminder dates
    if reminder_naive < now:
        raise ValueError("Cannot schedule a reminder in the past.")

    # Check if a reminder setting already exists for this notice
    reminder = ReminderSetting.query.filter_by(user_id=user_id, notice_id=notice_id).first()
    if reminder:
        reminder.reminder_date = reminder_naive
        reminder.reminder_type = reminder_type
        reminder.is_enabled = is_enabled
    else:
        reminder = ReminderSetting(
            user_id=user_id,
            notice_id=notice_id,
            reminder_date=reminder_naive,
            reminder_type=reminder_type,
            is_enabled=is_enabled
        )
        db.session.add(reminder)

    try:
        db.session.commit()
        return reminder
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to create reminder for user %s: %s", user_id, exc)
        raise RuntimeError("Database error saving reminder preference.") from exc


def toggle_reminder(reminder_id: int, user_id: int) -> Optional[ReminderSetting]:
    """Toggle enabled/disabled state of a student reminder."""
    reminder = db.session.get(ReminderSetting, reminder_id)
    if not reminder or reminder.user_id != user_id:
        return None

    reminder.is_enabled = not reminder.is_enabled
    try:
        db.session.commit()
        return reminder
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to toggle reminder %s: %s", reminder_id, exc)
        return None


def delete_reminder(reminder_id: int, user_id: int) -> bool:
    """Delete a student reminder setting."""
    reminder = db.session.get(ReminderSetting, reminder_id)
    if not reminder or reminder.user_id != user_id:
        return False

    try:
        db.session.delete(reminder)
        db.session.commit()
        return True
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to delete reminder %s: %s", reminder_id, exc)
        return False


def get_user_notifications(user_id: int, unread_only: bool = False, limit: int = 20) -> List[Notification]:
    """Retrieve in-app notifications for a user."""
    query = Notification.query.filter_by(user_id=user_id)
    if unread_only:
        query = query.filter_by(is_read=False)
    return query.order_by(Notification.created_at.desc()).limit(limit).all()


def mark_notification_as_read(notification_id: int, user_id: int) -> bool:
    """Mark a notification as read."""
    notif = db.session.get(Notification, notification_id)
    if not notif or notif.user_id != user_id:
        return False

    notif.is_read = True
    try:
        db.session.commit()
        return True
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to mark notification %s as read: %s", notification_id, exc)
        return False


def mark_all_notifications_as_read(user_id: int) -> int:
    """Mark all unread notifications for a user as read."""
    unread = Notification.query.filter_by(user_id=user_id, is_read=False).all()
    count = len(unread)
    for n in unread:
        n.is_read = True
    try:
        db.session.commit()
        return count
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to mark all notifications as read for user %s: %s", user_id, exc)
        return 0
