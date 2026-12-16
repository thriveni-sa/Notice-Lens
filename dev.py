"""
Unified Development Runner for NoticeLens (Frontend + Backend in one go).
Automatically wires local virtual-environment packages, verifies database tables,
and starts the Flask web server serving both UI templates/assets and backend APIs.
"""
import argparse
import ctypes
import glob
import os
import socket
import sys
import unittest
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _bootstrap_venv_packages() -> None:
    """Ensure local .venv site-packages are importable even if .venv wrapper paths are stale."""
    candidates = [
        BASE_DIR / ".venv" / "Lib" / "site-packages",
        *[Path(p) for p in glob.glob(str(BASE_DIR / ".venv" / "lib" / "python*" / "site-packages"))],
    ]
    for site_dir in candidates:
        if site_dir.is_dir():
            path_str = str(site_dir)
            if path_str not in sys.path:
                sys.path.insert(0, path_str)


def _is_port_available(host: str, port: int) -> bool:
    """Return True if TCP host:port is free to bind."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) != 0


def _enable_windows_ansi() -> bool:
    """Enable Virtual Terminal Processing on Windows consoles for ANSI colors."""
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        enable_vt = 0x0004
        enabled_any = False
        for handle_id in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            handle = kernel32.GetStdHandle(handle_id)
            if handle in (0, -1):
                continue
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                if kernel32.SetConsoleMode(handle, mode.value | enable_vt):
                    enabled_any = True
        return enabled_any
    except Exception:
        return False


def _supports_color() -> bool:
    """Return True if stdout supports ANSI color escape sequences."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR", "").strip().lower() in ("1", "true", "yes"):
        _enable_windows_ansi()
        return True
    if os.environ.get("TERM") == "dumb":
        return False
    if not (hasattr(sys.stdout, "isatty") and sys.stdout.isatty()):
        return False
    return _enable_windows_ansi() or ("WT_SESSION" in os.environ) or ("TERM_PROGRAM" in os.environ)


def _style(text: str, ansi_code: str, enabled: bool) -> str:
    """Wrap text in an ANSI SGR sequence when terminal styling is enabled."""
    return f"\033[{ansi_code}m{text}\033[0m" if enabled else text


def run_dev_server(host: str, port: int, use_reloader: bool, use_waitress: bool) -> int:
    """Verify DB tables safely and launch unified NoticeLens frontend + backend server."""
    _bootstrap_venv_packages()

    is_reloader_child = os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    if not is_reloader_child and not _is_port_available(host, port):
        print(
            f"[NoticeLens] Error: Port {port} on {host} is already in use.\n"
            f"Stop the process using port {port} or pass another port: make dev PORT=5083",
            file=sys.stderr,
        )
        return 1

    os.environ.setdefault("FLASK_ENV", "development")
    from app import create_app, db

    color_enabled = _supports_color()
    if color_enabled and not use_waitress:
        try:
            import werkzeug.serving
            werkzeug.serving._log_add_style = True
        except Exception:
            pass

    app = create_app("development")
    if not is_reloader_child:
        with app.app_context():
            db.create_all()

        base_url = f"http://{host}:{port}"
        divider = _style("=" * 64, "90", color_enabled)
        title = _style("  NoticeLens – Unified Frontend + Backend Dev Server", "1;36", color_enabled)
        links = [
            ("App URL", f"{base_url}/"),
            ("Student Register", f"{base_url}/register"),
            ("Portal Login", f"{base_url}/login"),
            ("Admin Dashboard", f"{base_url}/admin/dashboard"),
            ("Student Management", f"{base_url}/admin/students"),
            ("Student Dashboard", f"{base_url}/student/dashboard"),
            ("API Health Check", f"{base_url}/api/health"),
        ]
        print(divider)
        print(title)
        print(divider)
        for label, url in links:
            styled_url = _style(url, "4;96", color_enabled)
            print(f"  {label:<18} : {styled_url}")
        print(divider)

    if use_waitress:
        from waitress import serve
        serve(app, host=host, port=port)
    else:
        app.run(host=host, port=port, debug=True, use_reloader=use_reloader, threaded=True)
    return 0


def run_tests() -> int:
    """Discover and execute the full automated NoticeLens test suite."""
    _bootstrap_venv_packages()
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(BASE_DIR / "tests"), top_level_dir=str(BASE_DIR))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


def run_init_db() -> int:
    """Safely create tables and seed baseline categories/accounts if missing."""
    _bootstrap_venv_packages()
    import init_db
    return 0 if init_db.initialize_database() else 1


def run_health_check(host: str, port: int) -> int:
    """Verify the running NoticeLens server responds HTTP 200 on /api/health."""
    url = f"http://{host}:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            print(f"HTTP {resp.status} -> {body.strip()}")
            return 0 if resp.status == 200 else 1
    except Exception as exc:
        print(f"Health check failed for {url}: {exc}", file=sys.stderr)
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="NoticeLens unified development runner.")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"), help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=int(os.getenv("DEV_PORT", "5082")), help="Bind port (default: 5082)")
    parser.add_argument("--no-reload", action="store_true", help="Disable Flask auto-reloader")
    parser.add_argument("--waitress", action="store_true", help="Serve with Waitress WSGI instead of Flask reloader")
    parser.add_argument("--test", action="store_true", help="Run the full unit and E2E test suite")
    parser.add_argument("--init-db", action="store_true", help="Initialize database schema and seed baseline data")
    parser.add_argument("--health", action="store_true", help="Check /api/health on the running dev server")
    args = parser.parse_args()

    if args.test:
        return run_tests()
    if args.init_db:
        return run_init_db()
    if args.health:
        return run_health_check(args.host, args.port)
    return run_dev_server(args.host, args.port, use_reloader=not args.no_reload, use_waitress=args.waitress)


if __name__ == "__main__":
    raise SystemExit(main())
