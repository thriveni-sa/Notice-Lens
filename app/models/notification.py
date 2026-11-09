"""
Notification Model for NoticeLens.
Represents in-app student notifications for upcoming deadlines, events, and circular alerts.
"""
from datetime import datetime, timezone
from typing import Dict, Any, Optional
from app import db


class Notification(db.Model):
    """In-app alert for upcoming deadlines, campus events, and reminders."""
    __tablename__ = "notifications"

    TYPE_DEADLINE = "deadline"
    TYPE_EVENT = "event"
    TYPE_SYSTEM = "system"
    VALID_TYPES = {TYPE_DEADLINE, TYPE_EVENT, TYPE_SYSTEM}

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
        nullable=True,
        index=True
    )
    title = db.Column(db.String(255), nullable=False)
    message = db.Column(db.Text, nullable=False)
    notification_type = db.Column(db.String(50), nullable=False, default=TYPE_DEADLINE)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    # Composite index for querying unread notifications efficiently
    __table_args__ = (
        db.Index("idx_user_unread_notifications", "user_id", "is_read", "created_at"),
    )

    # Relationships
    user = db.relationship("User", back_populates="notifications")
    notice = db.relationship("Notice")

    def __init__(self, user_id: int, title: str, message: str,
                 notice_id: Optional[int] = None,
                 notification_type: str = TYPE_DEADLINE,
                 is_read: bool = False):
        self.user_id = user_id
        self.notice_id = notice_id
        self.title = title.strip()
        self.message = message.strip()
        self.notification_type = notification_type if notification_type in self.VALID_TYPES else self.TYPE_DEADLINE
        self.is_read = is_read

    def to_dict(self) -> Dict[str, Any]:
        """Serialize notification to dictionary."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "notice_id": self.notice_id,
            "notice_title": self.notice.title if self.notice else None,
            "title": self.title,
            "message": self.message,
            "notification_type": self.notification_type,
            "is_read": self.is_read,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }

    def __repr__(self) -> str:
        return f"<Notification id={self.id} user_id={self.user_id} title='{self.title}' is_read={self.is_read}>"

