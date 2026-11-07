"""NoticeLens Utility Helpers."""
from werkzeug.utils import secure_filename
from typing import Set


def allowed_file(filename: str, allowed_extensions: Set[str]) -> bool:
    """Validate whether an uploaded file has an allowed extension."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


def sanitize_filename(filename: str) -> str:
    """Sanitize the uploaded file name to prevent directory traversal attacks."""
    return secure_filename(filename)
