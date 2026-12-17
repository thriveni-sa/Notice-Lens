# Plan 05-02 Summary: Vercel Entrypoint, Static CDN Mirror, Clean Requirements & Testing

**Executed:** 2026-12-16
**Status:** Complete

## Changes Implemented
1. **Vercel Entrypoint & Runtime Configuration**:
   - Created root `index.py` exporting `app = create_app(config_name=...)` (defaulting to `"production"` on Vercel) without creating a second Flask application.
   - Created `pyproject.toml` (`name = "noticelens"`, `requires-python = "==3.13.*"`) and `.python-version` (`3.13`).
   - Created `vercel.json` with `functions.index.py.maxDuration = 30`, dynamic route rewrite `"/((?!static/|sw\\.js).*)" -> "/index.py"`, `Service-Worker-Allowed: /` + `Cache-Control: no-cache` on `/sw.js`, and CDN caching headers on `/static/(.*)`.

2. **Static Assets & Clean Dependencies**:
   - Mirrored all `app/static/` assets (`css/style.css`, `js/main.js`, `js/sw.js`, `images/*.svg`) into `public/static/` and `app/static/js/sw.js` into `public/sw.js` preserving existing `/static/...` and `/sw.js` URL paths without modifying UI templates.
   - Cleaned production `requirements.txt` by removing local standalone WSGI runners (`waitress`, `gunicorn`) and moved them into `requirements-dev.txt`.
   - Added `.vercelignore` excluding `.env`, `.env.*`, `.git/`, `.planning/`, `tests/`, `.venv*`, local SQLite DB files, and dev tooling.
   - Updated `.env.example` with safe placeholder values for every environment variable read by the application (`SUPABASE_*`, `SECRET_KEY`, `APP_BASE_URL`, `SESSION_*`, `UPLOAD_*`, optional OAuth/SMTP, and legacy local DB fallback vars).

3. **Automated Verification**:
   - Added `tests/test_vercel_deployment.py` (6/6 passing) validating WSGI entrypoint, `vercel.json`, `pyproject.toml`, `.python-version`, production dependencies, simulated Vercel HTTPS + `ProxyFix` + `/tmp` storage + Supabase SQLite guard + `APP_BASE_URL` link generation, static byte parity, and secret exclusions.
   - Executed `tests.test_vercel_deployment` alongside 12 offline regression test modules (`123 tests ... OK`, 0 failures).
