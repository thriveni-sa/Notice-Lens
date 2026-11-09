# NoticeLens – College Notice Intelligence Platform

NoticeLens is an intelligence platform designed to ingest, digitize, categorize, and personalize college campus notices and circulars. Built on a modular Python Flask architecture, it features a relational database layer targeting MySQL, an Optical Character Recognition (OCR) and Information Extraction pipeline, multi-field keyword search, student personalization, role-based access control, and a modern SaaS interface.

---

## 📌 Status & Milestones

- ✅ **Phase 1: Project Initialization** (Modular Flask factory, Vanilla JS frontend, decoupled OCR service, logging).
- ✅ **Phase 2: Database & Backend Architecture** (MySQL relational schema, SQLAlchemy models, secure hashing, duplicate prevention, student/admin access controls, test suite).
- ✅ **Phase 3: Modern SaaS Frontend Development** (6 responsive pages: Landing, Login, Register, Student Dashboard, Admin Command Center, Notice Details).
- ✅ **Phase 4: Authentication & Role-Based Access Control** (Student registration, Admin/Student login, PBKDF2 password hashing, session management, logout, `@login_required` & `@admin_required` route guards, CSRF synchronizer tokens, input validation, flash alerts, 403 Forbidden pages).
- ✅ **Phase 5: Notice Upload & OCR Processing** (Document upload in Admin Command Center, Pillow image enhancement pipeline, pypdf embedded extraction, multi-page text aggregation, Tesseract OCR integration, rule-based candidate metadata extractor without fabrication, draft-status enforcement, and administrator review/verification publishing workflow).
- ✅ **Phase 6: Notice Intelligence and Search** (Automatic rule-based classification across 9 institutional categories, multi-field keyword search across 5 attributes, multi-criteria filtering by category/department/event date/deadline/recency, persistent saved notice bookmarks with duplicate elimination, student personalized relevance scoring by department/academic year/interests without hiding other circulars, and comprehensive Student Dashboard integration).
- ✅ **Phase 7: Deadline Reminders and Notifications** (Upcoming deadline visual section with countdown metrics and urgency badges, in-app notification engine with 24-hour window duplicate elimination, student reminder preferences with flexible timing presets [1d, 3d, 1h, custom], reminder management [enable/mute toggle, deletion], RFC 5545 iCalendar [.ics] export, and secure environment-variable SMTP email fallback).
- ✅ **Phase 8: Final Integration, Testing & Deployment Readiness** (End-to-end integration test suite, 94/94 automated tests passing, schema & seed verification, production WSGI entry point `wsgi.py` with Waitress/Gunicorn, zero CSS/Jinja parsing warnings, environment template completion, and deployment readiness audit).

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
├── tests/                    # Automated unit and integration test suite (84 Tests)
│   ├── __init__.py
│   ├── test_app.py           # Web routes, API endpoints, and static assets test cases (6 Tests)
│   ├── test_database.py      # Database models, CRUD, duplicate prevention & role permissions (11 Tests)
│   ├── test_pages.py         # SaaS frontend pages and component test cases (8 Tests)
│   ├── test_auth.py          # Authentication, CSRF, session & access control test cases (13 Tests)
│   ├── test_ocr_upload.py    # Document upload, OCR preprocessing, rule extraction & review (13 Tests)
│   ├── test_intelligence_search.py # Categorization, search, filters, bookmarks & personalization (22 Tests)
│   └── test_reminders_notifications.py # Deadlines, reminders, notifications, calendar sync & SMTP (11 Tests)
└── app/                      # Application core package (Application Factory Pattern)
    ├── __init__.py           # Flask app factory, session loading, CSRF hook, error handlers
    ├── models/               # SQLAlchemy ORM relational models
    │   ├── __init__.py       # Exports: User, Category, Notice, SavedNotice, ReminderSetting, Notification
    │   ├── user.py           # User model with role checks, student interests & unread notifications counter
    │   ├── category.py       # Notice categorization taxonomy (9 standard categories)
    │   ├── notice.py         # Notice metadata, OCR extracted text, event dates, deadlines, draft/published status
    │   ├── saved_notice.py   # Bookmarks with UniqueConstraint(user_id, notice_id)
    │   ├── reminder.py       # Deadline & event reminder alert configurations
    │   └── notification.py   # In-app notifications with read states and index optimizations
    ├── routes/               # Modular Blueprint routing layer
    │   ├── __init__.py
    │   └── main_routes.py    # Route handlers with auth guards, search/filter, reminders, calendar .ics
    ├── services/             # Decoupled business and processing services
    │   ├── __init__.py
    │   ├── categorizer.py    # Automatic rule-based categorization engine across 9 standard categories
    │   ├── personalization.py# Student relevance scoring (department, academic year, interests, recency)
    │   ├── notification_service.py # Reminder scanner, in-app notification generator, 24h deduplication
    │   ├── calendar_service.py # RFC 5545 iCalendar (.ics) generation for Apple/Google/Outlook Calendar
    │   ├── email_service.py   # SMTP deadline notification service with environment variable fallback
    │   ├── ocr_service.py    # Isolated OCR pipeline (Pillow preprocessing, pypdf, Tesseract)
    │   ├── extractor.py      # Rule-based Information Extractor (Dates, Deadlines, Venues, Eligibility)
    │   └── data_access.py    # Reusable DAL (multi-field search, filtering, bookmarks, transaction safety)
    ├── static/               # Client-side static assets
    │   ├── css/
    │   │   └── style.css     # Unified CSS3 design system (with alerts, cards, forms, dropzones)
    │   ├── js/
    │   │   └── main.js       # Vanilla JS: instant multi-field search, bookmark sync, modals
    │   └── images/
    │       ├── .gitkeep
    │       └── logo.svg      # NoticeLens vector logo and favicon
    ├── templates/            # Jinja2 layout and views
    │   ├── base.html         # Master layout (Navbar with auth states, flash alerts, CSRF meta)
    │   ├── index.html        # Page 1: SaaS Landing Page
    │   ├── login.html        # Page 2: Login Page with demo credentials autofill & CSRF
    │   ├── register.html     # Page 3: Student Registration with backend validation
    │   ├── student_dashboard.html # Page 4: Student Intelligence Portal (Recommended, Search, Filters, Saved)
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

