# NoticeLens – College Notice Intelligence Platform

NoticeLens is a web-based intelligence platform designed to ingest, digitize, and intelligently categorize college campus notices and circulars. Built on a modular Python Flask architecture, it features a robust relational database layer targeting MySQL, an Optical Character Recognition (OCR) and Information Extraction pipeline, role-based access control, and a modern SaaS interface.

---

## 📌 Status & Milestones

- ✅ **Phase 1: Project Initialization** (Modular Flask factory, Vanilla JS frontend, decoupled OCR service, logging).
- ✅ **Phase 2: Database & Backend Architecture** (MySQL relational schema, SQLAlchemy models, secure hashing, duplicate prevention, student/admin access controls, test suite).
- ✅ **Phase 3: Modern SaaS Frontend Development** (6 responsive pages: Landing, Login, Register, Student Dashboard, Admin Command Center, Notice Details).
- ✅ **Phase 4: Authentication & Role-Based Access Control** (Student registration, Admin/Student login, PBKDF2 password hashing, session management, logout, `@login_required` & `@admin_required` route guards, CSRF synchronizer tokens, input validation, flash alerts, 403 Forbidden pages).
- ✅ **Phase 5: Notice Upload & OCR Processing** (Document upload interface in Admin Command Center, Pillow image enhancement pipeline, pypdf embedded extraction, multi-page text aggregation, Tesseract OCR integration, rule-based candidate metadata extractor without fabrication, draft-status enforcement, and administrator review/verification publishing workflow).

---

## 📂 Project Architecture & Directory Layout

```text
Notice/
├── .env                      # Local environment configuration (git-ignored)
├── .env.example              # Environment variables template for team setup
├── .gitignore                # Production-grade git-ignore specifications
├── config.py                 # Multi-environment configuration classes (Dev, Test, Prod)
├── requirements.txt          # Python dependencies (Flask, SQLAlchemy, Pillow, pypdf, pytesseract)
├── run.py                    # Application launch entry point
├── init_db.py                # Database initialization, table creation & baseline seeding script
├── schema.sql                # Pure SQL DDL schema for MySQL 8.0+ / MariaDB
├── README.md                 # Complete documentation and setup guide
├── uploads/                  # Notice document and image upload staging folder (UUID-secured)
│   └── .gitkeep
├── tests/                    # Automated unit and integration test suite (51 Tests)
│   ├── __init__.py
│   ├── test_app.py           # Web routes, API endpoints, and static assets test cases
│   ├── test_database.py      # Database models, CRUD, duplicate prevention & role permissions
│   ├── test_pages.py         # SaaS frontend pages and component test cases
│   ├── test_auth.py          # Authentication, CSRF, session & access control test cases
│   └── test_ocr_upload.py    # Document upload, OCR preprocessing, rule extraction & review workflow
└── app/                      # Application core package (Application Factory Pattern)
    ├── __init__.py           # Flask app factory, session loading, CSRF hook, error handlers
    ├── models/               # SQLAlchemy ORM relational models
    │   ├── __init__.py       # Exports: User, Category, Notice, SavedNotice, ReminderSetting
    │   ├── user.py           # User model with role checks & PBKDF2:SHA256 password hashing
    │   ├── category.py       # Notice categorization taxonomy
    │   ├── notice.py         # Notice metadata, OCR extracted text, event dates, deadlines, draft/published status
    │   ├── saved_notice.py   # Bookmarks with UniqueConstraint(user_id, notice_id)
    │   └── reminder.py       # Deadline & event reminder alert configurations
    ├── routes/               # Modular Blueprint routing layer
    │   ├── __init__.py
    │   └── main_routes.py    # Route handlers with auth guards, document upload, OCR review, file serving
    ├── services/             # Decoupled business and processing services
    │   ├── __init__.py
    │   ├── ocr_service.py    # Isolated OCR pipeline (Pillow preprocessing, pypdf, Tesseract)
    │   ├── extractor.py      # Rule-based Information Extractor (Dates, Deadlines, Venues, Eligibility)
    │   └── data_access.py    # Reusable data access layer (DAL) with transaction safety
    ├── static/               # Client-side static assets
    │   ├── css/
    │   │   └── style.css     # Unified CSS3 design system (with alerts, cards, forms, dropzones)
    │   ├── js/
    │   │   └── main.js       # Vanilla JS: live search, bookmarking, modals, drag-and-drop, upload status
    │   └── images/
    │       ├── .gitkeep
    │       └── logo.svg      # NoticeLens vector logo and favicon
    ├── templates/            # Jinja2 layout and views
    │   ├── base.html         # Master layout (Navbar with auth states, flash alerts, CSRF meta)
    │   ├── index.html        # Page 1: SaaS Landing Page
    │   ├── login.html        # Page 2: Login Page with demo credentials autofill & CSRF
    │   ├── register.html     # Page 3: Student Registration with backend validation
    │   ├── student_dashboard.html # Page 4: Student Intelligence Portal (Protected)
    │   ├── admin_dashboard.html   # Page 5: Admin Command Center (Upload modal, Notice management)
    │   ├── admin_review.html      # Page 6: Candidate Intelligence Review & Verification Portal
    │   ├── notice_details.html    # Page 7: Circular Details, Document Canvas & File Downloads
    │   └── errors/           # Custom error pages
    │       ├── 403.html      # 403 Forbidden - Access Denied page
    │       └── 404.html      # 404 Not Found page
    └── utils/                # Helper utilities
        ├── __init__.py       # Filename sanitization, UUID generation & MIME/extension validation
        ├── security.py       # Hashing, CSRF tokens, @login_required & @admin_required guards
        └── validators.py     # Backend email, password, and form data validators
```

