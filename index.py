"""Vercel WSGI entry point for NoticeLens.

Exposes the single Flask application instance created by ``app.create_app``
without instantiating a second Flask application.
"""

import os
from app import create_app

_default_env = "production" if (os.getenv("VERCEL") or os.getenv("VERCEL_ENV")) else "development"
_config_name = os.getenv("FLASK_ENV", _default_env).strip() or _default_env

app = create_app(config_name=_config_name)
