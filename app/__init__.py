import os
import logging
from flask import Flask, jsonify, request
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

    # Register blueprints
    from app.routes.main_routes import main_bp
    app.register_blueprint(main_bp)

    # Register centralized error handlers
    register_error_handlers(app)

    # Register CLI commands
    register_cli_commands(app)

    return app


def register_error_handlers(app: Flask):
    """Register custom error handlers for database connection and query exceptions."""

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
