import os
import logging
from flask import Flask, jsonify, request, session, g, render_template, abort
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.exc import SQLAlchemyError, IntegrityError, OperationalError
from config import config

# Configure logger
logger = logging.getLogger(__name__)

# Initialize database extension
db = SQLAlchemy()


def create_app(config_name=None):
    """Application factory for NoticeLens."""
    if config_name is None:
        config_name = os.getenv("FLASK_ENV", "development")

    app = Flask(__name__)

    # Load configuration
    cfg = config.get(config_name, config["default"])()
    app.config.from_object(cfg)

    # In case SQLALCHEMY_DATABASE_URI is dynamic property from the config class
    if not app.config.get("SQLALCHEMY_DATABASE_URI") and hasattr(cfg, "SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = cfg.SQLALCHEMY_DATABASE_URI

    # Ensure upload directory exists
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    # Initialize extensions
    db.init_app(app)

    # Ensure optional profile columns exist on pre-existing dev databases
    _ensure_user_profile_columns(app)

    # Register blueprints
    from app.routes.main_routes import main_bp
    app.register_blueprint(main_bp)

    # Register session & security request hooks
    register_security_hooks(app)

    # Register centralized error handlers
    register_error_handlers(app)

    # Register CLI commands
    register_cli_commands(app)

    return app


def _ensure_user_profile_columns(app: Flask) -> None:
    """Idempotently add optional profile columns to existing users tables without data loss."""
    from sqlalchemy import inspect, text

    try:
        with app.app_context():
            inspector = inspect(db.engine)
            if not inspector.has_table("users"):
                return
            existing_cols = {col["name"] for col in inspector.get_columns("users")}
            migrations = [
                ("student_id", "VARCHAR(50)"),
                ("phone", "VARCHAR(30)"),
                ("designation", "VARCHAR(100)"),
                ("avatar_filename", "VARCHAR(255)"),
                ("last_login_at", "DATETIME"),
                ("is_active", "BOOLEAN NOT NULL DEFAULT 1"),
                ("section", "VARCHAR(20)"),
                ("current_semester", "VARCHAR(50)"),
                ("in_app_alerts_enabled", "BOOLEAN NOT NULL DEFAULT 1"),
                ("email_notifications_enabled", "BOOLEAN NOT NULL DEFAULT 1"),
                ("theme_preference", "VARCHAR(20) NOT NULL DEFAULT 'light'"),
            ]
            for col_name, col_type in migrations:
                if col_name not in existing_cols:
                    db.session.execute(text(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}"))
            db.session.commit()
    except Exception as exc:
        logger.debug("Optional user column check skipped: %s", exc)


def register_security_hooks(app: Flask):
    """Register before_request and context processors for authentication and CSRF."""
    from app.models.user import User
    from app.utils.security import generate_csrf_token, verify_csrf_token

    @app.before_request
    def load_logged_in_user():
        """Load the authenticated user into flask.g for the current request lifecycle."""
        user_id = session.get("user_id")
        if user_id is None:
            g.current_user = None
        else:
            g.current_user = db.session.get(User, user_id)
            if g.current_user is None:
                # User was removed from DB; invalidate stale session
                session.clear()

    @app.before_request
    def csrf_protection():
        """Enforce CSRF synchronizer token verification on state-changing requests."""
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            # Check if CSRF is enabled in active configuration
            csrf_enabled = app.config.get("CSRF_ENABLED", True) and app.config.get("WTF_CSRF_ENABLED", True)
            if csrf_enabled:
                token = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
                if not verify_csrf_token(token):
                    logger.warning("CSRF validation failure on %s %s from IP %s",
                                   request.method, request.path, request.remote_addr)
                    if request.path.startswith("/api/") or request.is_json:
                        return jsonify({
                            "error": "Bad Request",
                            "message": "CSRF token missing or invalid."
                        }), 400
                    abort(400, description="CSRF validation failed: token missing or invalid.")

    @app.after_request
    def apply_security_headers(response):
        """Attach baseline HTTP security headers without breaking assets or embeds."""
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.context_processor
    def inject_auth_and_csrf():
        """Expose current_user and csrf_token generator globally to all Jinja templates."""
        return {
            "current_user": getattr(g, "current_user", None),
            "csrf_token": generate_csrf_token
        }


def register_error_handlers(app: Flask):
    """Register custom error handlers for HTTP and database exceptions."""

    @app.errorhandler(400)
    def handle_bad_request(error):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({
                "error": "Bad Request",
                "message": getattr(error, "description", "Bad Request")
            }), 400
        return getattr(error, "description", "Bad Request"), 400

    @app.errorhandler(401)
    def handle_unauthorized(error):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({
                "error": "Unauthorized",
                "message": "Authentication is required to access this resource."
            }), 401
        return "Authentication is required.", 401

    @app.errorhandler(403)
    def handle_forbidden(error):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({
                "error": "Forbidden",
                "message": "Access Denied: Administrative privileges required."
            }), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def handle_not_found(error):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({
                "error": "Not Found",
                "message": "The requested resource could not be found."
            }), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def handle_request_entity_too_large(error):
        max_mb = int(app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024) // (1024 * 1024))
        msg = f"Uploaded file exceeds the maximum allowed size of {max_mb} MB."
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({"error": "Payload Too Large", "message": msg}), 413
        return msg, 413

    @app.errorhandler(IntegrityError)
    def handle_integrity_error(error):
        db.session.rollback()
        logger.error("Database integrity violation: %s", error)
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({
                "error": "Conflict",
                "message": "A database constraint was violated (duplicate record or invalid foreign key)."
            }), 409
        return "Database conflict error. A duplicate record was detected.", 409

    @app.errorhandler(OperationalError)
    def handle_operational_error(error):
        db.session.rollback()
        logger.critical("Database operational error (connection refused / timeout): %s", error)
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({
                "error": "Service Unavailable",
                "message": "Unable to communicate with the database server. Please verify MySQL service status."
            }), 503
        return "Database service unavailable. Please check MySQL server connectivity.", 503

    @app.errorhandler(SQLAlchemyError)
    def handle_sqlalchemy_error(error):
        db.session.rollback()
        logger.error("Database query error: %s", error)
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({
                "error": "Internal Server Error",
                "message": "An unexpected database error occurred."
            }), 500
        return "An unexpected database error occurred.", 500


def register_cli_commands(app: Flask):
    """Register Flask CLI commands for database operations."""

    @app.cli.command("init-db")
    def init_db_command():
        """Initialize database tables and seed default data."""
        from init_db import initialize_database
        success = initialize_database(app)
        if success:
            print("✔ Database initialized and seeded successfully.")
        else:
            print("✘ Database initialization encountered an error.")
