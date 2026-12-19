"""
Supabase Notice Lifecycle, Category Taxonomy, OCR Persistence & Private Storage Service.

All database and storage operations execute via `get_supabase_user_client(access_token)`
for authenticated users or `get_supabase_anon_client()` for public published-only views,
ensuring Postgres RLS and Storage RLS enforce Student vs Admin permissions.
"""
import logging
import mimetypes
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from werkzeug.utils import secure_filename

from app.services.categorizer import categorize_notice
from app.services.ocr_service import OCRService
from app.services.supabase_client import (
    get_supabase_anon_client,
    get_supabase_settings,
    get_supabase_user_client,
)
from app.utils import generate_stored_filename, validate_file_upload

logger = logging.getLogger(__name__)

VALID_STATUSES = {"draft", "published", "archived"}
VALID_APPROVAL_STATUSES = {"pending", "approved", "rejected"}

EXT_MIME_MAP = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
}


def _parse_dt(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp from Supabase/PostgREST into naive UTC datetime."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except (TypeError, ValueError):
        return None


def _to_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def _client_for(access_token: Optional[str]):
    token = (access_token or "").strip()
    if token:
        return get_supabase_user_client(token)
    return get_supabase_anon_client()


class CategoryProxy:
    """Category record wrapper compatible with existing Jinja templates and JSON APIs."""

    def __init__(self, row: Dict[str, Any], notice_count: int = 0):
        self.id: str = str(row.get("id") or "")
        self.category_name: str = row.get("category_name") or ""
        self.description: Optional[str] = row.get("description")
        self.created_at: Optional[datetime] = _parse_dt(row.get("created_at"))
        self._notice_count: int = notice_count

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "category_name": self.category_name,
            "description": self.description,
            "notice_count": self._notice_count,
        }


class UploaderProxy:
    """Minimal uploader profile wrapper for template rendering."""

    def __init__(self, row: Dict[str, Any]):
        self.id: str = str(row.get("id") or "")
        self.full_name: str = row.get("full_name") or "College Administration"
        self.role: str = str(row.get("role") or "admin").lower()


class NoticeDocumentProxy:
    """Metadata wrapper for a row in `public.notice_documents`."""

    def __init__(self, row: Dict[str, Any]):
        self.id: str = str(row.get("id") or "")
        self.notice_id: str = str(row.get("notice_id") or "")
        self.bucket_name: str = row.get("bucket_name") or "notice-documents"
        self.storage_path: str = row.get("storage_path") or ""
        self.original_filename: str = row.get("original_filename") or ""
        self.stored_filename: str = row.get("stored_filename") or ""
        self.file_type: str = row.get("file_type") or ""
        self.mime_type: str = row.get("mime_type") or "application/octet-stream"
        self.file_size_bytes: int = int(row.get("file_size_bytes") or 0)
        self.uploaded_by: Optional[str] = str(row["uploaded_by"]) if row.get("uploaded_by") else None
        self.created_at: Optional[datetime] = _parse_dt(row.get("created_at"))


