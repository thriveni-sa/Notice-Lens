"""
SavedNotice Model for NoticeLens.
Allows students and users to bookmark notices.
Enforces unique constraints to prevent duplicate bookmarks.
"""
from datetime import datetime, timezone
from typing import Dict, Any
from app import db


class SavedNotice(db.Model):
    """Saved / Bookmarked notice linking a user to a notice."""
    __tablename__ = "saved_notices"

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
    saved_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    # Unique constraint ensuring a user cannot save the same notice more than once
    __table_args__ = (
        db.UniqueConstraint("user_id", "notice_id", name="uq_user_notice_save"),
    )

    # Relationships
    user = db.relationship("User", back_populates="saved_notices")
    notice = db.relationship("Notice", back_populates="saved_by_users")

    def __init__(self, user_id: int, notice_id: int):
        self.user_id = user_id
        self.notice_id = notice_id

    def to_dict(self) -> Dict[str, Any]:
        """Serialize saved notice record to dictionary."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "notice_id": self.notice_id,
            "notice_title": self.notice.title if self.notice else None,
            "notice_deadline": self.notice.deadline.isoformat() if self.notice and self.notice.deadline else None,
            "saved_at": self.saved_at.isoformat() if self.saved_at else None
        }

    def __repr__(self) -> str:
        return f"<SavedNotice id={self.id} user_id={self.user_id} notice_id={self.notice_id}>"

