"""
ReminderSetting Model for NoticeLens.
Configures proactive deadline and event notifications for users.
"""
from datetime import datetime, timezone
from typing import Dict, Any, Optional
from app import db


class ReminderSetting(db.Model):
    """User reminder configuration for notice deadlines and events."""
    __tablename__ = "reminder_settings"

    TYPE_EMAIL = "email"
    TYPE_IN_APP = "in_app"
    VALID_TYPES = {TYPE_EMAIL, TYPE_IN_APP}

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    notice_id = db.Column(
        db.Integer,
        db.ForeignKey("notices.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    reminder_date = db.Column(db.DateTime, nullable=False, index=True)
    reminder_type = db.Column(
        db.String(50),
        nullable=False,
        default=TYPE_EMAIL
    )
    is_enabled = db.Column(db.Boolean, nullable=False, default=True)
    last_notified_at = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Composite index for querying pending reminders efficiently
    __table_args__ = (
        db.Index("idx_user_reminder_date", "user_id", "reminder_date"),
    )

    # Relationships
    user = db.relationship("User", back_populates="reminders")
    notice = db.relationship("Notice", back_populates="reminders")

    def __init__(self, user_id: int, notice_id: int, reminder_date: datetime,
                 reminder_type: str = TYPE_EMAIL, is_enabled: bool = True):
        self.user_id = user_id
        self.notice_id = notice_id
        self.reminder_date = reminder_date
        self.reminder_type = reminder_type if reminder_type in self.VALID_TYPES else self.TYPE_EMAIL
        self.is_enabled = is_enabled

    def to_dict(self) -> Dict[str, Any]:
        """Serialize reminder setting to dictionary."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "notice_id": self.notice_id,
            "notice_title": self.notice.title if self.notice else None,
            "reminder_date": self.reminder_date.isoformat() if self.reminder_date else None,
            "reminder_type": self.reminder_type,
            "is_enabled": self.is_enabled,
            "last_notified_at": self.last_notified_at.isoformat() if self.last_notified_at else None,
        }

    def __repr__(self) -> str:
        return f"<ReminderSetting id={self.id} user_id={self.user_id} notice_id={self.notice_id}>"

