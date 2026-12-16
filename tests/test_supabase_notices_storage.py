"""
Phase 3 Tests: Supabase Notice Lifecycle, Private Storage, OCR Persistence & RLS.
Includes both isolated Flask security/validation unit tests and a live
end-to-end Supabase + Private Storage + OCR + RLS integration test.
"""
import io
import os
import re
import unittest
import uuid
from unittest.mock import patch

from pypdf import PdfWriter

from app import create_app, db
from app.services.supabase_auth import (
    SupabaseUserProxy,
    authenticate_with_supabase,
    sign_out_supabase,
)
from app.services.supabase_client import (
    get_supabase_admin_client,
    get_supabase_user_client,
    is_supabase_configured,
)


def _build_valid_pdf_bytes(text: str = "NoticeLens Examination Circular 2026") -> bytes:
    """Create minimal valid PDF bytes with %PDF- header (and a tiny valid PDF page)."""
    # Build an authentic PDF using pypdf + raw Content stream so pypdf extracts text cleanly
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    # Inject a simple Helvetica text stream so pypdf extracts real text
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    res_dict = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})})
    page[NameObject("/Resources")] = res_dict
    safe_txt = text.replace("(", "").replace(")", "")
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 20 150 Td ({safe_txt}) Tj ET".encode("latin-1"))
    stream_ref = writer._add_object(stream)
    page[NameObject("/Contents")] = stream_ref
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_proxy(role="admin"):
    return SupabaseUserProxy(
        {
            "id": str(uuid.uuid4()),
            "full_name": "Mock Admin" if role == "admin" else "Mock Student",
            "email": f"{role}@college.edu",
            "role": role,
            "approval_status": "approved",
            "is_active": True,
            "must_change_password": False,
        },
        access_token="mock.jwt",
    )