---

## 🔍 OCR Processing & Information Extraction Architecture (Phase 5)

### 1. Document Upload & File Handling
- **Supported Formats**: PDF, PNG, JPG, JPEG (up to 16MB).
- **Validation**: Multi-layer validation checking both filename extensions and actual MIME types (`application/pdf`, `image/png`, `image/jpeg`).
- **Storage Security**: Files are stored with cryptographically unique UUID prefixes (`uuid4().hex[:12] + '_' + secure_filename`) to completely prevent directory traversal, overwrite attacks, or unauthorized execution.
- **Serving Route**: Protected file delivery through `/uploads/<filename>` ensuring safe, verified local disk access with path validation.

### 2. Image Preprocessing Pipeline (`app/services/ocr_service.py`)
To maximize OCR accuracy from low-quality scans and phone captures, uploaded images pass through a multi-stage Pillow enhancement pipeline:
1. **Grayscale Conversion**: Image converted to single-channel luminance (`mode="L"`).
2. **Noise Reduction**: 3x3 Median filtering applied to eliminate scan artifacts, salt-and-pepper noise, and paper grain.
3. **Contrast Enhancement**: Contrast increased by 1.8x to separate faded text ink from tinted backgrounds.
4. **Sharpness Enhancement**: High-frequency edges sharpened by 1.4x for clearer character glyphs.
5. **Binarization / Thresholding**: Adaptive point thresholding to create crisp high-contrast black text on pure white background.

### 3. PDF Document Processing (`pypdf` + OCR Fallback)
- **Direct Digital Text Extraction**: Embedded text streams across all pages are directly extracted using `pypdf.PdfReader`.
- **Multi-page Aggregation**: Pages are indexed and demarcated (`--- Page 1 ---`, `--- Page 2 ---`), combining all pages into a unified document context.
- **Scanned PDF Fallback**: When a PDF lacks embedded text streams (scanned circular), individual page image streams are extracted and fed through the Pillow enhancement pipeline and Tesseract OCR engine.

### 4. Rule-Based Information Extraction (`app/services/extractor.py`)
Structured candidate metadata is extracted using contextual regex patterns and heuristics:
- **Event Name**: Identifies explicit subject headers (`SUBJECT:`, `REGARDING:`, `SUB:`), uppercase headlines, or circular title lines.
- **Commencement Date**: Identifies event/exam start dates (`commences on`, `event date`, `scheduled on`, `conducted on`, `held on`) and parses calendar dates across 11 standard formats.
- **Submission / Registration Deadline**: Identifies critical cutoff phrasing (`deadline`, `last date`, `submit before`, `due date`, `apply by`, `on or before`).
- **Venue / Location**: Contextually extracts campus locations (`auditorium`, `seminar hall`, `block`, `central computing facility`, `sports ground`, `room no`).
- **Target Department**: Matches against known institutional departments and administrative boards.
- **Eligibility Criteria**: Detects semester/year criteria, CGPA thresholds (`CGPA >= 6.0`), and backlog restrictions.
- **Categorization Keywords**: Detects circular tags (`Examination`, `Placement`, `Timetable`, `Hackathon`, etc.).
- **Strict Non-Fabrication Rule**: The extractor *never invents or fabricates missing information*. If a field cannot be identified with high confidence, it remains `None`.