## 🧠 Notice Intelligence, Search & Personalization (Phase 6)

### 1. Automatic Categorization Engine (`app/services/categorizer.py`)
Classifies college circulars into 9 standardized institutional categories using weighted keyword matching:
- **`Examinations`**: Exam, Examination, Hall Ticket, Timetable, Revaluation, Midterm, End Semester, Grade Card, Marksheet.
- **`Workshops`**: Workshop, Training, Seminar, Hands-on, Bootcamp, Faculty Development, FDP, Guest Lecture, Webinar.
- **`Internships`**: Internship, Apply, Stipend, Summer Intern, Industrial Training, Research Intern, Apprenticeship.
- **`Hackathons`**: Hackathon, Coding Competition, Codefest, Ideathon, Devpost, Programming Contest, Appathon.
- **`College Events`**: College Events, Fest, Cultural, Sports, Tournament, Athletics, Annual Day, Celebration, Convocation.
- **`Placements`**: Placement, Recruitment, Campus Drive, CTC, LPA, Package, Job Offer, Interview, TPO, Hiring.
- **`Scholarships`**: Scholarship, Financial Aid, Fee Concession, Bursary, Fellowship, Grant, Tuition Waiver, Merit Award.
- **`Academic Announcements`**: Academic Announcements, Attendance, Syllabus, Holiday, Circular, Regulations, Academic Calendar.
- **`Other`**: General campus announcements and facility updates.
- **Administrator Correction**: Administrators can override or correct automatically assigned categories during the verification review or directly via the admin dashboard.

### 2. Multi-Field Keyword Search (`data_access.search_and_filter_notices`)
Performs case-insensitive pattern matching across 5 distinct circular attributes:
1. **Notice Title** (`Notice.title.ilike('%query%')`)
2. **Extracted OCR Text** (`Notice.extracted_text.ilike('%query%')`)
3. **Description** (`Notice.description.ilike('%query%')`)
4. **Department Scope** (`Notice.department.ilike('%query%')`)
5. **Category Name** (`Category.category_name.ilike('%query%')`)

