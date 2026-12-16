"""
Supabase Client Factory & Connectivity Utilities for NoticeLens.

Provides strictly separated client builders:
- Anon / Publishable client for unauthenticated auth calls & public published reads
- User-JWT client so Postgres RLS and Storage RLS execute under the caller's JWT
- Backend-only service-role client strictly for privileged administrative operations
"""
import os
import logging
from typing import Any, Dict, Optional, Tuple
from flask import current_app, has_app_context
from supabase import Client, ClientOptions, create_client

logger = logging.getLogger(__name__)


def _resolve_setting(key: str, default: str = "") -> str:
    """Resolve configuration value from active Flask app config or environment."""
    if has_app_context():
        val = current_app.config.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return (os.getenv(key) or default).strip()


def get_supabase_settings() -> Tuple[str, str, str, str]:
    """Return (url, publishable_key, service_role_key, storage_bucket)."""
    url = _resolve_setting("SUPABASE_URL")
    publishable_key = _resolve_setting("SUPABASE_PUBLISHABLE_KEY") or _resolve_setting("SUPABASE_ANON_KEY")
    service_role_key = _resolve_setting("SUPABASE_SERVICE_ROLE_KEY")
    bucket = _resolve_setting("SUPABASE_STORAGE_BUCKET", "notice-documents") or "notice-documents"
    return url, publishable_key, service_role_key, bucket


def is_supabase_configured(require_service_role: bool = False) -> bool:
    """Return True when required Supabase URL and API keys are present."""
    url, pub_key, service_key, _ = get_supabase_settings()
    if not url or not pub_key:
        return False
    if require_service_role and not service_key:
        return False
    return True


def is_supabase_backend_enabled() -> bool:
    """Return True when Supabase cloud backend mode is enabled and configured."""
    if has_app_context():
        flag = bool(current_app.config.get("USE_SUPABASE_BACKEND", False))
    else:
        flag = os.getenv("USE_SUPABASE_BACKEND", "False").lower() in ("true", "1", "yes")
    return flag and is_supabase_configured()


def get_supabase_anon_client() -> Client:
    """Create a stateless Supabase client using the publishable/anon key."""
    url, pub_key, _, _ = get_supabase_settings()
    if not url or not pub_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY must be configured.")

    options = ClientOptions(
        auto_refresh_token=False,
        persist_session=False,
    )
    return create_client(url, pub_key, options=options)


def get_supabase_user_client(access_token: str) -> Client:
    """
    Create a stateless Supabase client scoped to an authenticated user's JWT.
    Postgres and Storage RLS policies evaluate under this user's auth.uid().
    """
    token = (access_token or "").strip()
    if not token:
        raise ValueError("A valid Supabase user access token is required.")

    url, pub_key, _, _ = get_supabase_settings()
    if not url or not pub_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY must be configured.")

    options = ClientOptions(
        auto_refresh_token=False,
        persist_session=False,
        headers={"Authorization": f"Bearer {token}"},
    )
    client = create_client(url, pub_key, options=options)
    client.postgrest.auth(token)
    return client


def get_supabase_admin_client() -> Client:
    """
    Create a backend-only Supabase client using the service_role key (bypasses RLS).
    Never expose this client or its key to frontend templates, browsers, or public endpoints.
    """
    url, _, service_key, _ = get_supabase_settings()
    if not url or not service_key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be configured for privileged backend operations."
        )

    options = ClientOptions(
        auto_refresh_token=False,
        persist_session=False,
    )
    return create_client(url, service_key, options=options)


def check_supabase_connection() -> Dict[str, Any]:
    """Run a lightweight connectivity check against Supabase PostgREST without exposing secrets."""
    url, pub_key, service_key, bucket = get_supabase_settings()
    result: Dict[str, Any] = {
        "configured": bool(url and pub_key),
        "service_role_configured": bool(service_key),
        "storage_bucket": bucket,
        "reachable": False,
        "categories_seeded": 0,
    }
    if not result["configured"]:
        return result

    try:
        client = get_supabase_anon_client()
        resp = client.table("categories").select("id").execute()
        rows = getattr(resp, "data", None) or []
        result["reachable"] = True
        result["categories_seeded"] = len(rows)
    except Exception as exc:
        logger.warning("Supabase connectivity check failed: %s", exc)
        result["error"] = "Unable to reach Supabase project."
    return result
