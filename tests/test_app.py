import unittest
from app import create_app
from app.services.ocr_service import OCRService


class NoticeLensInitializationTestCase(unittest.TestCase):
    """Test suite for Phase 1 initialization verification."""

    def setUp(self):
        self.app = create_app("testing")
        self.app_context = self.app.app_context()
        self.app_context.push()
        from app import db
        db.create_all()
        self.client = self.app.test_client()

    def tearDown(self):
        from app import db
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    def test_homepage_loads(self):
        """Verify the homepage returns 200 OK and renders NoticeLens branding."""
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("NoticeLens", response.get_data(as_text=True))
        self.assertIn("College Notice", response.get_data(as_text=True))

    def test_health_api(self):
        """Verify the /api/health endpoint returns JSON with operational status."""
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["status"], "healthy")
        self.assertEqual(data["service"], "NoticeLens Intelligence Platform")

    def test_system_status_api(self):
        """Verify the /api/status endpoint returns configuration data."""
        response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["status"], "operational")
        self.assertEqual(data["app_name"], "NoticeLens")

    def test_ocr_service_isolation(self):
        """Verify OCRService can be instantiated and decoupled from routes."""
        ocr = OCRService()
        self.assertTrue(ocr.is_supported_format("circular.pdf"))
        self.assertTrue(ocr.is_supported_format("notice.png"))
        self.assertFalse(ocr.is_supported_format("document.exe"))

        result = ocr.extract_text("non_existent_file.png")
        self.assertFalse(result["success"])

    def test_static_assets(self):
        """Verify static CSS, JS, and image assets are accessible."""
        css_resp = self.client.get("/static/css/style.css")
        self.assertEqual(css_resp.status_code, 200)
        css_resp.close()

        js_resp = self.client.get("/static/js/main.js")
        self.assertEqual(js_resp.status_code, 200)
        js_resp.close()

        logo_resp = self.client.get("/static/images/logo.svg")
        self.assertEqual(logo_resp.status_code, 200)
        logo_resp.close()

    def test_categories_and_notices_api(self):
        """Verify /api/categories and /api/notices return 200 OK."""
        cat_resp = self.client.get("/api/categories")
        self.assertEqual(cat_resp.status_code, 200)
        self.assertTrue(cat_resp.get_json()["success"])

        notice_resp = self.client.get("/api/notices")
        self.assertEqual(notice_resp.status_code, 200)
        self.assertTrue(notice_resp.get_json()["success"])


if __name__ == "__main__":
    unittest.main()