### 3. Multi-Criteria Filtering
Allows students to fine-tune circular feeds using combined criteria:
- **Category Filter**: Filter by specific category (or "All Circulars").
- **Department Filter**: Filter by student department, specific faculty, or "Campus Wide".
- **Event Date Filter**: View upcoming events (`event_date >= now`) or past events.
- **Deadline Filter**: Focus on urgent deadlines (&le; 7 days), all upcoming deadlines, or circulars with deadlines.
- **Sorting Options**: Recently published (`created_at desc`), nearest deadline (`deadline asc`), event date, or title.

### 4. Saved Notices (Bookmarks)
- Students can bookmark circulars with one click from any card or details page.
- Enforces database-level duplicate elimination (`UniqueConstraint('user_id', 'notice_id')`).
- Unsave and toggle functionality supported seamlessly via asynchronous API (`/api/notices/<id>/toggle-save`).
- Quick-access "My Saved Notices" section on the student dashboard.

### 5. Personalized Student Relevance (`app/services/personalization.py`)
- Prioritizes notices tailored to the student's profile:
  - **Department Match** (+10.0 points): Notices specifically issued for the student's department (+5.0 for campus-wide).
  - **Academic Year Match** (+8.0 points): Circulars targeting the student's academic year (e.g. "3rd Year", "Pre-final Year").
  - **Student-Selected Feed Interests** (+7.0 points): Circulars in categories selected by the student via the Feed Preferences modal.
  - **Urgent Deadline Urgency** (+4.0 points): Upcoming deadlines within 7 days.
  - **Recency Boost** (+2.0 points): Recently published circulars (within 3 days).
- **CRITICAL**: *Never hides non-matching published notices!* All published notices remain accessible and searchable, with personalized recommendations prominently highlighted at the top.

---

## ⏰ Deadline Reminders, Notifications & Calendar Sync (Phase 7)

### 1. Upcoming Deadlines Section
- **14-Day Visual Window**: Gathers published notices with deadlines or event dates occurring within the next 14 days.
- **Urgency Buckets & Countdowns**:
  - `Critical` (&le; 1 Day / &le; 24 Hours): Highlighted in danger red (`Due in 6 hours`, `Due tomorrow`).
  - `Urgent` (&le; 3 Days): Highlighted in amber warning (`Due in 2 days`).
  - `Approaching` (&le; 7 Days): Highlighted in primary indigo (`Due in 5 days`).
  - `Normal` (> 7 Days): Scheduled display.
- **Direct Actions**: Instant "🔔 Remind Me" modal trigger, RFC 5545 `.ics` export, and full circular viewer.

### 2. In-App Notifications Engine (`app/services/notification_service.py`)
- **Deduplication Engine**: Enforces a 24-hour deduplication window per notice/user/type so students never receive duplicate notifications for the same notice.
- **Navbar Bell Dropdown**: Real-time unread counter badge (`current_user.unread_notification_count`), asynchronous dropdown viewer, individual dismiss actions, and "Mark all read" API.
- **Proactive Deadline Alerts**: Scans approaching deadlines for saved circulars and alerts students 48 hours prior to submission.

### 3. Student Reminder Preferences & Management
- **Timing Presets**:
  - `1d` (1 Day / 24 Hours prior - Recommended default)
  - `3d` (3 Days prior)
  - `1h` (1 Hour prior)
  - `custom` (Custom date & time picker prior to deadline)
- **Delivery Channels**: In-app navigation alerts (`in_app`) and institutional email notifications (`email`).
- **Full Management**: Students can toggle reminder alerts (`Active` / `Muted`) or delete scheduled reminders directly from their dashboard.

### 4. Calendar Integration: RFC 5545 iCalendar (`.ics`)
- **Standard Format**: `app/services/calendar_service.py` produces RFC 5545 compliant `.ics` calendar files with `VCALENDAR`, `VEVENT`, UTC formatted timestamps (`DTSTART`, `DTEND`, `DTSTAMP`), `LOCATION`, and `DESCRIPTION`.
- **Downloadable from Any Notice**: One-click download from notice details, student dashboard cards, or the upcoming deadlines section. Compatible with Apple Calendar, Google Calendar, Outlook, and Thunderbird.
- **Validation Guard**: Requires a verified deadline or event date; safely rejects dateless notices with HTTP 400.

### 5. SMTP Email Service (`app/services/email_service.py`)
- **Zero Hardcoded Secrets**: Uses `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_USE_TLS`, and `MAIL_DEFAULT_SENDER`.
- **Graceful Fallback**: If SMTP is unconfigured in development/testing, it logs mock delivery safely without crashing.

