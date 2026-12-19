import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from app import create_app
from app.routes.main_routes import _external_url

BASE_DIR = Path(__file__).resolve().parent.parent


class VercelDeploymentTests(unittest.TestCase):
    """Verify NoticeLens is properly configured for Vercel native Flask/Python deployment."""

    def test_index_entrypoint_exposes_single_flask_app(self):
        import index

        self.assertIsInstance(index.app, Flask)
        self.assertIsInstance(index.app.wsgi_app, ProxyFix)
        endpoints = set(index.app.view_functions.keys())
        for required_ep in (
            "main.index",
            "main.health_check",
            "main.student_login_page",
            "main.admin_dashboard",
            "main.student_dashboard",
            "main.service_worker_js",
        ):
            self.assertIn(required_ep, endpoints)

    def test_vercel_config_and_python_version_files(self):
        vercel_cfg = json.loads((BASE_DIR / "vercel.json").read_text(encoding="utf-8"))
        # Zero-config Flask preset uses root index.py automatically; avoid invalid
        # functions patterns or /index.py negative-lookahead rewrites that break Vercel builds.
        self.assertNotIn("functions", vercel_cfg)
        self.assertNotIn("rewrites", vercel_cfg)

        headers_map = {h["source"]: h["headers"] for h in vercel_cfg.get("headers", [])}
        self.assertIn("/sw.js", headers_map)
        self.assertTrue(
            any(item.get("key") == "Service-Worker-Allowed" and item.get("value") == "/" for item in headers_map["/sw.js"])
        )
        self.assertIn("/static/(.*)", headers_map)

        pyproject = (BASE_DIR / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('name = "noticelens"', pyproject)
        self.assertIn('requires-python = ">=3.13,<3.14"', pyproject)
        self.assertIn("dependencies = [", pyproject)
        for dep in ("Flask>=", "Werkzeug>=", "supabase>=", "pypdf>=", "Pillow>=", "Flask-SQLAlchemy>="):
            self.assertIn(dep, pyproject)
        self.assertEqual((BASE_DIR / ".python-version").read_text(encoding="utf-8").strip(), "3.13")

    def test_requirements_production_clean(self):
        prod_reqs = (BASE_DIR / "requirements.txt").read_text(encoding="utf-8").lower()
        for expected in ("flask>=", "werkzeug>=", "supabase>=", "pypdf>=", "pillow>="):
            self.assertIn(expected, prod_reqs)
        self.assertNotIn("waitress", prod_reqs)
        self.assertNotIn("gunicorn", prod_reqs)

        dev_reqs = (BASE_DIR / "requirements-dev.txt").read_text(encoding="utf-8").lower()
        self.assertIn("-r requirements.txt", dev_reqs)
        self.assertIn("waitress", dev_reqs)

    def test_vercel_serverless_env_config_and_proxy(self):
        env_overrides = {
            "VERCEL": "1",
            "VERCEL_ENV": "production",
            "USE_SUPABASE_BACKEND": "True",
            "APP_BASE_URL": "https://noticelens.vercel.app",
            "UPLOAD_FOLDER": "",
            "SECRET_KEY": "vercel-unit-test-secret-key",
        }
        # Ensure SESSION_COOKIE_SECURE isn't forced to False during simulation
        cleaned_env = {k: v for k, v in os.environ.items() if k != "SESSION_COOKIE_SECURE"}
        cleaned_env.update(env_overrides)

        with patch.dict(os.environ, cleaned_env, clear=True):
            app = create_app("production")
            self.assertTrue(app.config["SESSION_COOKIE_SECURE"])
            self.assertEqual(app.config["PREFERRED_URL_SCHEME"], "https")
            self.assertTrue(app.config["USE_SUPABASE_BACKEND"])
            self.assertTrue(app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite:///"))
            self.assertIn(tempfile.gettempdir(), app.config["UPLOAD_FOLDER"])
            self.assertEqual(app.config["APP_BASE_URL"], "https://noticelens.vercel.app")

            with app.test_request_context(
                "/",
                headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "notice-lens.vercel.app"},
            ):
                self.assertEqual(_external_url("main.student_login_page"), "https://noticelens.vercel.app/login/student")

            # Fallback to reverse-proxy headers when APP_BASE_URL is empty
            os.environ["APP_BASE_URL"] = ""
            app.config["APP_BASE_URL"] = ""
            client = app.test_client()
            resp = client.get(
                "/api/health",
                headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "notice-lens.vercel.app"},
            )
            self.assertEqual(resp.status_code, 200)
            home_resp = client.get(
                "/",
                headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "notice-lens.vercel.app"},
            )
            self.assertEqual(home_resp.status_code, 200)

    def test_vercel_auto_enables_supabase_and_reports_non_secret_health_flags(self):
        env_overrides = {
            "VERCEL": "1",
            "VERCEL_ENV": "production",
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_unit_test_placeholder",
            "SECRET_KEY": "vercel-unit-test-secret-key",
        }
        cleaned_env = {
            k: v for k, v in os.environ.items()
            if k not in ("USE_SUPABASE_BACKEND", "SUPABASE_SERVICE_ROLE_KEY")
        }
        cleaned_env.update(env_overrides)

        with patch.dict(os.environ, cleaned_env, clear=True):
            app = create_app("production")
            app.config["SUPABASE_URL"] = "https://example.supabase.co"
            app.config["SUPABASE_PUBLISHABLE_KEY"] = "sb_publishable_unit_test_placeholder"
            app.config["SUPABASE_SERVICE_ROLE_KEY"] = ""
            self.assertTrue(app.config["USE_SUPABASE_BACKEND"])
            client = app.test_client()
            resp = client.get("/api/health")
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            cfg = payload.get("config", {})
            self.assertTrue(cfg["vercel_runtime"])
            self.assertTrue(cfg["supabase_url_set"])
            self.assertTrue(cfg["supabase_publishable_key_set"])
            self.assertTrue(cfg["supabase_backend_enabled"])
            self.assertFalse(cfg["supabase_service_role_set"])
            self.assertNotIn("sb_publishable_unit_test_placeholder", resp.get_data(as_text=True))

        # When Supabase keys are missing on Vercel, error message must guide Vercel env setup (not MySQL).
        missing_env = {
            k: v for k, v in os.environ.items()
            if k not in ("USE_SUPABASE_BACKEND", "SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY")
        }
        missing_env.update({"VERCEL": "1", "VERCEL_ENV": "production", "SECRET_KEY": "vercel-unit-test-secret-key"})
        with patch.dict(os.environ, missing_env, clear=True):
            app_missing = create_app("production")
            app_missing.config["USE_SUPABASE_BACKEND"] = False
            app_missing.config["SUPABASE_URL"] = ""
            app_missing.config["SUPABASE_PUBLISHABLE_KEY"] = ""
            app_missing.config["SUPABASE_SERVICE_ROLE_KEY"] = ""
            client_missing = app_missing.test_client()
            resp_home = client_missing.get("/")
            self.assertEqual(resp_home.status_code, 503)
            body = resp_home.get_data(as_text=True)
            self.assertIn("SUPABASE_URL", body)
            self.assertNotIn("MySQL", body)

    def test_public_static_parity(self):
        app_static = BASE_DIR / "app" / "static"
        pub_static = BASE_DIR / "public" / "static"
        src_files = sorted(p.relative_to(app_static) for p in app_static.rglob("*") if p.is_file())
        self.assertGreater(len(src_files), 0)
        for rel in src_files:
            pub_file = pub_static / rel
            self.assertTrue(pub_file.exists(), f"Missing mirrored static asset: {pub_file}")
            self.assertEqual((app_static / rel).read_bytes(), pub_file.read_bytes(), f"Mismatch for {rel}")

        self.assertEqual(
            (app_static / "js" / "sw.js").read_bytes(),
            (BASE_DIR / "public" / "sw.js").read_bytes(),
        )

    def test_env_and_vercelignore_security(self):
        vercelignore = (BASE_DIR / ".vercelignore").read_text(encoding="utf-8")
        for pat in (".env", ".env.*", "tests/", "instance/", ".planning/"):
            self.assertIn(pat, vercelignore)

        env_example = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
        for var_name in (
            "SUPABASE_URL",
            "SUPABASE_PUBLISHABLE_KEY",
            "SUPABASE_SERVICE_ROLE_KEY",
            "SECRET_KEY",
            "USE_SUPABASE_BACKEND",
            "APP_BASE_URL",
        ):
            self.assertIn(var_name, env_example)
        self.assertNotIn("eyJhbGci", env_example)
        self.assertNotIn("sb_secret_", env_example)


if __name__ == "__main__":
    unittest.main()