class NoticeProxy:
    """Notice record wrapper matching SQLAlchemy Notice interface for templates & APIs."""

    STATUS_DRAFT = "draft"
    STATUS_PUBLISHED = "published"
    STATUS_ARCHIVED = "archived"
    VALID_STATUSES = VALID_STATUSES

    APPROVAL_PENDING = "pending"
    APPROVAL_APPROVED = "approved"
    APPROVAL_REJECTED = "rejected"
    VALID_APPROVAL_STATUSES = VALID_APPROVAL_STATUSES

    def __init__(self, row: Dict[str, Any]):
        self.id: str = str(row.get("id") or "")
        self.title: str = row.get("title") or ""
        self.description: Optional[str] = row.get("description")
        self.extracted_text: Optional[str] = row.get("extracted_text")
        self.event_date: Optional[datetime] = _parse_dt(row.get("event_date"))
        self.deadline: Optional[datetime] = _parse_dt(row.get("deadline"))
        self.venue: Optional[str] = row.get("venue")
        self.department: Optional[str] = row.get("department")
        self.eligibility: Optional[str] = row.get("eligibility")
        self.category_id: Optional[str] = str(row["category_id"]) if row.get("category_id") else None
        self.status: str = (row.get("status") or self.STATUS_DRAFT).lower()
        raw_approval = str(row.get("approval_status") or self.APPROVAL_APPROVED).lower()
        self.approval_status: str = raw_approval if raw_approval in self.VALID_APPROVAL_STATUSES else self.APPROVAL_APPROVED
        self.rejection_reason: Optional[str] = row.get("rejection_reason")
        self.reviewed_by: Optional[str] = str(row["reviewed_by"]) if row.get("reviewed_by") else None
        self.reviewed_at: Optional[datetime] = _parse_dt(row.get("reviewed_at"))
        self.uploaded_by: Optional[str] = str(row["uploaded_by"]) if row.get("uploaded_by") else None
        self.created_at: Optional[datetime] = _parse_dt(row.get("created_at"))
        self.updated_at: Optional[datetime] = _parse_dt(row.get("updated_at"))

        cat_raw = row.get("category")
        self.category: Optional[CategoryProxy] = CategoryProxy(cat_raw) if isinstance(cat_raw, dict) and cat_raw.get("id") else None

        uploader_raw = row.get("uploader")
        self.uploader: Optional[UploaderProxy] = (
            UploaderProxy(uploader_raw) if isinstance(uploader_raw, dict) and uploader_raw.get("full_name") else None
        )

        docs_raw = row.get("documents") or []
        if isinstance(docs_raw, dict):
            docs_raw = [docs_raw]
        self.documents: List[NoticeDocumentProxy] = sorted(
            [NoticeDocumentProxy(d) for d in docs_raw if isinstance(d, dict) and d.get("id")],
            key=lambda d: d.created_at or datetime.min,
            reverse=True,
        )

        primary_doc = self.documents[0] if self.documents else None
        self.original_filename: Optional[str] = primary_doc.original_filename if primary_doc else row.get("original_filename")
        self.stored_filename: Optional[str] = primary_doc.stored_filename if primary_doc else row.get("stored_filename")
        self.file_type: Optional[str] = primary_doc.file_type if primary_doc else row.get("file_type")
        self.storage_path: Optional[str] = primary_doc.storage_path if primary_doc else None
        self.mime_type: Optional[str] = primary_doc.mime_type if primary_doc else None
        self.file_size_bytes: int = primary_doc.file_size_bytes if primary_doc else 0

    @property
    def is_expired(self) -> bool:
        if not self.deadline:
            return False
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        return self.deadline < now_naive

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "original_filename": self.original_filename,
            "stored_filename": self.stored_filename,
            "file_type": self.file_type,
            "extracted_text": self.extracted_text,
            "event_date": self.event_date.isoformat() if self.event_date else None,
            "deadline": self.deadline.isoformat() if self.deadline else None,
            "venue": self.venue,
            "department": self.department,
            "eligibility": self.eligibility,
            "category_id": self.category_id,
            "category_name": self.category.category_name if self.category else None,
            "status": self.status,
            "approval_status": self.approval_status,
            "rejection_reason": self.rejection_reason,
            "reviewed_by": self.reviewed_by,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "uploaded_by": self.uploaded_by,
            "uploader_name": self.uploader.full_name if self.uploader else None,
            "uploader_role": self.uploader.role if self.uploader else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "is_expired": self.is_expired,
        }