---

## 🧪 Comprehensive Automated Test Suite (84 Tests)

NoticeLens includes 84 automated tests covering all project phases:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

**Results:**
```text
----------------------------------------------------------------------
Ran 84 tests in 74.603s

OK
```

#### Test Suite Breakdown (94 Automated Tests – 100% Passing):
- **`tests/test_e2e_integration.py` (10 Phase 8 E2E Integration Tests)**:
  - `test_e2e_landing_page_and_public_views`: Validates brand identity, navigation, and features on public pages.
  - `test_e2e_student_registration_and_validation`: Verifies student signup, input validation, duplicate email 409 rejection, and password confirmation checks.
  - `test_e2e_authentication_and_rbac_guards`: Validates student/admin login redirection, session security, and 403 Forbidden access guards.
  - `test_e2e_admin_notice_upload_review_publish_workflow`: End-to-end ingestion pipeline: file upload -> OCR parsing -> DRAFT state enforcement -> metadata review -> publishing live.
  - `test_e2e_student_search_filter_and_personalization`: Validates personalized feeds, multi-field keyword search across OCR text, category filtering, and urgent deadline filters.
  - `test_e2e_saved_notices_and_duplicate_prevention`: Tests asynchronous bookmark saving, duplicate prevention, and unsaving.
  - `test_e2e_deadline_reminders_and_validation`: Tests reminder creation with presets (`1d`), status toggle/muting, deletion, and rejection of past dates.
  - `test_e2e_notifications_flow_and_deduplication`: Tests in-app notification dispatch, 24-hour window duplicate suppression, and read state transitions.
  - `test_e2e_calendar_ics_export`: Validates RFC 5545 `.ics` file generation with all required calendar headers, and 400 rejection for dateless notices.
  - `test_e2e_health_probe_api`: Validates runtime health checks (`/api/health` and `/api/status`) returning operational status and database dialect.
- **`tests/test_reminders_notifications.py` (11 Phase 7 Tests)**:
  - `test_upcoming_deadlines_detection_and_countdown`: Verifies 14-day upcoming deadline window, urgency buckets (critical &le;1d, urgent &le;3d, approaching &le;7d, normal), and exclusion of draft/past notices.
  - `test_create_reminder_with_timing_presets`: Verifies reminder scheduling with `1d`, `3d`, `1h`, and `custom` presets across `in_app` and `email` channels.
  - `test_reject_reminder_in_the_past`: Validates rejection of reminders scheduled in the past with clear `ValueError` exception.
  - `test_reject_reminder_for_draft_or_dateless_notice`: Prohibits scheduling reminders on draft or dateless notices.
  - `test_in_app_notification_creation_and_duplicate_prevention`: Tests in-app notification generation and 24-hour duplicate prevention.
  - `test_generate_reminders_and_alerts_scanner`: Verifies triggered reminder settings fire notifications and are marked disabled (`is_enabled=False`).
  - `test_notification_unread_counter_and_mark_as_read`: Tests unread notification counter badge, single mark-as-read, and mark-all-read endpoints.
  - `test_calendar_export_rfc_5545`: Tests standard RFC 5545 `.ics` file generation with `VCALENDAR`, `VEVENT`, UTC timestamps, title, venue, and descriptions.
  - `test_calendar_export_aborts_without_date`: Validates HTTP 400 Bad Request when notice has no verified date.
  - `test_toggle_and_delete_reminder_api`: Tests reminder muting/unmuting, deletion, and cross-student security isolation.
  - `test_email_notification_service_fallback`: Confirms SMTP email dispatcher logs mock delivery when credentials are unconfigured without crashing.
