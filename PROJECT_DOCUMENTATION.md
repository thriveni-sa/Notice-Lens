# NoticeLens – College Notice Intelligence Platform
## Academic Project Documentation & Technical Specification

---

## 1. Project Overview

**NoticeLens** is an intelligent web-based campus circular and notice management platform designed for higher education institutions. The system transforms unstructured college notices (distributed as PDFs and images) into structured, categorized, searchable, and personalized intelligence. 

By integrating **Optical Character Recognition (OCR)**, **rule-based information extraction**, **multi-field search**, **personalized student feeds**, **deadline alerts**, and **RFC 5545 calendar synchronization**, NoticeLens bridges the communication gap between college administration and students.

```
       ┌────────────────┐      ┌─────────────────────────┐      ┌─────────────────────────┐
       │ Physical / PDF │ ---> │ NoticeLens OCR & NLP   │ ---> │ Structured Intelligence │
       │ Campus Notices │      │ Ingestion Pipeline      │      │ • Deadlines & Countdowns│
       └────────────────┘      └─────────────────────────┘      │ • Personalized Feeds    │
                                                                │ • Calendar Sync (.ics)  │
                                                                └─────────────────────────┘
```

---

## 2. Problem Statement

In contemporary college environments, campus communications—ranging from semester examination timetables, fee submission deadlines, hackathon invites, to campus placement drives—are predominantly published as physical paper circulars on notice boards or circulated as raw image/PDF attachments in messaging groups.

This legacy approach presents significant challenges:
1. **Information Fragmentation**: Students miss crucial academic and placement deadlines due to notice clutter.
2. **Lack of Searchability**: Text within scanned circulars and posters cannot be queried by standard search tools.
3. **Absence of Personalization**: A 1st-year Mechanical Engineering student receives the same undifferentiated flood of notices as a final-year Computer Science student.
4. **Manual Reminder Overhead**: Students must manually transfer cutoff dates and exam schedules into their personal calendars.
5. **Administrative Overhead**: College departments lack an integrated system to track, verify, and broadcast notices with categorized metadata.

---

## 3. Project Objectives

1. **Automated Document Digitization**: Ingest PDF and image circulars (PNG, JPG) and automatically extract text using optical character recognition and digital PDF parsing.
2. **Non-Fabricating Information Extraction**: Automatically detect candidate event dates, submission deadlines, venues, target departments, and eligibility criteria without generative hallucinations.
3. **Strict Verification Workflow**: Enforce an administrative review gate where extracted metadata is verified and corrected before live publication.
4. **Intelligent Categorization**: Automatically classify circulars into standardized institutional categories (Examinations, Workshops, Internships, Hackathons, Placements, etc.).
5. **Personalized Student Delivery**: Prioritize circulars in student streams based on their department, academic year, and registered topic interests.
6. **Proactive Deadline Tracking**: Provide live deadline countdowns, in-app notification alerts, and one-click calendar exports (.ics).
7. **Secure Multi-Tenant Access**: Implement role-based access control (RBAC), password hashing, CSRF synchronizer tokens, and parameterized relational database queries.

---

## 4. Technology Stack

| Layer | Component / Technology | Specification & Role |
| :--- | :--- | :--- |
| **Backend Framework** | Python 3.11+ / Flask 3.1.3 | Modular Application Factory, Blueprints, Jinja2 templating |
| **Relational Database** | MySQL 8.0+ / MariaDB / SQLite Fallback | Relational schema, InnoDB engine, foreign keys, multi-column indexes |
| **ORM Layer** | Flask-SQLAlchemy 3.1.1 / SQLAlchemy 2.0 | Declarative relational models, parameterized queries, connection pooling |
| **OCR & Image Processing** | Pillow 10.x & Tesseract OCR (pytesseract) | Grayscale conversion, contrast adjustment, noise reduction, thresholding |
| **PDF Extraction** | pypdf 4.x | Direct digital text and metadata extraction from vector PDF streams |
| **Security & Cryptography**| Werkzeug Security / CSRF Tokens | PBKDF2 SHA-256 password hashing with salt, cryptographically secure tokens |
| **Frontend UI** | HTML5, CSS3, Vanilla JavaScript (ES6+) | Modern responsive SaaS dashboard, custom components, zero bloated JS frameworks |
| **Calendar Standard** | RFC 5545 iCalendar | Standardized `.ics` generation for Apple, Google, and Outlook calendars |
| **Production WSGI** | Waitress 3.0+ / Gunicorn 21.x | Multi-threaded WSGI deployment servers (Waitress on Windows, Gunicorn on Linux) |

---

## 5. System Architecture

The platform follows a decoupled, layered architectural pattern:

```mermaid
flowchart TD
    subgraph ClientLayer["Presentation Layer (Client Browser)"]
        UI_Admin["Admin Command Center\n(Upload, OCR Review, Management)"]
        UI_Student["Student Intelligence Portal\n(Personalized Feed, Search, Reminders)"]
    end

    subgraph SecurityLayer["Security & Gateway Layer"]
        CSRF["CSRF Synchronizer Validation"]
        AuthGuards["Auth Guards (@login_required, @admin_required)"]
        SessionStore["HTTP-Only Session Management"]
    end

    subgraph AppLayer["Application Core (Flask Blueprints)"]
        MainBP["Main Application Controller"]
        
        subgraph Services["Decoupled Domain Services"]
            OCR["OCR & Document Pipeline (Pillow + Tesseract + pypdf)"]
            NLP["Rule-based Extractor (Dates, Deadlines, Venues)"]
            CAT["Categorizer Engine (9 Taxonomy Classes)"]
            PERS["Personalization Scorer (Dept, Year, Interests)"]
            NOTIF["Notification & Alert Scanner"]
            CAL["RFC 5545 Calendar Service (.ics)"]
        end
    end

    subgraph StorageLayer["Data & Persistence Layer"]
        MySQL[("MySQL Relational Database\n(6 Tables with Foreign Keys & Indexes)")]
        FS["Secure File Storage (/uploads)"]
    end

    UI_Admin --> SecurityLayer
    UI_Student --> SecurityLayer
    SecurityLayer --> MainBP
    MainBP --> Services
    Services --> StorageLayer
```

---

## 6. Database Design & Entity Relationships

The relational database architecture consists of **6 normalized tables** enforcing referential integrity:

```mermaid
erDiagram
    USERS ||--o{ NOTICES : "uploads"
    USERS ||--o{ SAVED_NOTICES : "bookmarks"
    USERS ||--o{ REMINDER_SETTINGS : "configures"
    USERS ||--o{ NOTIFICATIONS : "receives"
    CATEGORIES ||--o{ NOTICES : "classifies"
    NOTICES ||--o{ SAVED_NOTICES : "saved_in"
    NOTICES ||--o{ REMINDER_SETTINGS : "triggers"
    NOTICES ||--o{ NOTIFICATIONS : "generates"

    USERS {
        int id PK
        string full_name
        string email UK
        string password_hash
        string role "admin | student"
        string department
        string academic_year
        string interests
        datetime created_at
    }

    CATEGORIES {
        int id PK
        string category_name UK
        string description
    }

    NOTICES {
        int id PK
        string title
        text description
        string original_filename
        string stored_filename
        string file_type
        text extracted_text
        datetime event_date
        datetime deadline
        string venue
        string department
        string eligibility
        int category_id FK
        string status "draft | published | archived"
        int uploaded_by FK
        datetime created_at
        datetime updated_at
    }

    SAVED_NOTICES {
        int id PK
        int user_id FK
        int notice_id FK
        datetime saved_at
    }

    REMINDER_SETTINGS {
        int id PK
        int user_id FK
        int notice_id FK
        datetime reminder_date
        string reminder_type "in_app | email"
        boolean is_enabled
    }

    NOTIFICATIONS {
        int id PK
        int user_id FK
        int notice_id FK
        string title
        text message
        string notification_type
        boolean is_read
        datetime created_at
    }
```

---

## 7. Module Descriptions

### 1. Document Ingestion & OCR Pipeline (`app/services/ocr_service.py`)
- **PDF Processing**: Direct digital text stream extraction using `pypdf` without requiring external binaries for native documents.
- **Image Preprocessing**: Pillow-powered pipeline executing grayscale conversion, contrast auto-enhancement, noise filtering, and binarization before passing to Tesseract OCR.
- **Scanned PDF Handling**: Fallback rasterization of scanned PDF pages into images for OCR parsing.

### 2. Information Extractor Engine (`app/services/extractor.py`)
- Employs deterministic regex patterns and contextual keyword heuristics to extract:
  - Event and submission cutoff dates (`YYYY-MM-DD`, `DD-MM-YYYY`, Month Name formats).
  - Physical or virtual venues (Auditorium, Seminar Hall, Lab, Zoom, etc.).
  - Target departments and eligibility constraints (CGPA, semester attendance).
- **Non-Fabrication Guarantee**: Strictly returns `None` when fields cannot be detected with certainty.

### 3. Verification & Publishing Workflow (`app/routes/main_routes.py`)
- Notice documents are uploaded strictly into a **`draft`** state.
- Administrators review candidate metadata in a dual-column split interface displaying the raw document viewer alongside the editable metadata fields.
- Admin verifies and commits changes, transitioning status to **`published`** or saving as **`draft`** or **`archived`**.

### 4. Categorization & Search Service (`app/services/categorizer.py` & `data_access.py`)
- Maps notices across 9 categories using weighted keyword matching:
  - *Examinations*, *Workshops*, *Internships*, *Hackathons*, *College Events*, *Placements*, *Scholarships*, *Academic Announcements*, *Other*.
- Multi-field keyword query matching across title, extracted OCR text, description, department, and category.

