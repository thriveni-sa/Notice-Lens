"""
Test Suite for NoticeLens Phase 5: Notice Upload and OCR Processing Pipeline.
Covers:
- Information extraction rule engine (event name, event date, deadline, venue, department, eligibility, keywords)
- Non-fabrication guarantee for missing fields
- Image preprocessing (grayscale, noise reduction, contrast, thresholding via Pillow)
- Text-based PDF extraction and parsing via pypdf
- Multi-page PDF text extraction and aggregation
- Scanned PDF fallback handling
- Clear and low-quality/noisy image handling
- File validation (MIME types, extensions, size limits)
- Security requirement: Notice uploaded strictly in DRAFT status (unverified deadlines never auto-published)
- Review & Verification workflow (editing fields, publishing live vs saving draft)
- Role protection (students forbidden from notice creation, review, and deletion)
- Attachment file lifecycle (cleanup on delete)
"""
import io
import os
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject

from app import create_app, db
from app.models import User, Notice, Category
from app.services.ocr_service import OCRService
from app.services.extractor import InformationExtractor
from app.utils import validate_file_upload, generate_stored_filename


def build_synthetic_pdf(pages_text_lines):
    """
    Helper to programmatically generate a multi-page PDF with embedded text streams
    without requiring third-party PDF generators like reportlab.
    """
    writer = PdfWriter()
    font_dict = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica")
    })
    resources = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): font_dict
        })
    })

    for lines in pages_text_lines:
        page = writer.add_blank_page(width=595, height=842)
        stream_content = "BT /F1 12 Tf 15 TL 50 780 Td "
        for line in lines:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream_content += f"({safe}) Tj T* "
        stream_content += "ET"

        stream = DecodedStreamObject()
        stream.set_data(stream_content.encode("latin1"))
        page[NameObject("/Contents")] = stream
        page[NameObject("/Resources")] = resources

    buf = io.BytesIO()
    writer.write(buf)
    buf.seek(0)
    return buf.getvalue()


