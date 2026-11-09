"""
Data Access Layer (DAL) for NoticeLens.
Provides reusable, transactional CRUD operations with robust error handling,
role-based authorization checks, and duplicate-prevention constraints.
"""
import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from app import db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting
from app.utils.security import assert_can_modify_notice, assert_can_manage_categories

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# User Data Access Operations
# ---------------------------------------------------------------------------

def create_user(full_name: str, email: str, password: str,
                role: str = User.ROLE_STUDENT, department: Optional[str] = None,
                academic_year: Optional[str] = None) -> User:
    """
    Create a new user with secure password hashing.
    Raises ValueError on invalid input or duplicate email.
    """
    email_clean = email.strip().lower()
    existing = User.query.filter_by(email=email_clean).first()
    if existing:
        raise ValueError(f"A user with email '{email_clean}' already exists.")

    user = User(
        full_name=full_name,
        email=email_clean,
        role=role,
        department=department,
        academic_year=academic_year,
        password=password
    )

    try:
        db.session.add(user)
        db.session.commit()
        return user
    except IntegrityError as exc:
        db.session.rollback()
        logger.error("Database integrity error creating user %s: %s", email_clean, exc)
        raise ValueError(f"Email '{email_clean}' is already registered.") from exc
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to create user %s: %s", email_clean, exc)
        raise RuntimeError("Database error occurred while creating user.") from exc


def get_user_by_id(user_id: int) -> Optional[User]:
    """Retrieve user by primary key."""
    return db.session.get(User, user_id)


def get_user_by_email(email: str) -> Optional[User]:
    """Retrieve user by email address."""
    return User.query.filter_by(email=email.strip().lower()).first()


def authenticate_user(email: str, password: str) -> Optional[User]:
    """Authenticate a user by email and candidate password."""
    user = get_user_by_email(email)
    if not user or not user.check_password(password):
        return None
    return user


# ---------------------------------------------------------------------------
# Category Data Access Operations
# ---------------------------------------------------------------------------

def create_category(category_name: str, description: Optional[str] = None,
                    acting_user: Optional[User] = None) -> Category:
    """
    Create a notice category. If acting_user is supplied, verifies admin permissions.
    """
    if acting_user is not None:
        assert_can_manage_categories(acting_user)

    name_clean = category_name.strip()
    existing = Category.query.filter_by(category_name=name_clean).first()
    if existing:
        return existing

    category = Category(category_name=name_clean, description=description)
    try:
        db.session.add(category)
        db.session.commit()
        return category
    except IntegrityError as exc:
        db.session.rollback()
        logger.warning("Category '%s' already exists: %s", name_clean, exc)
        return Category.query.filter_by(category_name=name_clean).first()
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to create category '%s': %s", name_clean, exc)
        raise RuntimeError("Database error creating category.") from exc


def get_all_categories() -> List[Category]:
    """Retrieve all categories sorted alphabetically."""
    return Category.query.order_by(Category.category_name.asc()).all()


def get_category_by_id(category_id: int) -> Optional[Category]:
    """Retrieve category by primary key."""
    return db.session.get(Category, category_id)


# ---------------------------------------------------------------------------
# Notice Data Access Operations
# ---------------------------------------------------------------------------

def create_notice(title: str, acting_user: User, description: Optional[str] = None,
                  original_filename: Optional[str] = None, stored_filename: Optional[str] = None,
                  file_type: Optional[str] = None, extracted_text: Optional[str] = None,
                  event_date: Optional[datetime] = None, deadline: Optional[datetime] = None,
                  venue: Optional[str] = None, department: Optional[str] = None,
                  eligibility: Optional[str] = None, category_id: Optional[int] = None,
                  status: str = Notice.STATUS_PUBLISHED) -> Notice:
    """
    Create a new notice record.
    Enforces authorization: only administrators can create notice records.
    """
    assert_can_modify_notice(acting_user)

    notice = Notice(
        title=title,
        description=description,
        original_filename=original_filename,
        stored_filename=stored_filename,
        file_type=file_type,
        extracted_text=extracted_text,
        event_date=event_date,
        deadline=deadline,
        venue=venue,
        department=department,
        eligibility=eligibility,
        category_id=category_id,
        status=status,
        uploaded_by=acting_user.id
    )

    try:
        db.session.add(notice)
        db.session.commit()
        return notice
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to create notice '%s': %s", title, exc)
        raise RuntimeError("Database error creating notice.") from exc


