"""
Phase 1 Unit & Configuration Tests for NoticeLens Supabase Client Foundation.
Verifies config loading, client factory isolation, JWT header injection, and safety guards.
"""
import os
import unittest
from unittest.mock import patch
from flask import Flask
from config import Config, TestingConfig
from app.services.supabase_client import (
    is_supabase_configured,
    get_supabase_anon_client,
    get_supabase_user_client,
    get_supabase_admin_client,
    check_supabase_connection,
)


class SupabaseClientConfigTestCase(unittest.TestCase):
    """Tests for Phase 1 Supabase client factory and environment configuration."""

    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.from_object(TestingConfig)

    def test_testing_config_disables_supabase_backend_by_default(self):
        self.assertFalse(TestingConfig.USE_SUPABASE_BACKEND)
        self.assertEqual(Config.SUPABASE_STORAGE_BUCKET, "notice-documents")

    def test_missing_credentials_raise_clear_errors(self):
        self.app.config["SUPABASE_URL"] = ""
        self.app.config["SUPABASE_PUBLISHABLE_KEY"] = ""
        self.app.config["SUPABASE_SERVICE_ROLE_KEY"] = ""

        with self.app.app_context(), patch.dict(os.environ, {}, clear=True):
            self.assertFalse(is_supabase_configured())
            with self.assertRaises(RuntimeError):
                get_supabase_anon_client()
            with self.assertRaises(RuntimeError):
                get_supabase_admin_client()

    def test_user_client_injects_bearer_jwt_and_never_uses_service_key(self):
        self.app.config["SUPABASE_URL"] = "https://example.supabase.co"
        self.app.config["SUPABASE_PUBLISHABLE_KEY"] = "sb_publishable_test_key"
        self.app.config["SUPABASE_SERVICE_ROLE_KEY"] = "sb_secret_should_not_be_used"

        with self.app.app_context():
            with self.assertRaises(ValueError):
                get_supabase_user_client("   ")

            client = get_supabase_user_client("user.jwt.token")
            self.assertEqual(client.supabase_key, "sb_publishable_test_key")
            self.assertEqual(client.options.headers.get("Authorization"), "Bearer user.jwt.token")
            self.assertEqual(client.options.headers.get("apiKey"), "sb_publishable_test_key")

    def test_admin_client_requires_service_role_key(self):
        self.app.config["SUPABASE_URL"] = "https://example.supabase.co"
        self.app.config["SUPABASE_PUBLISHABLE_KEY"] = "sb_publishable_test_key"
        self.app.config["SUPABASE_SERVICE_ROLE_KEY"] = ""

        with self.app.app_context(), patch.dict(os.environ, {"SUPABASE_SERVICE_ROLE_KEY": ""}):
            self.assertTrue(is_supabase_configured(require_service_role=False))
            self.assertFalse(is_supabase_configured(require_service_role=True))
            with self.assertRaises(RuntimeError):
                get_supabase_admin_client()

    def test_check_supabase_connection_never_leaks_keys(self):
        self.app.config["SUPABASE_URL"] = ""
        self.app.config["SUPABASE_PUBLISHABLE_KEY"] = ""
        self.app.config["SUPABASE_SERVICE_ROLE_KEY"] = "super_secret_key_123"

        with self.app.app_context(), patch.dict(os.environ, {}, clear=True):
            status = check_supabase_connection()
            self.assertFalse(status["configured"])
            self.assertNotIn("super_secret_key_123", str(status))


if __name__ == "__main__":
    unittest.main()
