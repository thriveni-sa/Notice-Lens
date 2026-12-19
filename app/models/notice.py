"""
Notice Model for NoticeLens.
Core entity representing college notices, circulars, extracted intelligence, and events.
"""
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from app import db


class Notice(db.Model):
    """Notice document and intelligence record."""
    __tablename__ = "notices"

    STATUS_DRAFT = "draft"
    STATUS_PUBLISHED = "published"
    STATUS_ARCHIVED = "archived"
    VALID_STATUSES = {STATUS_DRAFT, STATUS_PUBLISHED, STATUS_ARCHIVED}

    APPROVAL_PENDING = "pending"
    APPROVAL_APPROVED = "approved"
    APPROVAL_REJECTED = "rejected"
    VALID_APPROVAL_STATUSES = {APPROVAL_PENDING, APPROVAL_APPROVED, APPROVAL_REJECTED}

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    title = db.Column(db.String(255), nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    original_filename = db.Column(db.String(255), nullable=True)
    stored_filename = db.Column(db.String(255), nullable=True)
    file_type = db.Column(db.String(50), nullable=True)
    extracted_text = db.Column(db.Text, nullable=True)  # Populated via OCR pipeline
    event_date = db.Column(db.DateTime, nullable=True, index=True)
    deadline = db.Column(db.DateTime, nullable=True, index=True)
    venue = db.Column(db.String(255), nullable=True)
    department = db.Column(db.String(100), nullable=True, index=True)
    eligibility = db.Column(db.String(255), nullable=True)
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    status = db.Column(
        db.String(20),
        nullable=False,
        default=STATUS_PUBLISHED,
        index=True
    )
    approval_status = db.Column(
        db.String(20),
        nullable=False,
        default=APPROVAL_APPROVED,
        index=True
    )
    rejection_reason = db.Column(db.Text, nullable=True)
    reviewed_by = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )
    reviewed_at = db.Column(db.DateTime, nullable=True)
    uploaded_by = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    category = db.relationship("Category", back_populates="notices")
    uploader = db.relationship("User", foreign_keys=[uploaded_by], back_populates="uploaded_notices")
    reviewer = db.relationship("User", foreign_keys=[reviewed_by])
    saved_by_users = db.relationship(
        "SavedNotice",
        back_populates="notice",
        lazy="dynamic",
        cascade="all, delete-orphan"
    )
    reminders = db.relationship(
        "ReminderSetting",
        back_populates="notice",
        lazy="dynamic",
        cascade="all, delete-orphan"
    )

    def __init__(self, title: str, description: Optional[str] = None,
                 original_filename: Optional[str] = None, stored_filename: Optional[str] = None,
                 file_type: Optional[str] = None, extracted_text: Optional[str] = None,
                 event_date: Optional[datetime] = None, deadline: Optional[datetime] = None,
                 venue: Optional[str] = None, department: Optional[str] = None,
                 eligibility: Optional[str] = None, category_id: Optional[int] = None,
                 status: str = STATUS_PUBLISHED, uploaded_by: Optional[int] = None,
                 approval_status: str = APPROVAL_APPROVED, rejection_reason: Optional[str] = None,
                 reviewed_by: Optional[int] = None, reviewed_at: Optional[datetime] = None):
        self.title = title.strip()
        self.description = description.strip() if description else None
        self.original_filename = original_filename.strip() if original_filename else None
        self.stored_filename = stored_filename.strip() if stored_filename else None
        self.file_type = file_type.strip().lower() if file_type else None
        self.extracted_text = extracted_text
        self.event_date = event_date
        self.deadline = deadline
        self.venue = venue.strip() if venue else None
        self.department = department.strip() if department else None
        self.eligibility = eligibility.strip() if eligibility else None
        self.category_id = category_id
        self.status = status.lower() if status in self.VALID_STATUSES else self.STATUS_PUBLISHED
        norm_approval = str(approval_status or self.APPROVAL_APPROVED).strip().lower()
        self.approval_status = norm_approval if norm_approval in self.VALID_APPROVAL_STATUSES else self.APPROVAL_APPROVED
        self.rejection_reason = rejection_reason.strip() if rejection_reason else None
        self.reviewed_by = reviewed_by
        self.reviewed_at = reviewed_at
        self.uploaded_by = uploaded_by

    @property
    def is_expired(self) -> bool:
        """Check if deadline has passed."""
        if not self.deadline:
            return False
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        deadline_naive = self.deadline.replace(tzinfo=None) if self.deadline.tzinfo else self.deadline
        return deadline_naive < now_naive

    def to_dict(self) -> Dict[str, Any]:
        """Serialize notice record to dictionary."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "original_filename": self.original_filename,
            "stored_filename": self.stored_filename,
            "file_type": self.file_type,
            "extracted_text": self.extracted_text,
            "event_date": self.event_date.isoformat() if self.event_date else None,
            "deadline": self.deadline.isoformat() if self.deadline else None,
            "venue": self.venue,
            "department": self.department,
            "eligibility": self.eligibility,
            "category_id": self.category_id,
            "category_name": self.category.category_name if self.category else None,
            "status": self.status,
            "approval_status": getattr(self, "approval_status", self.APPROVAL_APPROVED) or self.APPROVAL_APPROVED,
            "rejection_reason": self.rejection_reason,
            "reviewed_by": self.reviewed_by,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "uploaded_by": self.uploaded_by,
            "uploader_name": self.uploader.full_name if self.uploader else None,
            "uploader_role": self.uploader.role if self.uploader else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "is_expired": self.is_expired
        }

    def __repr__(self) -> str:
        return f"<Notice id={self.id} title='{self.title[:30]}' status='{self.status}'>"