def update_notice(notice_id: int, acting_user: User, **kwargs) -> Notice:
    """
    Update an existing notice.
    Enforces authorization: students cannot modify admin-only notice records.
    """
    assert_can_modify_notice(acting_user)

    notice = db.session.get(Notice, notice_id)
    if not notice:
        raise ValueError(f"Notice with ID {notice_id} does not exist.")

    for field, val in kwargs.items():
        if hasattr(notice, field) and field not in ("id", "created_at"):
            setattr(notice, field, val)

    notice.updated_at = datetime.now(timezone.utc)

    try:
        db.session.commit()
        return notice
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to update notice %s: %s", notice_id, exc)
        raise RuntimeError(f"Database error updating notice {notice_id}.") from exc


def delete_notice(notice_id: int, acting_user: User) -> bool:
    """
    Delete a notice record.
    Enforces authorization: only administrators can delete notice records.
    """
    assert_can_modify_notice(acting_user)

    notice = db.session.get(Notice, notice_id)
    if not notice:
        return False

    try:
        db.session.delete(notice)
        db.session.commit()
        return True
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to delete notice %s: %s", notice_id, exc)
        raise RuntimeError(f"Database error deleting notice {notice_id}.") from exc


def get_notice_by_id(notice_id: int) -> Optional[Notice]:
    """Retrieve notice by primary key."""
    return db.session.get(Notice, notice_id)


def get_notices(department: Optional[str] = None, category_id: Optional[int] = None,
                status: str = Notice.STATUS_PUBLISHED, limit: int = 50,
                offset: int = 0) -> List[Notice]:
    """Query notices with filtering and pagination."""
    query = Notice.query.filter_by(status=status)

    if department:
        query = query.filter_by(department=department)
    if category_id:
        query = query.filter_by(category_id=category_id)

    return query.order_by(Notice.created_at.desc()).limit(limit).offset(offset).all()


def search_and_filter_notices(
    query_str: Optional[str] = None,
    category_id: Optional[int] = None,
    category_name: Optional[str] = None,
    department: Optional[str] = None,
    event_date_filter: Optional[str] = None,
    deadline_filter: Optional[str] = None,
    sort_by: str = "recent",
    status: str = Notice.STATUS_PUBLISHED,
    limit: Optional[int] = None,
    offset: int = 0
) -> List[Notice]:
    """
    Search and filter notices across title, extracted_text, description, department, and category.
    Allows students to filter by category, department, event date, deadline, and recency.
    """
    from sqlalchemy import or_
    from datetime import datetime, timezone, timedelta

    query = Notice.query.filter(Notice.status == status)

    # 1. Multi-field keyword search across:
    # - Notice title
    # - Extracted text
    # - Description
    # - Department
    # - Category
    if query_str and query_str.strip():
        term = f"%{query_str.strip()}%"
        query = query.outerjoin(Notice.category).filter(
            or_(
                Notice.title.ilike(term),
                Notice.extracted_text.ilike(term),
                Notice.description.ilike(term),
                Notice.department.ilike(term),
                Category.category_name.ilike(term)
            )
        )

    # 2. Category filtering (by ID or Name)
    if category_id:
        query = query.filter(Notice.category_id == category_id)
    elif category_name and category_name.lower() not in ("all", "all circulars", ""):
        query = query.join(Notice.category).filter(Category.category_name.ilike(category_name.strip()))

    # 3. Department filtering
    if department and department.lower() not in ("all", "all departments", ""):
        dept_term = f"%{department.strip()}%"
        query = query.filter(
            or_(
                Notice.department.ilike(dept_term),
                Notice.department.ilike("%Campus Wide%"),
                Notice.department.ilike("%All%")
            )
        )

    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # 4. Event Date filtering
    if event_date_filter:
        flt = event_date_filter.strip().lower()
        if flt == "upcoming":
            query = query.filter(Notice.event_date >= now)
        elif flt == "past":
            query = query.filter(Notice.event_date < now)
        elif flt == "has_event":
            query = query.filter(Notice.event_date.isnot(None))

    # 5. Deadline filtering
    if deadline_filter:
        d_flt = deadline_filter.strip().lower()
        if d_flt == "upcoming":
            query = query.filter(Notice.deadline >= now)
        elif d_flt == "urgent_7d":
            query = query.filter(Notice.deadline >= now, Notice.deadline <= now + timedelta(days=7))
        elif d_flt == "has_deadline":
            query = query.filter(Notice.deadline.isnot(None))

    # 6. Sorting / Recency
    if sort_by == "deadline":
        query = query.order_by(Notice.deadline.asc().nullslast(), Notice.created_at.desc())
    elif sort_by == "event_date":
        query = query.order_by(Notice.event_date.asc().nullslast(), Notice.created_at.desc())
    elif sort_by == "title":
        query = query.order_by(Notice.title.asc())
    else:  # "recent" default
        query = query.order_by(Notice.created_at.desc())

    if offset:
        query = query.offset(offset)
    if limit:
        query = query.limit(limit)

    return query.all()


