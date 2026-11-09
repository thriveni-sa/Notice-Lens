"""
NoticeLens Data Models Module.
Exports all relational database models and SQLAlchemy instance.
"""
from app import db
from app.models.user import User
from app.models.category import Category
from app.models.notice import Notice
from app.models.saved_notice import SavedNotice
from app.models.reminder import ReminderSetting
from app.models.notification import Notification

__all__ = [
    "db",
    "User",
    "Category",
    "Notice",
    "SavedNotice",
    "ReminderSetting",
    "Notification"
]
