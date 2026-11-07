"""
Main Route Handlers for NoticeLens.
Provides landing page, health check, system diagnostics, and notice preview endpoints.
"""
from datetime import datetime, timezone
from flask import Blueprint, render_template, jsonify, current_app
from sqlalchemy.exc import SQLAlchemyError
from app import db
from app.models import User, Category, Notice, SavedNotice, ReminderSetting

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Render the NoticeLens landing page."""
    app_info = {
        "name": current_app.config.get("APP_NAME", "NoticeLens"),
        "version": current_app.config.get("APP_VERSION", "1.0.0"),
        "environment": current_app.config.get("ENV", "development"),
        "database_backend": "MySQL (PyMySQL driver configured)"
    }
    return render_template("index.html", app_info=app_info)


@main_bp.route("/api/health", methods=["GET"])
def health_check():
    """Health check endpoint to verify frontend-backend communication."""
    return jsonify({
        "status": "healthy",
        "service": "NoticeLens Intelligence Platform",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "phase": "Phase 2 - Database Architecture Ready"
    }), 200


@main_bp.route("/api/status", methods=["GET"])
def system_status():
    """Returns runtime database and service status."""
    db_uri = current_app.config.get("SQLALCHEMY_DATABASE_URI", "")
    dialect = db_uri.split(":")[0] if ":" in db_uri else "not configured"

    # Query table counts safely
    db_connected = False
    counts = {}
    try:
        db.session.execute(db.text("SELECT 1"))
        db_connected = True
        counts = {
            "users": User.query.count(),
            "categories": Category.query.count(),
            "notices": Notice.query.count(),
            "saved_notices": SavedNotice.query.count(),
            "reminder_settings": ReminderSetting.query.count()
        }
    except SQLAlchemyError:
        db.session.rollback()
        db_connected = False

    return jsonify({
        "app_name": current_app.config.get("APP_NAME", "NoticeLens"),
        "environment": current_app.config.get("ENV", "development"),
        "database_dialect": dialect,
        "database_connected": db_connected,
        "database_counts": counts,
        "upload_folder_configured": bool(current_app.config.get("UPLOAD_FOLDER")),
        "max_upload_size_mb": current_app.config.get("MAX_CONTENT_LENGTH", 0) / (1024 * 1024),
        "status": "operational"
    }), 200


@main_bp.route("/api/categories", methods=["GET"])
def get_categories():
    """List notice categories."""
    try:
        categories = Category.query.order_by(Category.category_name.asc()).all()
        return jsonify({
            "success": True,
            "count": len(categories),
            "data": [c.to_dict() for c in categories]
        }), 200
    except SQLAlchemyError as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500


@main_bp.route("/api/notices", methods=["GET"])
def get_notices():
    """List published notices for preview."""
    try:
        notices = Notice.query.filter_by(status=Notice.STATUS_PUBLISHED).order_by(Notice.created_at.desc()).all()
        return jsonify({
            "success": True,
            "count": len(notices),
            "data": [n.to_dict() for n in notices]
        }), 200
    except SQLAlchemyError as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