def update_user_interests(user_id: int, interests: List[str]) -> User:
    """Update student-selected interest categories."""
    user = db.session.get(User, user_id)
    if not user:
        raise ValueError(f"User {user_id} does not exist.")

    clean_interests = ",".join([i.strip() for i in interests if i.strip()])
    user.interests = clean_interests or None
    try:
        db.session.commit()
        return user
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to update user interests: %s", exc)
        raise RuntimeError("Database error updating interests.") from exc



# ---------------------------------------------------------------------------
# Saved Notice (Bookmarks) Operations
# ---------------------------------------------------------------------------

def save_notice_for_user(user_id: int, notice_id: int) -> SavedNotice:
    """
    Save / bookmark a notice for a user.
    Prevents duplicates via database unique constraint check.
    Raises ValueError if already saved.
    """
    # 1. Existence check
    existing = SavedNotice.query.filter_by(user_id=user_id, notice_id=notice_id).first()
    if existing:
        raise ValueError(f"Notice {notice_id} is already saved by user {user_id}.")

    # 2. Verify targets exist
    if not db.session.get(User, user_id):
        raise ValueError(f"User {user_id} does not exist.")
    if not db.session.get(Notice, notice_id):
        raise ValueError(f"Notice {notice_id} does not exist.")

    saved_record = SavedNotice(user_id=user_id, notice_id=notice_id)
    try:
        db.session.add(saved_record)
        db.session.commit()
        return saved_record
    except IntegrityError as exc:
        db.session.rollback()
        logger.warning("Duplicate bookmark prevented by unique constraint: %s", exc)
        raise ValueError(f"Notice {notice_id} is already saved.") from exc
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to save notice: %s", exc)
        raise RuntimeError("Database error saving notice.") from exc


def unsave_notice_for_user(user_id: int, notice_id: int) -> bool:
    """Remove a saved notice for a user."""
    record = SavedNotice.query.filter_by(user_id=user_id, notice_id=notice_id).first()
    if not record:
        return False

    try:
        db.session.delete(record)
        db.session.commit()
        return True
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to unsave notice: %s", exc)
        raise RuntimeError("Database error removing saved notice.") from exc


def get_saved_notices(user_id: int) -> List[SavedNotice]:
    """Retrieve all notices bookmarked by a user."""
    return SavedNotice.query.filter_by(user_id=user_id).order_by(SavedNotice.saved_at.desc()).all()


def is_notice_saved(user_id: int, notice_id: int) -> bool:
    """Check whether a user has bookmarked a specific notice."""
    return SavedNotice.query.filter_by(user_id=user_id, notice_id=notice_id).first() is not None


# ---------------------------------------------------------------------------
# Reminder Settings Operations
# ---------------------------------------------------------------------------

def set_reminder(user_id: int, notice_id: int, reminder_date: datetime,
                 reminder_type: str = ReminderSetting.TYPE_EMAIL,
                 is_enabled: bool = True) -> ReminderSetting:
    """
    Create or update a reminder setting for a notice.
    """
    if not db.session.get(User, user_id):
        raise ValueError(f"User {user_id} does not exist.")
    if not db.session.get(Notice, notice_id):
        raise ValueError(f"Notice {notice_id} does not exist.")

    # Find existing reminder or create new
    reminder = ReminderSetting.query.filter_by(user_id=user_id, notice_id=notice_id).first()
    if reminder:
        reminder.reminder_date = reminder_date
        reminder.reminder_type = reminder_type
        reminder.is_enabled = is_enabled
    else:
        reminder = ReminderSetting(
            user_id=user_id,
            notice_id=notice_id,
            reminder_date=reminder_date,
            reminder_type=reminder_type,
            is_enabled=is_enabled
        )
        db.session.add(reminder)

    try:
        db.session.commit()
        return reminder
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to set reminder: %s", exc)
        raise RuntimeError("Database error configuring reminder.") from exc


def get_user_reminders(user_id: int) -> List[ReminderSetting]:
    """Retrieve all reminders configured by a user."""
    return ReminderSetting.query.filter_by(user_id=user_id).order_by(ReminderSetting.reminder_date.asc()).all()

