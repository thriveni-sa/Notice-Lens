import os
from app import create_app

# Instantiate the Flask application via factory pattern
env_name = os.getenv("FLASK_ENV", "development")
app = create_app(config_name=env_name)

if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "1").lower() in ("1", "true", "yes")

    print(f" * Starting NoticeLens Platform in '{env_name}' mode")
    print(f" * Listening on http://{host}:{port}/")
    app.run(host=host, port=port, debug=debug)