class SupabaseNoticesUnitTestCase(unittest.TestCase):
    """Isolated security and validation tests for Phase 3 notice/storage routes."""

    def setUp(self):
        self.app = create_app("testing")
        self.app.config["USE_SUPABASE_BACKEND"] = True
        self.app.config["SUPABASE_URL"] = "https://example.supabase.co"
        self.app.config["SUPABASE_PUBLISHABLE_KEY"] = "sb_publishable_test"
        self.app.config["SUPABASE_SERVICE_ROLE_KEY"] = "sb_secret_test"
        with self.app.app_context():
            db.create_all()
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    @patch("app.services.supabase_auth.resolve_authenticated_profile")
    def test_spoofed_file_upload_rejected(self, mock_resolve):
        admin = _make_proxy("admin")
        mock_resolve.return_value = (admin, "adm.jwt", "adm.ref")
        with self.client.session_transaction() as sess:
            sess["sb_access_token"] = "adm.jwt"
            sess["user_id"] = admin.id

        spoofed = io.BytesIO(b"<html><script>alert(1)</script></html>")
        resp = self.client.post(
            "/admin/notices/create",
            data={"title": "Spoofed", "notice_file": (spoofed, "bad.pdf")},
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        with self.client.session_transaction() as sess:
            flashes = [m for _, m in sess.get("_flashes", [])]
        self.assertTrue(any("do not match" in m.lower() for m in flashes))

    @patch("app.services.supabase_auth.resolve_authenticated_profile")
    def test_oversized_file_rejected(self, mock_resolve):
        admin = _make_proxy("admin")
        mock_resolve.return_value = (admin, "adm.jwt", "adm.ref")
        self.app.config["MAX_CONTENT_LENGTH"] = 1024  # 1 KB for test boundary
        with self.client.session_transaction() as sess:
            sess["sb_access_token"] = "adm.jwt"
            sess["user_id"] = admin.id

        too_big = io.BytesIO(b"%PDF-1.4\n" + b"A" * 2048)
        resp = self.client.post(
            "/admin/notices/create",
            data={"title": "Too Big", "notice_file": (too_big, "large.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 413)

    def test_unauthenticated_private_download_blocked(self):
        resp = self.client.get("/uploads/some_secret.pdf", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.location)

    @patch("app.services.supabase_auth.resolve_authenticated_profile")
    def test_student_blocked_from_admin_notice_routes(self, mock_resolve):
        student = _make_proxy("student")
        mock_resolve.return_value = (student, "stu.jwt", "stu.ref")
        with self.client.session_transaction() as sess:
            sess["sb_access_token"] = "stu.jwt"
            sess["user_id"] = student.id

        fake_uuid = str(uuid.uuid4())
        self.assertEqual(self.client.post("/admin/notices/create").status_code, 403)
        self.assertEqual(self.client.post(f"/admin/notices/{fake_uuid}/publish").status_code, 403)
        self.assertEqual(self.client.post(f"/admin/notices/{fake_uuid}/delete").status_code, 403)
        self.assertEqual(self.client.post("/admin/categories/create").status_code, 403)


class SupabaseNoticesStorageLiveTestCase(unittest.TestCase):
    """Live E2E verification of Notice CRUD, OCR, Private Storage & RLS against Supabase."""

    @classmethod
    def setUpClass(cls):
        from dotenv import load_dotenv
        load_dotenv()
        cls.app = create_app("development")
        cls.app.config["WTF_CSRF_ENABLED"] = False
        cls.app.config["CSRF_ENABLED"] = False
        with cls.app.app_context():
            cls.live_ready = bool(
                os.getenv("SUPABASE_URL")
                and os.getenv("SUPABASE_PUBLISHABLE_KEY")
                and is_supabase_configured(require_service_role=True)
            )

    def test_live_full_notice_ocr_private_storage_rls_and_cleanup(self):
        if not self.live_ready:
            self.skipTest("Live Supabase credentials not configured.")

        admin_client_flask = self.app.test_client()
        student_client_flask = self.app.test_client()
        created_notice_id = None
        storage_path = None
        adm_tok = None
        stu_tok = None

        with self.app.app_context():
            # Verify seeded admin & student logins work through Flask
            r_adm_login = admin_client_flask.post(
                "/login/admin",
                data={"email": "admin@college.edu", "password": "AdminPassword123!"},
                follow_redirects=False,
            )
            self.assertEqual(r_adm_login.status_code, 302)
            self.assertIn("/admin/dashboard", r_adm_login.location)

            r_stu_login = student_client_flask.post(
                "/login/student",
                data={"email": "student@college.edu", "password": "StudentPassword123!"},
                follow_redirects=False,
            )
            self.assertEqual(r_stu_login.status_code, 302)
            self.assertIn("/student/dashboard", r_stu_login.location)

            # Direct JWTs for raw PostgREST & Storage RLS checks
            _, adm_tok, _, _, _ = authenticate_with_supabase("admin@college.edu", "AdminPassword123!")
            _, stu_tok, _, _, _ = authenticate_with_supabase("student@college.edu", "StudentPassword123!")
            sb_student = get_supabase_user_client(stu_tok)
            sb_admin = get_supabase_admin_client()

            try:
                # 1. Admin uploads a real PDF -> OCR runs -> saved as DRAFT -> uploaded to private Storage
                pdf_bytes = _build_valid_pdf_bytes("SJCIT Semester Exam Circular 2026 Venue Main Hall")
                unique_title = f"Phase3 Live OCR Notice {uuid.uuid4().hex[:6]}"
                r_upload = admin_client_flask.post(
                    "/admin/notices/create",
                    data={
                        "title": unique_title,
                        "department": "Computer Science",
                        "notice_file": (io.BytesIO(pdf_bytes), "exam_circular_live.pdf"),
                    },
                    content_type="multipart/form-data",
                    follow_redirects=False,
                )
                self.assertEqual(r_upload.status_code, 302)
                match = re.search(r"/admin/notices/([0-9a-f-]+)/review", r_upload.location)
                self.assertIsNotNone(match, f"Expected redirect to review page, got {r_upload.location}")
                created_notice_id = match.group(1)

                # Verify DB persistence & OCR extracted text
                db_notice = sb_admin.table("notices").select("*").eq("id", created_notice_id).single().execute().data
                self.assertEqual(db_notice["status"], "draft")
                self.assertIn("SJCIT", db_notice.get("extracted_text") or "")

                db_doc = sb_admin.table("notice_documents").select("*").eq("notice_id", created_notice_id).single().execute().data
                stored_filename = db_doc["stored_filename"]
                storage_path = db_doc["storage_path"]
                self.assertTrue(storage_path.startswith(f"notices/{created_notice_id}/"))

                # 2. While DRAFT: Student MUST be blocked at both Flask and Supabase RLS layers
                self.assertEqual(student_client_flask.get(f"/notices/{created_notice_id}").status_code, 404)
                self.assertEqual(student_client_flask.get(f"/uploads/{stored_filename}").status_code, 404)

                rls_draft_notices = sb_student.table("notices").select("id").eq("id", created_notice_id).execute().data
                self.assertEqual(rls_draft_notices, [])
                rls_draft_docs = sb_student.table("notice_documents").select("id").eq("notice_id", created_notice_id).execute().data
                self.assertEqual(rls_draft_docs, [])
                with self.assertRaises(Exception):
                    sb_student.storage.from_("notice-documents").download(storage_path)

                # Student cannot publish via Flask or direct Supabase RLS
                self.assertEqual(
                    student_client_flask.post(f"/admin/notices/{created_notice_id}/publish").status_code,
                    403,
                )
                sb_student.table("notices").update({"status": "published"}).eq("id", created_notice_id).execute()
                still_draft = sb_admin.table("notices").select("status").eq("id", created_notice_id).single().execute().data
                self.assertEqual(still_draft["status"], "draft")

                # 3. Admin reviews & publishes notice live
                r_pub = admin_client_flask.post(
                    f"/admin/notices/{created_notice_id}/publish",
                    data={
                        "title": f"{unique_title} Verified",
                        "department": "Computer Science",
                        "venue": "Main Auditorium",
                        "event_date": "2026-12-28",
                        "deadline": "2026-12-26",
                        "description": "Verified circular published to students.",
                        "extracted_text": db_notice.get("extracted_text") or "",
                        "action": "publish",
                    },
                    follow_redirects=False,
                )
                self.assertEqual(r_pub.status_code, 302)

                # 4. Now PUBLISHED: Student CAN view notice & download PDF from private Storage
                r_stu_detail = student_client_flask.get(f"/notices/{created_notice_id}")
                self.assertEqual(r_stu_detail.status_code, 200)
                self.assertIn(unique_title.encode(), r_stu_detail.data)

                r_stu_dl = student_client_flask.get(f"/uploads/{stored_filename}?download=1")
                self.assertEqual(r_stu_dl.status_code, 200)
                self.assertTrue(r_stu_dl.data.startswith(b"%PDF-"))
                r_stu_dl.close()

                # Direct Student JWT Storage download succeeds too
                direct_bytes = sb_student.storage.from_("notice-documents").download(storage_path)
                self.assertTrue(direct_bytes.startswith(b"%PDF-"))

                # Admin dashboards and directories render 200 with live Supabase notices
                self.assertEqual(admin_client_flask.get("/admin/dashboard").status_code, 200)
                self.assertEqual(admin_client_flask.get("/admin/notices").status_code, 200)
                self.assertEqual(admin_client_flask.get("/admin/notices/all").status_code, 200)
                self.assertEqual(admin_client_flask.get("/admin/categories").status_code, 200)

                # 5. Admin deletes notice -> DB row, notice_documents row, and Storage object cleaned up
                r_del = admin_client_flask.post(
                    f"/admin/notices/{created_notice_id}/delete",
                    follow_redirects=False,
                )
                self.assertEqual(r_del.status_code, 302)

                rem_notices = sb_admin.table("notices").select("id").eq("id", created_notice_id).execute().data
                self.assertEqual(rem_notices, [])
                rem_docs = sb_admin.table("notice_documents").select("id").eq("notice_id", created_notice_id).execute().data
                self.assertEqual(rem_docs, [])
                with self.assertRaises(Exception):
                    sb_admin.storage.from_("notice-documents").download(storage_path)

                # Activity logs recorded lifecycle events
                logs = (
                    sb_admin.table("activity_logs")
                    .select("action")
                    .eq("entity_id", created_notice_id)
                    .execute()
                    .data
                )
                actions = {row["action"] for row in logs}
                self.assertTrue({"notice_created", "notice_published", "notice_deleted"}.issubset(actions))
                created_notice_id = None
            finally:
                if created_notice_id:
                    try:
                        if storage_path:
                            sb_admin.storage.from_("notice-documents").remove([storage_path])
                        sb_admin.table("notices").delete().eq("id", created_notice_id).execute()
                    except Exception:
                        pass
                if adm_tok:
                    sign_out_supabase(adm_tok)
                if stu_tok:
                    sign_out_supabase(stu_tok)


if __name__ == "__main__":
    unittest.main()
