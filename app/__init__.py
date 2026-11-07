import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from config import config

# Initialize database extension (ready for MySQL)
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

    return app
