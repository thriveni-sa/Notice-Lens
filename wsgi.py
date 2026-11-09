"""
NoticeLens WSGI Production Entry Point.
Suitable for production deployment with Waitress (Windows/Cross-platform)
or Gunicorn (Linux/Docker).
"""
import os
from app import create_app

# Resolve deployment environment
env_name = os.getenv("FLASK_ENV", "production")
application = create_app(config_name=env_name)

# Provide 'app' alias for WSGI servers expecting 'app'
app = application

if __name__ == "__main__":
    from waitress import serve
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 5000))
    print(f" * Starting NoticeLens WSGI Server (Waitress) in '{env_name}' mode")
    print(f" * Serving production traffic at http://{host}:{port}/")
    serve(application, host=host, port=port, threads=6)