### 5. Review & Publishing Verification Workflow (`app/templates/admin_review.html`)
- **CRITICAL SAFETY GUARANTEE**: *Newly ingested notices are saved strictly in `status='draft'`. Unverified extracted deadlines are NEVER automatically published to students.*
- Upon upload, administrators are immediately redirected to the dedicated review portal (`/admin/notices/<id>/review`).
- The review interface displays:
  - **Original Document Viewer**: Embedded high-fidelity viewer for PDFs or full-resolution image preview.
  - **Editable Extracted OCR Text**: Full raw extracted transcript, allowing administrators to correct OCR typos before indexing.
  - **Candidate Metadata Editor**: Pre-filled inputs for title, category, department, venue, event date, eligibility, and a prominently highlighted **Deadline Verification Badge**.
- Administrator has two explicit choices:
  - **"Verify & Publish Live"**: Transitions notice status to `published`, immediately surfacing it on the student dashboard, search index, and homepage.
  - **"Save Changes as Draft"**: Preserves all corrections in `status='draft'` for future administrative approval.

---

## 🔒 Security & Access Control

1. **Role-Based Guards**:
   - Only administrators (`@admin_required`) can access `/admin/notices/create`, `/admin/notices/<id>/review`, `/admin/notices/<id>/publish`, and `/admin/notices/<id>/delete`.
   - Students attempting to reach these routes directly receive **HTTP 403 Forbidden**.
2. **CSRF Protection**:
   - Cryptographically strong synchronizer tokens validated on all upload, review, and delete form submissions.
3. **Safe Redirections & Clean File Unlinking**:
   - Deleting a notice cleanly unlinks and removes its physical attachment from the disk storage.

---

## 🧪 Automated Testing Suite (51 Tests)

NoticeLens includes a comprehensive 51-test automated suite with 100% passing tests:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

**Results:**
```text
----------------------------------------------------------------------
Ran 51 tests in 37.436s

OK
```

#### Test Suite Breakdown:
- **`tests/test_ocr_upload.py` (13 Phase 5 OCR & Upload Tests)**:
  - `test_information_extractor_comprehensive`: Verifies multi-field extraction from realistic circular text.
  - `test_information_extractor_does_not_fabricate_missing_data`: Guarantees non-fabrication of missing dates/venues.
  - `test_image_preprocessing_pipeline`: Tests Pillow grayscale, contrast, noise filtering, and thresholding.
  - `test_text_based_pdf_extraction`: Tests direct text extraction and metadata parsing from PDF documents.
  - `test_multipage_pdf_extraction`: Tests combining multi-page PDFs into unified text stream.
  - `test_scanned_pdf_graceful_handling`: Tests graceful fallback for scanned/empty PDFs without crashing.
  - `test_clear_and_low_quality_image_handling`: Tests processing of clear and noisy/low-contrast images.
  - `test_file_upload_validation`: Enforces extension and MIME-type white-listing; rejects executables.
  - `test_notice_upload_initial_draft_status`: Confirms uploaded notices strictly enter `draft` status.
  - `test_admin_review_and_publish_action`: Confirms admin review and live publication workflow.
  - `test_admin_save_changes_as_draft`: Confirms saving draft corrections without publishing.
  - `test_student_cannot_upload_or_review`: Confirms students are blocked (HTTP 403) from upload and review.
  - `test_notice_deletion_cleans_stored_file`: Confirms deletion removes database record and disk file.
- **`tests/test_auth.py` (13 Authentication & CSRF Tests)**
- **`tests/test_database.py` (11 Relational & Security Tests)**
- **`tests/test_pages.py` (8 Frontend Pages Tests)**
- **`tests/test_app.py` (6 API & Static Asset Tests)**

---

## 🏃 Running & Demonstrating Notice Upload & OCR

1. **Start the Flask Application**:
   ```powershell
   .\.venv\Scripts\python.exe run.py
   ```
2. **Sign In as Administrator**:
   - Open `http://127.0.0.1:5000/login` in your browser.
   - Click **"Admin Account"** (`admin@college.edu` / `AdminPassword123!`) to log in.
3. **Upload a Notice Document**:
   - In the Admin Command Center, click **"Upload Circular"**.
   - Select or drag-and-drop a PDF, PNG, or JPG circular.
   - Observe live file size and format validation in the modal.
   - Click **"Upload & Extract with OCR"**.
4. **Review Extracted Intelligence**:
   - Notice that the notice is created in **Draft** mode.
   - View the original document preview on the left alongside the editable raw OCR text.
   - Review and verify the candidate metadata, deadline date, and category on the right.
   - Click **"Verify & Publish Live"** to release the notice to all students.
5. **Verify as Student**:
   - Log out and log in as a student (`student@college.edu` / `StudentPassword123!`).
   - Observe the published circular appearing on the student dashboard with verified deadlines, downloadable attachment, and bookmarking.