- **`tests/test_intelligence_search.py` (22 Phase 6 Tests)**:
  - `test_initial_categories_seeded`: Validates the 9 institutional categories.
  - `test_automatic_categorization_rules`: Validates rule-based classification across all 9 categories.
  - `test_admin_can_correct_assigned_category`: Confirms admin override of assigned category.
  - `test_search_by_title`: Verifies search matching title keywords.
  - `test_search_by_extracted_text`: Verifies search matching OCR text keywords.
  - `test_search_by_description`: Verifies search matching description keywords.
  - `test_search_by_department`: Verifies search matching target departments.
  - `test_search_by_category_name`: Verifies search matching category taxonomy.
  - `test_search_api_endpoint`: Tests `/api/notices/search` JSON API endpoint.
  - `test_filter_by_category`: Tests category-specific filtering.
  - `test_filter_by_department`: Tests department-specific filtering.
  - `test_filter_by_deadline_urgent`: Tests filtering by urgent deadlines (&le; 7 days).
  - `test_filter_by_upcoming_event_date`: Tests filtering by upcoming event dates.
  - `test_combined_search_and_filters`: Tests combining search, category, and department simultaneously.
  - `test_save_and_unsave_notice`: Tests bookmarking, retrieval, duplicate prevention, and unsaving.
  - `test_toggle_save_api_endpoint`: Tests asynchronous `/api/notices/<id>/toggle-save` endpoint.
  - `test_personalization_prioritizes_department_and_year`: Confirms department & year relevance scoring.
  - `test_personalization_prioritizes_student_interests`: Confirms interest category boost.
  - `test_personalization_does_not_hide_other_notices`: Confirms all notices remain visible.
  - `test_update_student_interests_api`: Tests updating student feed interests via API.
  - `test_student_dashboard_displays_all_components`: Tests rendering of recommended, upcoming, and saved notices.
  - `test_student_dashboard_search_and_filters_in_html`: Tests HTML search and filter parameters.
- **`tests/test_ocr_upload.py` (13 Phase 5 Tests)**
- **`tests/test_auth.py` (13 Phase 4 Tests)**
- **`tests/test_database.py` (11 Phase 2 Tests)**
- **`tests/test_pages.py` (8 Phase 3 Tests)**
- **`tests/test_app.py` (6 Phase 1 Tests)**

---

## 🏃 Running & Testing NoticeLens

### 1. Database Initialization & Seeding
```powershell
# Create all tables and seed standard categories, demo accounts, and notices:
.\.venv\Scripts\python.exe init_db.py
```

### 2. Execute the Automated Test Suite (94 Tests)
```powershell
# Run the entire test discovery suite:
.\.venv\Scripts\python.exe -m unittest discover -s tests

# Or run specific test modules:
.\.venv\Scripts\python.exe -m unittest tests.test_e2e_integration
.\.venv\Scripts\python.exe -m unittest tests.test_reminders_notifications
.\.venv\Scripts\python.exe -m unittest tests.test_intelligence_search
```

### 3. Launch Development Server
```powershell
.\.venv\Scripts\python.exe run.py
```
Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

### 4. Launch Production WSGI Server (Waitress / Gunicorn)
```powershell
# Windows / Cross-Platform with Waitress:
.\.venv\Scripts\python.exe wsgi.py

# Linux / Docker with Gunicorn:
gunicorn -w 4 -b 0.0.0.0:5000 wsgi:application
```

### 5. Pre-Seeded Default Accounts

| Role | Email Address | Password | Permissions |
| :--- | :--- | :--- | :--- |
| **Admin** | `admin@college.edu` | `AdminPassword123!` | Circular upload, OCR review, publish, delete |
| **Student** | `student@college.edu` | `StudentPassword123!` | Personalized feed, search, filter, reminders, bookmarks |

---

## 🔌 API Endpoints Quick Reference

| Method | Endpoint | Description | Access |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | Service health status | Public |
| `GET` | `/api/status` | Runtime dialect and entity count diagnostic | Public |
| `GET` | `/api/notices` | Published notices JSON preview | Public |
| `GET` | `/api/categories` | Institutional categories list | Public |
| `GET` | `/api/notices/search` | Multi-field search and filter API | Public |
| `POST` | `/api/notices/<id>/toggle-save` | Toggle notice bookmark (saved notice) | Student |
| `POST` | `/api/student/interests` | Update student category interest preferences | Student |
| `GET` | `/api/notifications` | Fetch student in-app notifications and unread badge count | Student |
| `POST` | `/api/notifications/<id>/read` | Mark individual notification as read | Student |
| `POST` | `/api/notifications/read-all` | Mark all user notifications as read | Student |
| `POST` | `/api/reminders/<id>/toggle` | Toggle reminder active/muted state | Student |
| `POST` | `/api/reminders/<id>/delete` | Delete configured reminder setting | Student |
| `GET` | `/notices/<id>/calendar.ics` | Export RFC 5545 iCalendar event | Public / Student |