### 5. Personalization Engine (`app/services/personalization.py`)
- Computes relevance scoring for each published circular based on:
  - Exact or interdisciplinary department match (+40 points).
  - Target academic year match (+25 points).
  - Student category interests (+25 points).
  - Publication recency (+10 points).
- Surfaces priority matches in "Recommended for You" while keeping all general notices accessible.

### 6. Reminders, Notifications & Calendar Engine (`app/services/`)
- **Upcoming Deadlines**: Tracks circulars with deadlines within 14 days, grouping into urgency levels (critical, urgent, approaching).
- **Student Reminder Presets**: Schedules alerts with 1-day, 3-day, 1-hour, or custom date/time preferences.
- **In-App Deduplication**: Suppresses redundant alert triggers within a 24-hour sliding window.
- **RFC 5545 iCalendar Export**: Exports validated `.ics` calendar events formatted with UTC timestamps, locations, and summaries.

---

## 8. Comprehensive Testing Results

NoticeLens has undergone exhaustive automated unit, functional, security, and end-to-end integration testing.

```
Total Test Cases: 95
Passed: 95 (100%)
Failed: 0
Execution Time: ~90s
```

### Test Suite Breakdown:
1. **`tests/test_app.py` (6 Tests)**: Factory pattern, route responses, static assets, health probes.
2. **`tests/test_database.py` (11 Tests)**: Schema integrity, foreign keys, duplicate bookmark prevention, cascade deletes.
3. **`tests/test_pages.py` (8 Tests)**: SaaS UI views, navbar authentication states, modal structures.
4. **`tests/test_auth.py` (13 Tests)**: Registration validation, login/logout, session fixation protection, CSRF validation, RBAC decorators.
5. **`tests/test_ocr_upload.py` (13 Tests)**: MIME validation, UUID file scrambling, OCR preprocessing, rule extractor accuracy, draft enforcement.
6. **`tests/test_intelligence_search.py` (22 Tests)**: 9-category classifier, multi-field search, multi-criteria filters, bookmark toggling, personalization scoring.
7. **`tests/test_reminders_notifications.py` (11 Tests)**: Countdown timers, reminder scheduling presets, notification deduplication, RFC 5545 `.ics` syntax.
8. **`tests/test_e2e_integration.py` (11 Tests)**: End-to-end student and administrator lifecycles, image and PDF uploads, review, publish, edit, archive, and delete flows.

---

## 9. Evaluation & Demonstration Screenshots Checklist

For project submission, presentation slides, or viva voce demonstration, capture screenshots of the following views:

| View | Route / Trigger | Highlight Elements to Capture |
| :--- | :--- | :--- |
| **1. Landing Page** | `GET /` | NoticeLens brand logo, Hero callout, feature cards, login/register buttons |
| **2. Student Registration** | `GET /register` | Input fields, Department dropdown, Academic Year select, validation alerts |
| **3. Student Sign In** | `GET /login` | Clean authentication form, one-click demo role credentials autofill |
| **4. Student Dashboard** | `GET /student/dashboard` | Metric statistics cards, Upcoming Deadlines banner, urgency badges (`⏰ Critical`) |
| **5. Recommendation Feed** | `GET /student/dashboard` | "Recommended for You" cards with personalized match tags (`✓ Your Department`) |
| **6. Search & Filters** | `GET /student/dashboard?q=...` | Instant keyword search, department selector, deadline filter pills |
| **7. Reminder Modal** | Click "🔔 Remind Me" | Timing presets (1d, 3d, 1h, custom), channel selector (in-app vs email) |
| **8. Calendar Sync** | Click "📅" on notice | Downloaded `.ics` file opened in Google Calendar / Apple Calendar |
| **9. Admin Command Center**| `GET /admin/dashboard` | Notice table, Status badges (Published, Draft, Archived), Upload button |
| **10. Notice Upload Modal** | Click "Upload Notice" | Drag-and-drop dropzone, file input, department selector |
| **11. OCR Review Portal** | `GET /admin/notices/<id>/review` | Split layout: Document viewer on left, candidate metadata form on right |
| **12. Notice Details View** | `GET /notices/<id>` | Full circular display, verified deadline countdown, bookmark button |

---

## 10. Future Enhancements

1. **Multi-Language OCR & Translation**: Support regional language circulars (e.g. Hindi, Kannada, Tamil) with automated English translation.
2. **Push Notifications & Webhooks**: Integrate Progressive Web App (PWA) push notifications and Telegram / WhatsApp bot integrations for instant broadcasts.
3. **Automated Signature & Stamp Verification**: Computer vision module to detect and verify college principal and dean signatures/seals for authenticity.
4. **Natural Language Question Answering**: RAG (Retrieval-Augmented Generation) pipeline allowing students to converse with circulars ("What is the eligibility for the TCS drive?").
5. **Mobile Application**: Native Flutter or React Native mobile client interfacing with NoticeLens REST APIs.

