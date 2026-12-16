import os
from pathlib import Path
from dotenv import load_dotenv

# Base directory of the project
BASE_DIR = Path(__file__).resolve().parent

# Load environment variables from .env file
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base application configuration."""
    SECRET_KEY = os.getenv("SECRET_KEY", "noticelens-default-secret-key-change-in-production")
    
    # App Information
    APP_NAME = "NoticeLens"
    APP_VERSION = "1.0.0"

    # Uploads Configuration
    UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", str(BASE_DIR / "uploads"))
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", 16 * 1024 * 1024))  # 16 MB
    ALLOWED_EXTENSIONS = set(os.getenv("ALLOWED_EXTENSIONS", "pdf,png,jpg,jpeg").split(","))

    # MySQL Database Settings
    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_PORT = os.getenv("DB_PORT", "3306")
    DB_NAME = os.getenv("DB_NAME", "noticelens_db")
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    USE_SQLITE_DEV_FALLBACK = os.getenv("USE_SQLITE_DEV_FALLBACK", "False").lower() in ("true", "1", "yes")

    # SQLAlchemy Configuration
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Supabase Cloud Backend Configuration
    SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
    SUPABASE_PUBLISHABLE_KEY = (
        os.getenv("SUPABASE_PUBLISHABLE_KEY")
        or os.getenv("SUPABASE_ANON_KEY")
        or ""
    ).strip()
    SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    SUPABASE_STORAGE_BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "notice-documents").strip() or "notice-documents"
    USE_SUPABASE_BACKEND = os.getenv("USE_SUPABASE_BACKEND", "False").lower() in ("true", "1", "yes")

    # Session & Security Settings
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "False").lower() in ("true", "1", "yes")
    PERMANENT_SESSION_LIFETIME = int(os.getenv("SESSION_LIFETIME_SECONDS", 86400 * 7))  # 7 days
    CSRF_ENABLED = os.getenv("CSRF_ENABLED", "True").lower() in ("true", "1", "yes")

    @classmethod
    def get_database_uri(cls) -> str:
        """Construct the database URI for MySQL or fallback to SQLite."""
        if cls.USE_SQLITE_DEV_FALLBACK:
            # Safe local fallback for Phase 1 verification without requiring a live MySQL daemon
            db_path = BASE_DIR / "noticelens_dev.db"
            return f"sqlite:///{db_path}"

        # Standard MySQL PyMySQL connection string
        password_part = f":{cls.DB_PASSWORD}" if cls.DB_PASSWORD else ""
        return (
            f"mysql+pymysql://{cls.DB_USER}{password_part}@"
            f"{cls.DB_HOST}:{cls.DB_PORT}/{cls.DB_NAME}?charset=utf8mb4"
        )


class DevelopmentConfig(Config):
    """Development environment configuration."""
    DEBUG = True
    ENV = "development"

    @property
    def SQLALCHEMY_DATABASE_URI(self):
        return self.get_database_uri()


class TestingConfig(Config):
    """Testing environment configuration."""
    TESTING = True
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    CSRF_ENABLED = False
    USE_SUPABASE_BACKEND = False


class ProductionConfig(Config):
    """Production environment configuration."""
    DEBUG = False
    ENV = "production"

    @property
    def SQLALCHEMY_DATABASE_URI(self):
        # Production strictly enforces MySQL
        password_part = f":{self.DB_PASSWORD}" if self.DB_PASSWORD else ""
        return (
            f"mysql+pymysql://{self.DB_USER}{password_part}@"
            f"{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}?charset=utf8mb4"
        )


config = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
