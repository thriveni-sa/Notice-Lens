"""
NoticeLens Utility Helpers.
Provides filename sanitization, UUID attachment prefixing, extension checking,
and MIME type validation to protect against malicious uploads and directory traversal.
"""
import uuid
from pathlib import Path
from typing import Set, Tuple, Optional
from werkzeug.utils import secure_filename

ALLOWED_MIME_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/pjpeg"
}


def allowed_file(filename: str, allowed_extensions: Set[str]) -> bool:
    """Validate whether an uploaded file has an allowed extension."""
    if not filename or "." not in filename:
        return False
    return filename.rsplit(".", 1)[1].lower() in allowed_extensions


def sanitize_filename(filename: str) -> str:
    """Sanitize the uploaded file name to prevent directory traversal attacks."""
    return secure_filename(filename)


def generate_stored_filename(original_filename: str) -> str:
    """
    Generate a collision-resistant unique filename using UUID prefix and sanitized basename.
    Prevents overwriting existing files and directory traversal exploits.
    """
    clean_base = secure_filename(original_filename)
    if not clean_base:
        clean_base = "notice_document.pdf"
    unique_prefix = uuid.uuid4().hex[:12]
    return f"{unique_prefix}_{clean_base}"


MAGIC_SIGNATURES = {
    "pdf": (b"%PDF-",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
}


def _validate_stream_signature(file_storage, ext: str) -> Tuple[bool, Optional[str]]:
    """Verify non-empty file stream and magic header signature when a stream is provided."""
    stream = getattr(file_storage, "stream", None)
    if stream is None or not hasattr(stream, "read") or not hasattr(stream, "seek"):
        return True, None

    try:
        pos = stream.tell() if hasattr(stream, "tell") else 0
        stream.seek(0)
        header = stream.read(16)
        stream.seek(pos)
    except Exception:
        return True, None

    if not header:
        return False, "Uploaded file is empty. Please upload a valid PDF or image document."

    expected = MAGIC_SIGNATURES.get(ext)
    if expected and not any(header.startswith(sig) for sig in expected):
        return False, f"File contents do not match the '.{ext}' format. Please upload an authentic {ext.upper()} file."

    return True, None


def validate_file_upload(file_storage, allowed_extensions: Set[str]) -> Tuple[bool, Optional[str]]:
    """
    Validate uploaded file storage object for extension, MIME type, non-empty stream, and magic header.
    """
    if not file_storage or not file_storage.filename or not file_storage.filename.strip():
        return False, "No document file was selected for upload."

    filename = file_storage.filename.strip()
    if not allowed_file(filename, allowed_extensions):
        return False, f"Unsupported file type. Only {', '.join(sorted(allowed_extensions))} files are permitted."

    content_type = getattr(file_storage, "content_type", "")
    if content_type and content_type.lower() not in ALLOWED_MIME_TYPES and content_type != "application/octet-stream":
        return False, f"Invalid file content type '{content_type}'."

    ext = filename.rsplit(".", 1)[1].lower()
    return _validate_stream_signature(file_storage, ext)