def log_user_activity(
    access_token: str,
    actor_id: str,
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> None:
    """Append an audit log row using the authenticated Admin's JWT (RLS enforced)."""
    if not access_token:
        return
    try:
        client = get_supabase_user_client(access_token)
        client.table("activity_logs").insert(
            {
                "actor_id": actor_id,
                "actor_role": actor_role,
                "action": action[:100],
                "entity_type": entity_type[:60],
                "entity_id": entity_id,
                "metadata": metadata or {},
                "ip_address": (ip_address or "")[:64] or None,
            }
        ).execute()
    except Exception as exc:
        logger.debug("User activity log skipped (%s): %s", action, exc)


# ---------------------------------------------------------------------------
# Category Operations
# ---------------------------------------------------------------------------

def list_categories(access_token: Optional[str] = None, with_counts: bool = False) -> List[CategoryProxy]:
    client = _client_for(access_token)
    resp = client.table("categories").select("*").order("category_name").execute()
    rows = getattr(resp, "data", None) or []

    counts_map: Dict[str, int] = {}
    if with_counts and rows:
        n_resp = client.table("notices").select("category_id").execute()
        for nrow in (getattr(n_resp, "data", None) or []):
            cid = nrow.get("category_id")
            if cid:
                counts_map[str(cid)] = counts_map.get(str(cid), 0) + 1

    return [CategoryProxy(r, notice_count=counts_map.get(str(r.get("id")), 0)) for r in rows]


def get_category_by_id(category_id: str, access_token: Optional[str] = None) -> Optional[CategoryProxy]:
    if not category_id:
        return None
    client = _client_for(access_token)
    resp = client.table("categories").select("*").eq("id", str(category_id)).limit(1).execute()
    rows = getattr(resp, "data", None) or []
    return CategoryProxy(rows[0]) if rows else None


def get_category_by_name(name: str, access_token: Optional[str] = None) -> Optional[CategoryProxy]:
    if not name:
        return None
    client = _client_for(access_token)
    resp = client.table("categories").select("*").ilike("category_name", name.strip()).limit(1).execute()
    rows = getattr(resp, "data", None) or []
    return CategoryProxy(rows[0]) if rows else None


def create_category(
    name: str,
    description: Optional[str],
    access_token: str,
    actor_id: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Tuple[Optional[CategoryProxy], Optional[str], int]:
    client = get_supabase_user_client(access_token)
    existing = get_category_by_name(name, access_token=access_token)
    if existing:
        return existing, f"Category '{existing.category_name}' already exists.", 409

    resp = client.table("categories").insert(
        {"category_name": name.strip(), "description": description.strip() if description else None}
    ).execute()
    rows = getattr(resp, "data", None) or []
    if not rows:
        return None, "Failed to create category.", 500
    cat = CategoryProxy(rows[0])
    if actor_id:
        log_user_activity(
            access_token, actor_id, "admin", "category_created", "category", cat.id,
            {"category_name": cat.category_name}, ip_address,
        )
    return cat, None, 201


def update_category(
    category_id: str,
    name: str,
    description: Optional[str],
    access_token: str,
    actor_id: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Tuple[Optional[CategoryProxy], Optional[str], int]:
    client = get_supabase_user_client(access_token)
    current = get_category_by_id(category_id, access_token=access_token)
    if not current:
        return None, "Category not found.", 404

    conflict_resp = (
        client.table("categories")
        .select("id, category_name")
        .ilike("category_name", name.strip())
        .neq("id", str(category_id))
        .limit(1)
        .execute()
    )
    conflict_rows = getattr(conflict_resp, "data", None) or []
    if conflict_rows:
        return None, f"Another category named '{conflict_rows[0]['category_name']}' already exists.", 409

    resp = (
        client.table("categories")
        .update({"category_name": name.strip(), "description": description.strip() if description else None})
        .eq("id", str(category_id))
        .execute()
    )
    rows = getattr(resp, "data", None) or []
    if not rows:
        return None, "Failed to update category.", 500
    cat = CategoryProxy(rows[0])
    if actor_id:
        log_user_activity(
            access_token, actor_id, "admin", "category_updated", "category", cat.id,
            {"category_name": cat.category_name}, ip_address,
        )
    return cat, None, 200


def delete_category(
    category_id: str,
    access_token: str,
    actor_id: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], int]:
    client = get_supabase_user_client(access_token)
    current = get_category_by_id(category_id, access_token=access_token)
    if not current:
        return None, "Category not found.", 404

    client.table("notices").update({"category_id": None}).eq("category_id", str(category_id)).execute()
    client.table("categories").delete().eq("id", str(category_id)).execute()
    if actor_id:
        log_user_activity(
            access_token, actor_id, "admin", "category_deleted", "category", str(category_id),
            {"category_name": current.category_name}, ip_address,
        )
    return current.category_name, None, 200


# ---------------------------------------------------------------------------
# OCR & Private Storage Helpers
# ---------------------------------------------------------------------------

def ingest_file_for_ocr(
    uploaded_file,
    allowed_extensions: set,
    max_content_length: int,
    tesseract_cmd: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """
    Validate file type/size/magic-bytes, read bytes into memory, run OCRService via
    a transient temp file (immediately cleaned up), and return extracted intelligence.
    """
    is_valid_file, file_err = validate_file_upload(uploaded_file, allowed_extensions)
    if not is_valid_file:
        return None, file_err or "Please select a valid notice document (PDF, PNG, JPG)."

    stream = getattr(uploaded_file, "stream", None)
    if stream is not None:
        stream.seek(0)
        file_bytes = stream.read()
        stream.seek(0)
    else:
        file_bytes = uploaded_file.read()

    if not file_bytes:
        return None, "Uploaded file is empty. Please upload a valid PDF or image document."

    if len(file_bytes) > max_content_length:
        max_mb = max(1, int(max_content_length // (1024 * 1024)))
        return None, f"Uploaded file exceeds the maximum allowed size of {max_mb} MB."

    original_name = secure_filename(uploaded_file.filename) or "notice_document.pdf"
    stored_name = generate_stored_filename(original_name)
    ext = original_name.rsplit(".", 1)[-1].lower() if "." in original_name else "pdf"
    mime_type = (
        getattr(uploaded_file, "content_type", None)
        or EXT_MIME_MAP.get(ext)
        or mimetypes.guess_type(original_name)[0]
        or "application/octet-stream"
    ).split(";")[0].strip().lower()
    if mime_type == "application/octet-stream" and ext in EXT_MIME_MAP:
        mime_type = EXT_MIME_MAP[ext]
    if mime_type == "image/pjpeg":
        mime_type = "image/jpeg"

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as tmp:
            tmp.write(file_bytes)
            tmp_path = Path(tmp.name)

        ocr_service = OCRService(tesseract_cmd=tesseract_cmd)
        ocr_result = ocr_service.process_document(str(tmp_path))
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    if not ocr_result.get("success") and not ocr_result.get("text"):
        return None, ocr_result.get("error") or "Uploaded document could not be parsed. Please upload a valid PDF or image."

    extracted_text = (ocr_result.get("text") or "").strip()
    return {
        "original_filename": original_name,
        "stored_filename": stored_name,
        "file_type": ocr_result.get("file_type", ext),
        "mime_type": mime_type,
        "file_size_bytes": len(file_bytes),
        "file_bytes": file_bytes,
        "extracted_text": extracted_text or None,
        "metadata": ocr_result.get("candidate_metadata", {}),
        "warning": ocr_result.get("warning"),
    }, None


def _attach_document_to_notice(
    user_client,
    notice_id: str,
    ingest: Dict[str, Any],
    uploaded_by: str,
) -> NoticeDocumentProxy:
    """Upload bytes to private Supabase Storage and insert `public.notice_documents` row."""
    _, _, _, bucket = get_supabase_settings()
    storage_path = f"notices/{notice_id}/{ingest['stored_filename']}"
    user_client.storage.from_(bucket).upload(
        path=storage_path,
        file=ingest["file_bytes"],
        file_options={"content-type": ingest["mime_type"], "upsert": "false"},
    )

    try:
        doc_resp = (
            user_client.table("notice_documents")
            .insert(
                {
                    "notice_id": notice_id,
                    "bucket_name": bucket,
                    "storage_path": storage_path,
                    "original_filename": ingest["original_filename"],
                    "stored_filename": ingest["stored_filename"],
                    "file_type": ingest["file_type"],
                    "mime_type": ingest["mime_type"],
                    "file_size_bytes": ingest["file_size_bytes"],
                    "uploaded_by": uploaded_by,
                }
            )
            .execute()
        )
        doc_rows = getattr(doc_resp, "data", None) or []
        if not doc_rows:
            raise RuntimeError("Failed inserting notice_documents metadata row.")
        return NoticeDocumentProxy(doc_rows[0])
    except Exception:
        try:
            user_client.storage.from_(bucket).remove([storage_path])
        except Exception:
            pass
        raise


# ---------------------------------------------------------------------------
# Notice CRUD & Query Operations
# ---------------------------------------------------------------------------

def _notice_select_clause(access_token: Optional[str], include_uploader: bool = False) -> str:
    """Select only tables permitted for the caller's role to satisfy PostgREST grants."""
    if not access_token:
        return "*, category:categories(*)"
    if include_uploader:
        return "*, category:categories(*), documents:notice_documents(*), uploader:profiles!notices_uploaded_by_fkey(id, full_name, role)"
    return "*, category:categories(*), documents:notice_documents(*)"


def list_notices(
    access_token: Optional[str] = None,
    status: Optional[str] = None,
    category_id: Optional[str] = None,
    department: Optional[str] = None,
    limit: Optional[int] = None,
    include_uploader: bool = False,
    approval_status: Optional[str] = None,
    uploaded_by: Optional[str] = None,
) -> List[NoticeProxy]:
    client = _client_for(access_token)
    query = client.table("notices").select(_notice_select_clause(access_token, include_uploader=include_uploader))
    if status:
        query = query.eq("status", status)
    if approval_status:
        query = query.eq("approval_status", approval_status)
    if uploaded_by:
        query = query.eq("uploaded_by", str(uploaded_by))
    if category_id:
        query = query.eq("category_id", str(category_id))
    if department:
        query = query.eq("department", department)
    query = query.order("created_at", desc=True)
    if limit:
        query = query.limit(limit)
    resp = query.execute()
    rows = getattr(resp, "data", None) or []
    return [NoticeProxy(r) for r in rows]


def get_notice_by_id(
    notice_id: str,
    access_token: Optional[str] = None,
    include_uploader: bool = False,
) -> Optional[NoticeProxy]:
    if not notice_id:
        return None
    client = _client_for(access_token)
    resp = (
        client.table("notices")
        .select(_notice_select_clause(access_token, include_uploader=include_uploader))
        .eq("id", str(notice_id))
        .limit(1)
        .execute()
    )
    rows = getattr(resp, "data", None) or []
    return NoticeProxy(rows[0]) if rows else None


def search_and_filter_notices(
    access_token: Optional[str] = None,
    query_str: Optional[str] = None,
    category_id: Optional[str] = None,
    category_name: Optional[str] = None,
    department: Optional[str] = None,
    event_date_filter: Optional[str] = None,
    deadline_filter: Optional[str] = None,
    sort_by: str = "recent",
    status: Optional[str] = NoticeProxy.STATUS_PUBLISHED,
    date_range: Optional[str] = None,
    include_uploader: bool = False,
) -> List[NoticeProxy]:
    """Query notices via Supabase (RLS enforced) and apply multi-field search/filtering."""
    notices = list_notices(access_token=access_token, status=status, include_uploader=include_uploader)

    if query_str and query_str.strip():
        q_low = query_str.strip().lower()
        notices = [
            n for n in notices
            if q_low in (n.title or "").lower()
            or q_low in (n.description or "").lower()
            or q_low in (n.extracted_text or "").lower()
            or q_low in (n.department or "").lower()
            or q_low in (n.venue or "").lower()
            or q_low in ((n.category.category_name if n.category else "") or "").lower()
        ]

    if category_id:
        notices = [n for n in notices if n.category_id == str(category_id)]
    elif category_name and category_name.lower() not in ("all", "all circulars", ""):
        cat_low = category_name.strip().lower()
        notices = [
            n for n in notices
            if n.category and (n.category.category_name or "").lower() == cat_low
        ]

    if department and department.lower() not in ("all", "all departments", ""):
        dept_low = department.strip().lower()
        notices = [
            n for n in notices
            if dept_low in (n.department or "").lower()
            or "campus wide" in (n.department or "").lower()
            or "all" in (n.department or "").lower()
        ]

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if event_date_filter:
        flt = event_date_filter.strip().lower()
        if flt == "upcoming":
            notices = [n for n in notices if n.event_date and n.event_date >= now]
        elif flt == "past":
            notices = [n for n in notices if n.event_date and n.event_date < now]
        elif flt == "has_event":
            notices = [n for n in notices if n.event_date is not None]

    if deadline_filter:
        d_flt = deadline_filter.strip().lower()
        if d_flt == "upcoming":
            notices = [n for n in notices if n.deadline and n.deadline >= now]
        elif d_flt == "urgent_7d":
            notices = [n for n in notices if n.deadline and now <= n.deadline <= now + timedelta(days=7)]

    if date_range:
        dr = date_range.strip().lower()
        if dr == "today":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            notices = [n for n in notices if n.created_at and n.created_at >= start]
        elif dr == "7d":
            notices = [n for n in notices if n.created_at and n.created_at >= now - timedelta(days=7)]
        elif dr == "30d":
            notices = [n for n in notices if n.created_at and n.created_at >= now - timedelta(days=30)]
        elif dr == "6m":
            notices = [n for n in notices if n.created_at and n.created_at >= now - timedelta(days=180)]

    if sort_by in ("deadline_asc", "deadline"):
        notices.sort(key=lambda n: (n.deadline is None, n.deadline or datetime.max, -(n.created_at.timestamp() if n.created_at else 0)))
    elif sort_by in ("event_asc", "event_date"):
        notices.sort(key=lambda n: (n.event_date is None, n.event_date or datetime.max, -(n.created_at.timestamp() if n.created_at else 0)))
    elif sort_by == "title":
        notices.sort(key=lambda n: (n.title or "").lower())
    else:
        notices.sort(key=lambda n: n.created_at or datetime.min, reverse=True)

    return notices


def create_notice_record(
    access_token: str,
    admin_id: str,
    title: str,
    description: Optional[str] = None,
    extracted_text: Optional[str] = None,
    event_date: Optional[datetime] = None,
    deadline: Optional[datetime] = None,
    venue: Optional[str] = None,
    department: Optional[str] = None,
    eligibility: Optional[str] = None,
    category_id: Optional[str] = None,
    status: str = NoticeProxy.STATUS_DRAFT,
    ingest: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
    approval_status: Optional[str] = None,
    actor_role: str = "admin",
) -> NoticeProxy:
    """Create a notice in `public.notices` and optionally attach a document to private Storage."""
    client = get_supabase_user_client(access_token)
    is_faculty = str(actor_role).lower() == "faculty"
    if is_faculty:
        norm_status = NoticeProxy.STATUS_DRAFT
        norm_approval = NoticeProxy.APPROVAL_PENDING
    else:
        norm_status = status.lower() if status in VALID_STATUSES else NoticeProxy.STATUS_DRAFT
        norm_approval = (
            approval_status.lower()
            if approval_status and approval_status.lower() in VALID_APPROVAL_STATUSES
            else NoticeProxy.APPROVAL_APPROVED
        )

    if not category_id:
        predicted_name = categorize_notice(text=extracted_text or "", title=title)
        matched_cat = get_category_by_name(predicted_name, access_token=access_token)
        if not matched_cat:
            matched_cat = get_category_by_name("Other", access_token=access_token)
        category_id = matched_cat.id if matched_cat else None

    inst_id: Optional[str] = None
    try:
        prof_resp = client.table("profiles").select("institution_id").eq("id", admin_id).limit(1).execute()
        prof_rows = getattr(prof_resp, "data", None) or []
        if prof_rows and prof_rows[0].get("institution_id"):
            inst_id = str(prof_rows[0]["institution_id"])
    except Exception:
        inst_id = None

    payload = {
        "title": title.strip(),
        "description": description.strip() if description else None,
        "extracted_text": extracted_text,
        "event_date": _to_iso_utc(event_date),
        "deadline": _to_iso_utc(deadline),
        "venue": venue.strip() if venue else None,
        "department": department.strip() if department else None,
        "eligibility": eligibility.strip() if eligibility else None,
        "category_id": str(category_id) if category_id else None,
        "status": norm_status,
        "approval_status": norm_approval,
        "uploaded_by": admin_id,
    }
    if inst_id:
        payload["institution_id"] = inst_id
    resp = client.table("notices").insert(payload).execute()
    rows = getattr(resp, "data", None) or []
    if not rows:
        raise RuntimeError("Database did not return the created notice.")

    notice_id = str(rows[0]["id"])
    if ingest:
        try:
            _attach_document_to_notice(client, notice_id, ingest, admin_id)
        except Exception:
            try:
                client.table("notices").delete().eq("id", notice_id).execute()
            except Exception:
                pass
            raise

    created = get_notice_by_id(notice_id, access_token=access_token, include_uploader=True)
    log_user_activity(
        access_token,
        admin_id,
        "faculty" if is_faculty else "admin",
        "faculty_notice_submitted" if is_faculty else "notice_created",
        "notice",
        notice_id,
        {"title": title.strip(), "status": norm_status, "approval_status": norm_approval, "has_document": bool(ingest)},
        ip_address,
    )
    return created or NoticeProxy(rows[0])


def update_notice_record(
    notice_id: str,
    access_token: str,
    admin_id: str,
    updates: Dict[str, Any],
    ingest: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> NoticeProxy:
    """Update a notice and optionally replace its private Storage document."""
    client = get_supabase_user_client(access_token)
    existing = get_notice_by_id(notice_id, access_token=access_token, include_uploader=True)
    if not existing:
        raise ValueError("Notice not found.")

    clean_updates: Dict[str, Any] = {}
    for key, val in updates.items():
        if key in ("event_date", "deadline"):
            clean_updates[key] = _to_iso_utc(val) if isinstance(val, datetime) else val
        elif key == "category_id":
            clean_updates[key] = str(val) if val else None
        elif key == "status":
            s = str(val).lower()
            clean_updates[key] = s if s in VALID_STATUSES else existing.status
        else:
            clean_updates[key] = val

    client.table("notices").update(clean_updates).eq("id", str(notice_id)).execute()

    if ingest:
        old_docs = list(existing.documents)
        new_doc = _attach_document_to_notice(client, str(notice_id), ingest, admin_id)
        _, _, _, default_bucket = get_supabase_settings()
        for old in old_docs:
            if old.id != new_doc.id:
                try:
                    client.storage.from_(old.bucket_name or default_bucket).remove([old.storage_path])
                except Exception as exc:
                    logger.warning("Failed deleting old storage object %s: %s", old.storage_path, exc)
                try:
                    client.table("notice_documents").delete().eq("id", old.id).execute()
                except Exception:
                    pass

    updated = get_notice_by_id(str(notice_id), access_token=access_token, include_uploader=True)
    action_name = "notice_published" if clean_updates.get("status") == "published" else "notice_updated"
    log_user_activity(
        access_token,
        admin_id,
        "admin",
        action_name,
        "notice",
        str(notice_id),
        {"title": (updated.title if updated else existing.title), "status": (updated.status if updated else existing.status)},
        ip_address,
    )
    return updated or existing


def approve_notice_record(
    notice_id: str,
    access_token: str,
    admin_id: str,
    ip_address: Optional[str] = None,
) -> NoticeProxy:
    """Admin-only: approve a pending/rejected notice and publish it to students."""
    client = get_supabase_user_client(access_token)
    existing = get_notice_by_id(notice_id, access_token=access_token, include_uploader=True)
    if not existing:
        raise ValueError("Notice not found.")
    now_iso = datetime.now(timezone.utc).isoformat()
    client.table("notices").update(
        {
            "approval_status": NoticeProxy.APPROVAL_APPROVED,
            "status": NoticeProxy.STATUS_PUBLISHED,
            "rejection_reason": None,
            "reviewed_by": admin_id,
            "reviewed_at": now_iso,
        }
    ).eq("id", str(notice_id)).execute()
    updated = get_notice_by_id(str(notice_id), access_token=access_token, include_uploader=True)
    log_user_activity(
        access_token,
        admin_id,
        "admin",
        "notice_approved",
        "notice",
        str(notice_id),
        {"title": (updated.title if updated else existing.title)},
        ip_address,
    )
    return updated or existing


def reject_notice_record(
    notice_id: str,
    access_token: str,
    admin_id: str,
    reason: str,
    ip_address: Optional[str] = None,
) -> NoticeProxy:
    """Admin-only: reject a submitted notice with a clear rejection reason."""
    client = get_supabase_user_client(access_token)
    existing = get_notice_by_id(notice_id, access_token=access_token, include_uploader=True)
    if not existing:
        raise ValueError("Notice not found.")
    clean_reason = (reason or "").strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    client.table("notices").update(
        {
            "approval_status": NoticeProxy.APPROVAL_REJECTED,
            "status": NoticeProxy.STATUS_DRAFT,
            "rejection_reason": clean_reason or "Rejected by Main Admin.",
            "reviewed_by": admin_id,
            "reviewed_at": now_iso,
        }
    ).eq("id", str(notice_id)).execute()
    updated = get_notice_by_id(str(notice_id), access_token=access_token, include_uploader=True)
    log_user_activity(
        access_token,
        admin_id,
        "admin",
        "notice_rejected",
        "notice",
        str(notice_id),
        {"title": (updated.title if updated else existing.title), "reason": clean_reason},
        ip_address,
    )
    return updated or existing


def delete_notice_and_storage(
    notice_id: str,
    access_token: str,
    admin_id: str,
    ip_address: Optional[str] = None,
) -> Optional[str]:
    """Delete a notice and its linked private Supabase Storage objects."""
    client = get_supabase_user_client(access_token)
    existing = get_notice_by_id(notice_id, access_token=access_token, include_uploader=True)
    if not existing:
        return None

    _, _, _, default_bucket = get_supabase_settings()
    for doc in existing.documents:
        if doc.storage_path:
            try:
                client.storage.from_(doc.bucket_name or default_bucket).remove([doc.storage_path])
            except Exception as exc:
                logger.warning("Failed removing storage object %s: %s", doc.storage_path, exc)

    client.table("notices").delete().eq("id", str(notice_id)).execute()
    log_user_activity(
        access_token,
        admin_id,
        "admin",
        "notice_deleted",
        "notice",
        str(notice_id),
        {"title": existing.title},
        ip_address,
    )
    return existing.title


def get_notice_document_by_filename(stored_filename: str, access_token: str) -> Optional[NoticeDocumentProxy]:
    """Look up document metadata under the caller's JWT (RLS enforces published-only for students)."""
    clean = secure_filename(stored_filename)
    if not clean or not access_token:
        return None
    client = get_supabase_user_client(access_token)
    resp = (
        client.table("notice_documents")
        .select("*")
        .eq("stored_filename", clean)
        .limit(1)
        .execute()
    )
    rows = getattr(resp, "data", None) or []
    return NoticeDocumentProxy(rows[0]) if rows else None


def download_notice_document_bytes(doc: NoticeDocumentProxy, access_token: str) -> bytes:
    """Download private Storage object bytes under the caller's JWT (Storage RLS enforced)."""
    client = get_supabase_user_client(access_token)
    _, _, _, default_bucket = get_supabase_settings()
    bucket = doc.bucket_name or default_bucket
    return client.storage.from_(bucket).download(doc.storage_path)


def count_students_admin(access_token: str) -> int:
    """Count student profiles via Admin's JWT (RLS permits approved admins)."""
    try:
        client = get_supabase_user_client(access_token)
        resp = client.table("profiles").select("id", count="exact").eq("role", "student").execute()
        if getattr(resp, "count", None) is not None:
            return int(resp.count)
        return len(getattr(resp, "data", None) or [])
    except Exception:
        return 0