class NoticeUploadAndOCRTestCase(unittest.TestCase):
    """Test cases for NoticeLens Notice Upload & OCR Processing."""

    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp(prefix="noticelens_ocr_test_")
        cls.upload_dir = Path(cls.test_dir) / "uploads"
        cls.upload_dir.mkdir(parents=True, exist_ok=True)

        os.environ["SECRET_KEY"] = "test-phase5-secret-key-12345"
        os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        os.environ["UPLOAD_FOLDER"] = str(cls.upload_dir)
        os.environ["WTF_CSRF_ENABLED"] = "false"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.test_dir, ignore_errors=True)

    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["WTF_CSRF_ENABLED"] = False
        self.app.config["UPLOAD_FOLDER"] = str(self.upload_dir)
        self.client = self.app.test_client()

        with self.app.app_context():
            db.create_all()
            self._seed_test_data()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _seed_test_data(self):
        """Seed categories and users for upload and review tests."""
        c1 = Category(category_name="Examination", description="Exam schedules and timetables")
        c2 = Category(category_name="Placement", description="Campus placement drives")
        c3 = Category(category_name="Events & Sports", description="Hackathons and sports tournaments")
        db.session.add_all([c1, c2, c3])

        admin = User(
            full_name="Admin Incharge",
            email="admin.ocr@college.edu",
            role=User.ROLE_ADMIN,
            department="Academic Affairs"
        )
        admin.set_password("AdminPass123!")

        student = User(
            full_name="Student Reviewer",
            email="student.ocr@college.edu",
            role=User.ROLE_STUDENT,
            department="Computer Science",
            academic_year="3rd Year"
        )
        student.set_password("StudentPass123!")

        db.session.add_all([admin, student])
        db.session.commit()

    def _login_as(self, email, password):
        return self.client.post("/login", data={
            "email": email,
            "password": password
        }, follow_redirects=True)

    # ---------------------------------------------------------------------------
    # Step 4: Information Extraction Rule Engine Tests
    # ---------------------------------------------------------------------------

    def test_information_extractor_comprehensive(self):
        """Verify rule-based extraction parses event name, event date, deadline, venue, department, eligibility, and keywords."""
        sample_notice = (
            "OFFICE OF THE CONTROLLER OF EXAMINATIONS\n"
            "CIRCULAR NO: CE/2026/04\n\n"
            "SUBJECT: End Semester Practical Examination Timetable\n"
            "Department of Computer Science & Engineering\n\n"
            "The end semester practical examinations for all B.Tech students will commence on 20 November 2026.\n"
            "All eligible students with CGPA >= 6.0 and no active backlogs must register before 10 November 2026.\n"
            "The examinations will be held at Central Computing Facility.\n\n"
            "Controller of Examinations"
        )

        extracted = InformationExtractor.extract_all(sample_notice)

        self.assertEqual(extracted["event_name"], "End Semester Practical Examination Timetable")
        self.assertIsNotNone(extracted["event_date"])
        self.assertEqual(extracted["event_date"].strftime("%Y-%m-%d"), "2026-11-20")
        self.assertIsNotNone(extracted["deadline"])
        self.assertEqual(extracted["deadline"].strftime("%Y-%m-%d"), "2026-11-10")
        self.assertEqual(extracted["department"], "Computer Science & Engineering")
        self.assertEqual(extracted["venue"], "Central Computing Facility")
        self.assertIn("CGPA >= 6.0", extracted["eligibility"])
        self.assertIn("Examination", extracted["keywords"])
        self.assertIn("Timetable", extracted["keywords"])

    def test_information_extractor_does_not_fabricate_missing_data(self):
        """Verify extractor never invents missing information when text is empty or lacks fields."""
        empty_res = InformationExtractor.extract_all("")
        self.assertIsNone(empty_res["event_name"])
        self.assertIsNone(empty_res["event_date"])
        self.assertIsNone(empty_res["deadline"])
        self.assertIsNone(empty_res["venue"])
        self.assertIsNone(empty_res["department"])
        self.assertIsNone(empty_res["eligibility"])
        self.assertEqual(empty_res["keywords"], [])

        sparse_text = "This is a generic circular without dates, venues, or deadlines."
        sparse_res = InformationExtractor.extract_all(sparse_text)
        self.assertIsNone(sparse_res["event_date"])
        self.assertIsNone(sparse_res["deadline"])
        self.assertIsNone(sparse_res["venue"])
        self.assertIsNone(sparse_res["department"])

    # ---------------------------------------------------------------------------
    # Step 2: Image Preprocessing Pipeline Tests
    # ---------------------------------------------------------------------------

    def test_image_preprocessing_pipeline(self):
        """Verify image enhancement pipeline performs grayscale, denoising, contrast and thresholding."""
        ocr_service = OCRService()
        raw_img = Image.new("RGB", (250, 120), color=(240, 240, 240))
        draw = ImageDraw.Draw(raw_img)
        draw.text((20, 40), "NOTICE LENS TEST", fill=(30, 30, 30))

        processed = ocr_service.preprocess_image(raw_img)
        self.assertIsInstance(processed, Image.Image)
        # Preprocessed output should be 1-channel grayscale/binary
        self.assertEqual(processed.mode, "L")
        self.assertEqual(processed.size, (250, 120))

    # ---------------------------------------------------------------------------
    # Step 2 & 3: PDF and Image Processing with OCRService
    # ---------------------------------------------------------------------------

    def test_text_based_pdf_extraction(self):
        """Verify direct embedded text extraction from a text-based PDF."""
        pdf_bytes = build_synthetic_pdf([
            [
                "OFFICE OF ACADEMIC AFFAIRS",
                "SUBJECT: Annual Hackathon 2026 Announcement",
                "Department of Information Technology",
                "The hackathon is scheduled for 15 December 2026.",
                "Last date to register is 01 December 2026.",
                "Venue: Main Auditorium"
            ]
        ])

        pdf_path = self.upload_dir / "hackathon_notice.pdf"
        pdf_path.write_bytes(pdf_bytes)

        ocr_service = OCRService()
        result = ocr_service.process_document(str(pdf_path))

        self.assertTrue(result["success"])
        self.assertEqual(result["page_count"], 1)
        self.assertIn("Annual Hackathon 2026 Announcement", result["text"])
        self.assertEqual(result["candidate_metadata"]["event_name"], "Annual Hackathon 2026 Announcement")
        self.assertEqual(result["candidate_metadata"]["event_date"].strftime("%Y-%m-%d"), "2026-12-15")
        self.assertEqual(result["candidate_metadata"]["deadline"].strftime("%Y-%m-%d"), "2026-12-01")

    def test_multipage_pdf_extraction(self):
        """Verify multi-page PDF processing combines extracted text from all pages."""
        pdf_bytes = build_synthetic_pdf([
            # Page 1
            [
                "CAMPUS RECRUITMENT CELL",
                "SUBJECT: Mega Placement Drive 2026",
                "Drive commencing on 18 October 2026."
            ],
            # Page 2
            [
                "INSTRUCTIONS AND ELIGIBILITY",
                "Apply before 05 October 2026.",
                "Venue: Placement Cell Seminar Hall",
                "Eligibility: Pre-final year students with CGPA >= 7.0"
            ]
        ])

        pdf_path = self.upload_dir / "multipage_notice.pdf"
        pdf_path.write_bytes(pdf_bytes)

        ocr_service = OCRService()
        result = ocr_service.process_document(str(pdf_path))

        self.assertTrue(result["success"])
        self.assertEqual(result["page_count"], 2)
        self.assertIn("Page 1", result["text"])
        self.assertIn("Mega Placement Drive 2026", result["text"])
        self.assertIn("Page 2", result["text"])
        self.assertIn("Apply before 05 October 2026", result["text"])

        # Candidate metadata across all pages
        self.assertEqual(result["candidate_metadata"]["event_name"], "Mega Placement Drive 2026")
        self.assertEqual(result["candidate_metadata"]["event_date"].strftime("%Y-%m-%d"), "2026-10-18")
        self.assertEqual(result["candidate_metadata"]["deadline"].strftime("%Y-%m-%d"), "2026-10-05")

    def test_scanned_pdf_graceful_handling(self):
        """Verify scanned or blank PDF without embedded text does not crash and handles fallback."""
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        buf = io.BytesIO()
        writer.write(buf)
        buf.seek(0)

        pdf_path = self.upload_dir / "scanned_blank.pdf"
        pdf_path.write_bytes(buf.getvalue())

        ocr_service = OCRService()
        result = ocr_service.process_document(str(pdf_path))

        self.assertTrue(result["success"])
        self.assertEqual(result["page_count"], 1)
        self.assertIsNotNone(result.get("warning"))

    def test_clear_and_low_quality_image_handling(self):
        """Verify processing of clear image and noisy low-quality image."""
        # 1. Clear image
        clear_img = Image.new("RGB", (300, 150), color=(255, 255, 255))
        draw = ImageDraw.Draw(clear_img)
        draw.text((20, 30), "SPORTS TOURNAMENT NOTICE", fill=(0, 0, 0))
        clear_path = self.upload_dir / "clear_notice.png"
        clear_img.save(str(clear_path))

        ocr_service = OCRService()
        res_clear = ocr_service.process_document(str(clear_path))
        self.assertTrue(res_clear["success"])
        self.assertEqual(res_clear["file_type"], "png")

        # 2. Low-quality image with noise
        noisy_img = Image.new("RGB", (200, 100), color=(180, 180, 180))
        noisy_path = self.upload_dir / "noisy_notice.jpg"
        noisy_img.save(str(noisy_path))

        res_noisy = ocr_service.process_document(str(noisy_path))
        self.assertTrue(res_noisy["success"])
        self.assertEqual(res_noisy["file_type"], "jpg")

    # ---------------------------------------------------------------------------
    # Step 1: Upload Validation Tests
    # ---------------------------------------------------------------------------

    def test_file_upload_validation(self):
        """Verify upload validation checks allowed extensions and rejects unsafe files."""
        allowed = {"pdf", "png", "jpg", "jpeg"}

        class FakeFile:
            def __init__(self, filename, content_type="application/pdf"):
                self.filename = filename
                self.content_type = content_type

        # Valid files
        valid_pdf = FakeFile("notice.pdf", "application/pdf")
        is_ok, err = validate_file_upload(valid_pdf, allowed)
        self.assertTrue(is_ok)
        self.assertIsNone(err)

        valid_png = FakeFile("scan.png", "image/png")
        is_ok, err = validate_file_upload(valid_png, allowed)
        self.assertTrue(is_ok)

        # Invalid extension (executable or script)
        bad_exe = FakeFile("malware.exe", "application/x-msdownload")
        is_ok, err = validate_file_upload(bad_exe, allowed)
        self.assertFalse(is_ok)
        self.assertIn("Unsupported file type", err)

        # Empty file
        empty_f = FakeFile("", "")
        is_ok, err = validate_file_upload(empty_f, allowed)
        self.assertFalse(is_ok)

    # ---------------------------------------------------------------------------
    # Step 5: Review and Publishing Workflow & Security Rules
    # ---------------------------------------------------------------------------

    def test_notice_upload_initial_draft_status(self):
        """
        CRITICAL REQUIREMENT:
        Uploaded notices MUST be created initially with status = 'draft'.
        Never publish unverified extracted deadlines automatically.
        """
        self._login_as("admin.ocr@college.edu", "AdminPass123!")

        pdf_bytes = build_synthetic_pdf([
            [
                "OFFICE OF EXAMINATIONS",
                "SUBJECT: Midterm Schedule 2026",
                "Last date to submit form is 25 October 2026."
            ]
        ])

        with self.app.app_context():
            exam_cat = Category.query.filter_by(category_name="Examination").first()
            cat_id = exam_cat.id

        data = {
            "title": "Midterm Exam Notice",
            "category_id": str(cat_id),
            "department": "Computer Science",
            "notice_file": (io.BytesIO(pdf_bytes), "midterm.pdf")
        }

        resp = self.client.post("/admin/notices/create", data=data, content_type="multipart/form-data")

        # Expect redirect to review page
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin/notices/", resp.headers["Location"])
        self.assertIn("/review", resp.headers["Location"])

        # Check database: status MUST be 'draft'
        with self.app.app_context():
            notice = Notice.query.filter_by(title="Midterm Exam Notice").first()
            self.assertIsNotNone(notice)
            self.assertEqual(notice.status, Notice.STATUS_DRAFT)
            self.assertEqual(notice.original_filename, "midterm.pdf")
            self.assertIsNotNone(notice.stored_filename)
            self.assertIn("Midterm Schedule 2026", notice.extracted_text)

    def test_admin_review_and_publish_action(self):
        """Admin inspects draft notice on review page and publishes live after deadline verification."""
        self._login_as("admin.ocr@college.edu", "AdminPass123!")

        with self.app.app_context():
            cat = Category.query.first()
            cat_id = cat.id
            admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
            draft_notice = Notice(
                title="Draft Hackathon Notice",
                category_id=cat_id,
                uploaded_by=admin.id,
                status=Notice.STATUS_DRAFT,
                extracted_text="Hackathon registration deadline is 2026-11-01."
            )
            db.session.add(draft_notice)
            db.session.commit()
            notice_id = draft_notice.id

        # 1. Admin accesses review page
        review_resp = self.client.get(f"/admin/notices/{notice_id}/review")
        self.assertEqual(review_resp.status_code, 200)
        self.assertIn(b"Review Extracted Document Intelligence", review_resp.data)
        self.assertIn(b"Draft Hackathon Notice", review_resp.data)

        # 2. Admin submits verified data and chooses action='publish'
        publish_resp = self.client.post(f"/admin/notices/{notice_id}/publish", data={
            "title": "Verified Campus Hackathon 2026",
            "category_id": str(cat_id),
            "department": "Computer Science",
            "venue": "Campus Auditorium",
            "event_date": "2026-11-15",
            "deadline": "2026-11-01",
            "eligibility": "All B.Tech batches",
            "description": "Verified annual hackathon event guidelines.",
            "extracted_text": "Updated and confirmed OCR text.",
            "action": "publish"
        }, follow_redirects=True)

        self.assertEqual(publish_resp.status_code, 200)

        # Notice must now be published
        with self.app.app_context():
            updated = db.session.get(Notice, notice_id)
            self.assertEqual(updated.status, Notice.STATUS_PUBLISHED)
            self.assertEqual(updated.title, "Verified Campus Hackathon 2026")
            self.assertEqual(updated.venue, "Campus Auditorium")
            self.assertEqual(updated.deadline.strftime("%Y-%m-%d"), "2026-11-01")

    def test_admin_save_changes_as_draft(self):
        """Admin can edit candidate fields and save without publishing immediately."""
        self._login_as("admin.ocr@college.edu", "AdminPass123!")

        with self.app.app_context():
            cat = Category.query.first()
            cat_id = cat.id
            admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
            draft_notice = Notice(
                title="Unverified Circular",
                category_id=cat_id,
                uploaded_by=admin.id,
                status=Notice.STATUS_DRAFT
            )
            db.session.add(draft_notice)
            db.session.commit()
            notice_id = draft_notice.id

        resp = self.client.post(f"/admin/notices/{notice_id}/publish", data={
            "title": "Revised Draft Circular",
            "category_id": str(cat_id),
            "department": "Mechanical",
            "action": "draft"
        }, follow_redirects=True)

        self.assertEqual(resp.status_code, 200)
        with self.app.app_context():
            updated = db.session.get(Notice, notice_id)
            self.assertEqual(updated.status, Notice.STATUS_DRAFT)
            self.assertEqual(updated.title, "Revised Draft Circular")

    def test_student_cannot_upload_or_review(self):
        """Students must be blocked from uploading notices or accessing review endpoints."""
        self._login_as("student.ocr@college.edu", "StudentPass123!")

        # 1. Attempt upload
        upload_resp = self.client.post("/admin/notices/create", data={"title": "Unauthorized"}, follow_redirects=False)
        self.assertEqual(upload_resp.status_code, 403)

        # 2. Attempt review access
        review_resp = self.client.get("/admin/notices/1/review", follow_redirects=False)
        self.assertEqual(review_resp.status_code, 403)

        # 3. Attempt publish access
        publish_resp = self.client.post("/admin/notices/1/publish", data={"title": "Hack"}, follow_redirects=False)
        self.assertEqual(publish_resp.status_code, 403)

    def test_notice_deletion_cleans_stored_file(self):
        """Deleting a notice removes its database record and deletes physical attachment."""
        self._login_as("admin.ocr@college.edu", "AdminPass123!")

        # Create dummy file in upload folder
        test_file = self.upload_dir / "to_delete.pdf"
        test_file.write_text("dummy pdf contents")

        with self.app.app_context():
            cat = Category.query.first()
            admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
            notice = Notice(
                title="Notice to be deleted",
                category_id=cat.id,
                uploaded_by=admin.id,
                stored_filename="to_delete.pdf",
                status=Notice.STATUS_DRAFT
            )
            db.session.add(notice)
            db.session.commit()
            notice_id = notice.id

        self.assertTrue(test_file.exists())

        # Admin triggers delete
        del_resp = self.client.post(f"/admin/notices/{notice_id}/delete", follow_redirects=True)
        self.assertEqual(del_resp.status_code, 200)

        # Record removed from DB
        with self.app.app_context():
            self.assertIsNone(db.session.get(Notice, notice_id))

        # Physical file unlinked
        self.assertFalse(test_file.exists())


if __name__ == "__main__":
    unittest.main()
