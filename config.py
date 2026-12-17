import os
import tempfile
from pathlib import Path
from dotenv import load_dotenv

# Base directory of the project
BASE_DIR = Path(__file__).resolve().parent

# Load environment variables from .env file
load_dotenv(BASE_DIR / ".env")


def is_vercel_runtime() -> bool:
    """Return True when running inside Vercel's serverless Python runtime."""
    return bool(os.getenv("VERCEL") or os.getenv("VERCEL_ENV"))


def _default_upload_folder() -> str:
    """Resolve upload directory, using /tmp on read-only serverless runtimes."""
    configured = os.getenv("UPLOAD_FOLDER", "").strip()
    if configured:
        return configured
    if is_vercel_runtime():
        return str(Path(tempfile.gettempdir()) / "noticelens_uploads")
    return str(BASE_DIR / "uploads")


def _default_session_cookie_secure(default_on_vercel: bool = True) -> bool:
    """Resolve SESSION_COOKIE_SECURE from env, defaulting to True in HTTPS serverless prod."""
    raw = os.getenv("SESSION_COOKIE_SECURE")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("true", "1", "yes")
    return is_vercel_runtime() if default_on_vercel else False


class Config:
    """Base application configuration."""
    SECRET_KEY = os.getenv("SECRET_KEY", "noticelens-default-secret-key-change-in-production")
    
    # App Information
    APP_NAME = "NoticeLens"
    APP_VERSION = "1.0.0"
    APP_BASE_URL = os.getenv("APP_BASE_URL", "").strip().rstrip("/")

    # Uploads Configuration
    UPLOAD_FOLDER = _default_upload_folder()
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
    SESSION_COOKIE_SECURE = _default_session_cookie_secure(default_on_vercel=True)
    PREFERRED_URL_SCHEME = "https" if is_vercel_runtime() else os.getenv("PREFERRED_URL_SCHEME", "http")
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
    PREFERRED_URL_SCHEME = "https"

    @property
    def SESSION_COOKIE_SECURE(self):
        raw = os.getenv("SESSION_COOKIE_SECURE")
        if raw is not None and raw.strip() != "":
            return raw.strip().lower() in ("true", "1", "yes")
        return True

    @property
    def SQLALCHEMY_DATABASE_URI(self):
        use_sb_raw = os.getenv("USE_SUPABASE_BACKEND")
        use_sb = (
            use_sb_raw.strip().lower() in ("true", "1", "yes")
            if use_sb_raw is not None and use_sb_raw.strip() != ""
            else bool(self.USE_SUPABASE_BACKEND)
        )
        if use_sb or is_vercel_runtime():
            # Vercel/Supabase production does not connect to a local MySQL daemon.
            unused_db = Path(tempfile.gettempdir()) / "noticelens_supabase_unused.db"
            return f"sqlite:///{unused_db}"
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
