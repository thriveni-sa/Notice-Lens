"""
Category Model for NoticeLens.
Defines academic and administrative classification categories for notices.
"""
from typing import Dict, Any, Optional
from app import db


class Category(db.Model):
    """Notice classification category entity (e.g. Examinations, Placements, Events)."""
    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    category_name = db.Column(db.String(100), unique=True, nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)

    # Relationships
    notices = db.relationship(
        "Notice",
        back_populates="category",
        lazy="dynamic"
    )

    def __init__(self, category_name: str, description: Optional[str] = None):
        self.category_name = category_name.strip()
        self.description = description.strip() if description else None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize category to dictionary."""
        return {
            "id": self.id,
            "category_name": self.category_name,
            "description": self.description,
            "notice_count": self.notices.count() if hasattr(self.notices, "count") else 0
        }

    def __repr__(self) -> str:
        return f"<Category id={self.id} name='{self.category_name}'>"

