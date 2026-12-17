# Plan 05-01 Summary: Flask Serverless Compatibility, ProxyFix, HTTPS & External URLs

**Executed:** 2026-12-16
**Status:** Complete

## Changes Implemented
1. **`config.py`**:
   - Added `is_vercel_runtime()` detecting `VERCEL` or `VERCEL_ENV`.
   - Added `_default_upload_folder()` resolving `UPLOAD_FOLDER` to `<temp>/noticelens_uploads` on Vercel serverless runtimes (`BASE_DIR / "uploads"` locally).
   - Added `APP_BASE_URL` configuration reading `os.getenv("APP_BASE_URL")`.
   - Defaulted `SESSION_COOKIE_SECURE` and `PREFERRED_URL_SCHEME = "https"` for `ProductionConfig` and Vercel serverless runtimes while respecting explicit environment overrides and preserving local HTTP development cookies.
   - Updated `ProductionConfig.SQLALCHEMY_DATABASE_URI` to use `sqlite:///<temp>/noticelens_supabase_unused.db` when `USE_SUPABASE_BACKEND` or Vercel runtime is active so no MySQL socket/port connection is attempted.

2. **`app/__init__.py`**:
   - Added dynamic serverless runtime configuration checks inside `create_app()` (preserving `TestingConfig` test isolation).
   - Guarded `os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)` with an `OSError` fallback to `<temp>/noticelens_uploads`.
   - Wrapped `app.wsgi_app` with `werkzeug.middleware.proxy_fix.ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)`.
   - Guarded `_ensure_user_profile_columns(app)` to skip SQLAlchemy engine/table inspection when `USE_SUPABASE_BACKEND` is enabled.

3. **`app/routes/main_routes.py`**:
   - Added `_external_url(endpoint, **values)` helper prioritizing configured `APP_BASE_URL` (e.g., `https://noticelens.vercel.app`) with fallback to proxy-aware `url_for(endpoint, _external=True, **values)`.
   - Updated registration email confirmation, password reset redirect, Google OAuth callback fallback, and admin student welcome credential email links to use `_external_url()`.
