# Phase 5: Vercel Deployment Preparation & Final Verification — Context

**Gathered:** 2026-12-16
**Status:** Ready for execution

## Goal
Prepare the existing **NoticeLens** Flask + Supabase application for production deployment on **Vercel** using Vercel's native Python/Flask support (`index.py` + `pyproject.toml` Python 3.13 + `vercel.json` + `public/` static CDN assets) without creating a second Flask application, breaking local development (`./make dev`), altering the UI, or exposing `.env` secrets.

## Architectural & Security Decisions (Locked)

1. **Single Flask Application Entrypoint (`index.py`):**
   - Create root-level `index.py` importing `create_app` from `app` and exposing top-level `app` WSGI instance (`app = create_app(...)`).
   - Do not create a second `Flask(__name__)` instance anywhere.
   - Default `FLASK_ENV` to `"production"` when running on Vercel (`VERCEL` or `VERCEL_ENV` set), preserving `"development"` locally.

2. **Serverless Read-Only Filesystem & Database Guard:**
   - Vercel Lambda filesystem (`/var/task`) is read-only outside `/tmp`.
   - When `VERCEL` or `VERCEL_ENV` is set (and `UPLOAD_FOLDER` is not explicitly configured to `/tmp/...`), resolve `UPLOAD_FOLDER` to `/tmp/noticelens_uploads` (`Path(tempfile.gettempdir()) / "noticelens_uploads"`).
   - When `USE_SUPABASE_BACKEND=True` in `ProductionConfig`, point `SQLALCHEMY_DATABASE_URI` to `sqlite:////tmp/noticelens_supabase_unused.db` instead of trying to connect to `localhost:3306` MySQL, and skip `_ensure_user_profile_columns()` inspection at startup.

3. **Reverse Proxy, HTTPS Cookies & Canonical External URLs:**
   - Wrap `app.wsgi_app` with Werkzeug `ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)` so `request.is_secure`, `request.url_root`, `request.remote_addr`, and `url_for(..., _external=True)` respect Vercel's TLS edge headers.
   - Default `SESSION_COOKIE_SECURE = True` and `PREFERRED_URL_SCHEME = "https"` on Vercel / `ProductionConfig` (unless explicitly overridden by `SESSION_COOKIE_SECURE=False`), keeping HTTP cookies functional on local `127.0.0.1` development.
   - Support `APP_BASE_URL` (e.g., `https://noticelens.vercel.app`) via `_external_url(endpoint, **values)` helper in `app/routes/main_routes.py` for registration confirmation links, password resets, admin student welcome emails, and OAuth fallback URLs.

4. **Static Assets via Vercel Edge CDN (`public/`):**
   - Mirror `app/static/` byte-for-byte into `public/static/` (`css/style.css`, `js/main.js`, `js/sw.js`, `images/*.svg`) and `app/static/js/sw.js` into `public/sw.js` so all existing `/static/...` and `/sw.js` URLs serve directly from Vercel CDN while preserving `app/static/` for local Flask development.
   - Configure `vercel.json` rewrites so static paths bypass Python serverless invocation cleanly and `/sw.js` sets `Service-Worker-Allowed: /`.

5. **Python 3.13 & Lean Runtime Dependencies:**
   - Add `pyproject.toml` targeting Python 3.13 (`requires-python = ">=3.13,<3.14"`) and project name `noticelens` (aligned with short `noticelens.vercel.app` Vercel domain).
   - Remove standalone WSGI servers (`waitress`, `gunicorn`) from production `requirements.txt` and move them into `requirements-dev.txt` (preserving `./make dev-waitress` locally).
   - Keep pure-Python PDF OCR (`pypdf`) and graceful image OCR fallback when `tesseract` binary is unavailable in serverless Linux.

6. **Secrets & Deployment Hygiene:**
   - Add `.vercelignore` excluding `.env`, `.env.*`, `.venv*`, `.git/`, `.planning/`, `tests/`, `uploads/`, `instance/`, `*.db`, `*.sqlite*`, `dev.py`, `Makefile`, `make.bat`, `requirements-dev.txt`, `schema.sql`.
   - Document every runtime environment variable discovered in code in `.env.example` with placeholders only.
