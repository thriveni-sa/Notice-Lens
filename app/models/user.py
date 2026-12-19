"""
User Model for NoticeLens.
Handles user identities, authentication hashes, and role-based permissions.
"""
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from werkzeug.security import generate_password_hash, check_password_hash
from app import db


class User(db.Model):
    """User entity representing students, faculty, or system administrators."""
    __tablename__ = "users"

    ROLE_ADMIN = "admin"
    ROLE_FACULTY = "faculty"
    ROLE_STUDENT = "student"
    VALID_ROLES = {ROLE_ADMIN, ROLE_FACULTY, ROLE_STUDENT}

    APPROVAL_PENDING = "pending"
    APPROVAL_APPROVED = "approved"
    APPROVAL_REJECTED = "rejected"
    VALID_APPROVAL_STATUSES = {APPROVAL_PENDING, APPROVAL_APPROVED, APPROVAL_REJECTED}

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=ROLE_STUDENT, index=True)
    student_id = db.Column(db.String(50), nullable=True, index=True)  # Student USN / University ID
    college_name = db.Column(db.String(150), nullable=True)
    department = db.Column(db.String(100), nullable=True, index=True)
    academic_year = db.Column(db.String(50), nullable=True)
    phone = db.Column(db.String(30), nullable=True)
    designation = db.Column(db.String(100), nullable=True)
    avatar_filename = db.Column(db.String(255), nullable=True)
    last_login_at = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    approval_status = db.Column(db.String(20), nullable=False, default=APPROVAL_APPROVED, index=True)
    must_change_password = db.Column(db.Boolean, nullable=False, default=False)
    section = db.Column(db.String(20), nullable=True)
    current_semester = db.Column(db.String(50), nullable=True)
    interests = db.Column(db.String(255), nullable=True)  # Comma-separated student interest categories
    in_app_alerts_enabled = db.Column(db.Boolean, nullable=False, default=True)
    email_notifications_enabled = db.Column(db.Boolean, nullable=False, default=True)
    theme_preference = db.Column(db.String(20), nullable=False, default="light")
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    uploaded_notices = db.relationship(
        "Notice",
        foreign_keys="Notice.uploaded_by",
        back_populates="uploader",
        lazy="dynamic",
        cascade="all, delete-orphan"
    )
    saved_notices = db.relationship(
        "SavedNotice",
        back_populates="user",
        lazy="dynamic",
        cascade="all, delete-orphan"
    )
    reminders = db.relationship(
        "ReminderSetting",
        back_populates="user",
        lazy="dynamic",
        cascade="all, delete-orphan"
    )
    notifications = db.relationship(
        "Notification",
        back_populates="user",
        lazy="dynamic",
        cascade="all, delete-orphan"
    )

    def __init__(self, full_name: str, email: str, role: str = ROLE_STUDENT,
                 department: Optional[str] = None, academic_year: Optional[str] = None,
                 interests: Optional[str] = None, password: Optional[str] = None,
                 student_id: Optional[str] = None, college_name: Optional[str] = None,
                 phone: Optional[str] = None,
                 designation: Optional[str] = None, avatar_filename: Optional[str] = None,
                 is_active: bool = True, approval_status: str = APPROVAL_APPROVED,
                 must_change_password: bool = False,
                 section: Optional[str] = None, current_semester: Optional[str] = None,
                 in_app_alerts_enabled: bool = True, email_notifications_enabled: bool = True,
                 theme_preference: str = "light"):
        self.full_name = full_name.strip()
        self.email = email.strip().lower()
        self.role = role.lower() if role in self.VALID_ROLES else self.ROLE_STUDENT
        self.college_name = college_name.strip() if college_name else None
        self.department = department.strip() if department else None
        self.academic_year = academic_year.strip() if academic_year else None
        self.interests = interests.strip() if interests else None
        self.student_id = student_id.strip() if student_id else None
        self.phone = phone.strip() if phone else None
        self.designation = designation.strip() if designation else None
        self.avatar_filename = avatar_filename.strip() if avatar_filename else None
        self.is_active = bool(is_active)
        norm_approval = str(approval_status or self.APPROVAL_APPROVED).strip().lower()
        self.approval_status = norm_approval if norm_approval in self.VALID_APPROVAL_STATUSES else self.APPROVAL_APPROVED
        self.must_change_password = bool(must_change_password)
        self.section = section.strip() if section else None
        self.current_semester = current_semester.strip() if current_semester else None
        self.in_app_alerts_enabled = bool(in_app_alerts_enabled)
        self.email_notifications_enabled = bool(email_notifications_enabled)
        self.theme_preference = "dark" if str(theme_preference).lower() == "dark" else "light"
        if password:
            self.set_password(password)

    @property
    def interest_list(self) -> list:
        """Return student's selected interests as a clean list of category names."""
        if not self.interests:
            return []
        return [i.strip() for i in self.interests.split(",") if i.strip()]

    def set_password(self, password: str) -> None:
        """Hash and store the user's password securely (never plaintext)."""
        if not password or len(password) < 6:
            raise ValueError("Password must be at least 6 characters long.")
        self.password_hash = generate_password_hash(password, method="pbkdf2:sha256")

    def check_password(self, password: str) -> bool:
        """Verify the candidate password against the stored password hash."""
        if not self.password_hash or not password:
            return False
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        """Return True if user possesses administrative privileges."""
        return self.role == self.ROLE_ADMIN

    @property
    def is_faculty(self) -> bool:
        """Return True if user has faculty/teacher role."""
        return self.role == self.ROLE_FACULTY

    @property
    def is_student(self) -> bool:
        """Return True if user has standard student role."""
        return self.role == self.ROLE_STUDENT

    @property
    def unread_notification_count(self) -> int:
        """Count of unread in-app alerts for this user."""
        try:
            return self.notifications.filter_by(is_read=False).count()
        except Exception:
            return 0

    def can_manage_notices(self) -> bool:
        """Full notice lifecycle management is restricted to administrators."""
        return self.is_admin

    def can_modify_notice(self, notice: Any) -> bool:
        """
        Admins can modify any notice. Faculty can modify only their own pending notices.
        Students cannot modify notices.
        """
        if self.is_admin:
            return True
        if self.is_faculty and notice is not None:
            return (
                str(getattr(notice, "uploaded_by", "")) == str(self.id)
                and str(getattr(notice, "approval_status", "approved")).lower() == "pending"
            )
        return False

    def to_dict(self, include_sensitive: bool = False) -> Dict[str, Any]:
        """Serialize user object to dictionary."""
        data = {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "student_id": self.student_id,
            "college_name": self.college_name,
            "role": self.role,
            "department": self.department,
            "academic_year": self.academic_year,
            "phone": self.phone,
            "designation": self.designation,
            "avatar_filename": self.avatar_filename,
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
            "is_active": bool(self.is_active),
            "approval_status": getattr(self, "approval_status", self.APPROVAL_APPROVED) or self.APPROVAL_APPROVED,
            "must_change_password": bool(self.must_change_password),
            "section": self.section,
            "current_semester": self.current_semester,
            "interests": self.interest_list,
            "in_app_alerts_enabled": bool(self.in_app_alerts_enabled),
            "email_notifications_enabled": bool(self.email_notifications_enabled),
            "theme_preference": self.theme_preference or "light",
            "created_at": self.created_at.isoformat() if self.created_at else None
        }
        if include_sensitive:
            data["password_hash"] = self.password_hash
        return data

    def __repr__(self) -> str:
        return f"<User id={self.id} email='{self.email}' role='{self.role}'>"

