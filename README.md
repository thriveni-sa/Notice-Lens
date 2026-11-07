# NoticeLens – College Notice Intelligence Platform

NoticeLens is a web-based intelligence platform designed to ingest, digitize, and intelligently categorize college campus notices and circulars. Built on a modular Python Flask architecture, it features a robust relational database layer targeting MySQL, Optical Character Recognition (OCR) readiness, and role-based access control.

---

## 📌 Status & Milestones

- ✅ **Phase 1: Project Initialization** (Modular Flask factory, Vanilla JS frontend, decoupled OCR service, logging).
- ✅ **Phase 2: Database & Backend Architecture** (MySQL relational schema, SQLAlchemy models, secure hashing, duplicate prevention, student/admin access controls, test suite).

---

## 📂 Project Architecture & Directory Layout

```text
Notice/
├── .env                      # Local environment configuration (git-ignored)
├── .env.example              # Environment variables template for team setup
├── .gitignore                # Production-grade git-ignore specifications
├── config.py                 # Multi-environment configuration classes (Dev, Test, Prod)
├── requirements.txt          # Python dependencies (Flask, SQLAlchemy, PyMySQL, Cryptography)
├── run.py                    # Application launch entry point
├── init_db.py                # Database initialization, table creation & baseline seeding script
├── schema.sql                # Pure SQL DDL schema for MySQL 8.0+ / MariaDB
├── README.md                 # Complete documentation and setup guide
├── uploads/                  # Notice document and image upload staging folder
│   └── .gitkeep
├── tests/                    # Automated unit and integration test suite
│   ├── __init__.py
│   ├── test_app.py           # Web routes, API endpoints, and static assets test cases
│   └── test_database.py      # Database models, CRUD, duplicate prevention & role permissions
└── app/                      # Application core package (Application Factory Pattern)
    ├── __init__.py           # Flask app factory (create_app), extensions, and centralized error handlers
    ├── models/               # SQLAlchemy ORM relational models
    │   ├── __init__.py       # Exports: User, Category, Notice, SavedNotice, ReminderSetting
    │   ├── user.py           # User model with role checks & PBKDF2:SHA256 password hashing
    │   ├── category.py       # Notice categorization taxonomy
    │   ├── notice.py         # Notice metadata, OCR extracted text, event dates, deadlines
    │   ├── saved_notice.py   # Bookmarks with UniqueConstraint(user_id, notice_id)
    │   └── reminder.py       # Deadline & event reminder alert configurations
    ├── routes/               # Modular Blueprint routing layer
    │   ├── __init__.py
    │   └── main_routes.py    # Route handlers: '/', '/api/health', '/api/status', '/api/categories', '/api/notices'
    ├── services/             # Decoupled business and processing services
    │   ├── __init__.py
    │   ├── ocr_service.py    # Isolated OCR extraction and validation service
    │   └── data_access.py    # Reusable data access layer (DAL) with transaction safety
    ├── static/               # Client-side static assets
    │   ├── css/
    │   │   └── style.css     # Modern responsive design system
    │   ├── js/
    │   │   └── main.js       # Asynchronous Vanilla JS API verification client
    │   └── images/
    │       ├── .gitkeep
    │       └── logo.svg      # NoticeLens vector logo and favicon
    ├── templates/            # Jinja2 layout and views
    │   ├── base.html         # Master layout template
    │   └── index.html        # Landing page with interactive API verification console
    └── utils/                # Helper utilities
        ├── __init__.py       # Filename sanitization & extension checking
        └── security.py       # Password hashing and role-based authorization guards
```

---

## 🗄️ Relational Database Schema (`noticelens_db`)

The database architecture is designed with strict relational integrity, indexed query performance, and cascading constraints.

### 1. `users`
| Column | Type | Constraints / Attributes |
|---|---|---|
| `id` | `INT` | Primary Key, Auto Increment |
| `full_name` | `VARCHAR(120)` | `NOT NULL` |
| `email` | `VARCHAR(150)` | `NOT NULL`, `UNIQUE`, Indexed |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` (PBKDF2:SHA256 hashed, never plaintext) |
| `role` | `ENUM('admin', 'student')` | `NOT NULL`, Default `'student'`, Indexed |
| `department` | `VARCHAR(100)` | Nullable, Indexed |
| `academic_year` | `VARCHAR(50)` | Nullable |
| `created_at` | `DATETIME` | `NOT NULL`, Default `CURRENT_TIMESTAMP` |

### 2. `categories`
| Column | Type | Constraints / Attributes |
|---|---|---|
| `id` | `INT` | Primary Key, Auto Increment |
| `category_name` | `VARCHAR(100)` | `NOT NULL`, `UNIQUE`, Indexed |
| `description` | `TEXT` | Nullable |

### 3. `notices`
| Column | Type | Constraints / Attributes |
|---|---|---|
| `id` | `INT` | Primary Key, Auto Increment |
| `title` | `VARCHAR(255)` | `NOT NULL`, Indexed |
| `description` | `TEXT` | Nullable |
| `original_filename`| `VARCHAR(255)` | Nullable |
| `stored_filename`  | `VARCHAR(255)` | Nullable |
| `file_type`        | `VARCHAR(50)`  | Nullable |
| `extracted_text`   | `LONGTEXT`     | Nullable (OCR extracted full-text content) |
| `event_date`       | `DATETIME`     | Nullable, Indexed |
| `deadline`         | `DATETIME`     | Nullable, Indexed |
| `venue`            | `VARCHAR(255)` | Nullable |
| `department`       | `VARCHAR(100)` | Nullable, Indexed |
| `eligibility`      | `VARCHAR(255)` | Nullable |
| `category_id`      | `INT`          | `FOREIGN KEY -> categories.id` (`ON DELETE SET NULL`) |
| `status`           | `ENUM('draft', 'published', 'archived')` | `NOT NULL`, Default `'published'`, Indexed |
| `uploaded_by`      | `INT`          | `FOREIGN KEY -> users.id` (`ON DELETE SET NULL`) |
| `created_at`       | `DATETIME`     | `NOT NULL`, Default `CURRENT_TIMESTAMP`, Indexed |
| `updated_at`       | `DATETIME`     | `NOT NULL`, Default `CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP` |

### 4. `saved_notices` (Student Bookmarks)
| Column | Type | Constraints / Attributes |
|---|---|---|
| `id` | `INT` | Primary Key, Auto Increment |
| `user_id` | `INT` | `FOREIGN KEY -> users.id` (`ON DELETE CASCADE`) |
| `notice_id` | `INT` | `FOREIGN KEY -> notices.id` (`ON DELETE CASCADE`) |
| `saved_at` | `DATETIME` | `NOT NULL`, Default `CURRENT_TIMESTAMP` |
| **Constraint** | `UNIQUE(user_id, notice_id)` | **Guarantees no duplicate bookmarks per user** |

### 5. `reminder_settings`
| Column | Type | Constraints / Attributes |
|---|---|---|
| `id` | `INT` | Primary Key, Auto Increment |
| `user_id` | `INT` | `FOREIGN KEY -> users.id` (`ON DELETE CASCADE`) |
| `notice_id` | `INT` | `FOREIGN KEY -> notices.id` (`ON DELETE CASCADE`) |
| `reminder_date` | `DATETIME` | `NOT NULL`, Indexed with `user_id` |
| `reminder_type` | `VARCHAR(50)` | Default `'email'` |
| `is_enabled` | `BOOLEAN` | `NOT NULL`, Default `TRUE` |

---

## 🔒 Security & Role Enforcement

1. **Password Protection**: Passwords are never stored in plaintext. They are salted and hashed using PBKDF2 with SHA-256 (`generate_password_hash` / `check_password_hash`).
2. **Access Control**:
   - `User.is_admin` vs `User.is_student`.
   - `assert_can_modify_notice(user, notice)` ensures students cannot edit, publish, or archive notices.
   - `@admin_required` decorator guards sensitive routes.
3. **Duplicate Prevention**: `uq_user_notice_save` unique constraint prevents duplicate notice bookmarks at both database and service layers.
4. **Resilient Error Handling**: Centralized Flask error handlers handle `IntegrityError` (409 Conflict), `OperationalError` (503 Service Unavailable), and `SQLAlchemyError` (500 Internal Error) with automatic session rollbacks.

---

## 🚀 Setup & Database Initialization

### 1. Configure Environment Variables (`.env`)
```ini
FLASK_APP=run.py
FLASK_ENV=development
FLASK_DEBUG=1
SECRET_KEY=dev-secret-key-noticelens-change-in-production

# Server Configuration
PORT=5000
HOST=127.0.0.1

# MySQL Configuration
DB_HOST=localhost
DB_PORT=3306
DB_NAME=noticelens_db
DB_USER=root
DB_PASSWORD=your_mysql_password_here

# Dev Fallback (enables local testing if MySQL service is not currently running)
USE_SQLITE_DEV_FALLBACK=True
```

### 2. Initialize Database and Seed Baseline Data
Run the automated initialization script:
```powershell
python init_db.py
```
Or via the Flask CLI:
```powershell
flask --app run.py init-db
```

This will:
- Verify or create the database `noticelens_db` (using `utf8mb4_unicode_ci`).
- Create all 5 tables, primary keys, foreign keys, cascade rules, and indexes.
- Seed default academic categories (`Examinations`, `Placements & Internships`, `Admissions`, `Events & Workshops`, `Scholarships`, `General Notices`).
- Seed baseline administrator (`admin@college.edu`) and student (`student@college.edu`) accounts with secure password hashes.
- Seed a welcome notice for instant verification.

### 3. Direct MySQL DDL Script
You can also import `schema.sql` directly into MySQL / phpMyAdmin / MySQL Workbench:
```bash
mysql -u root -p < schema.sql
```

---

## 🧪 Automated Testing

NoticeLens contains 17 automated tests verifying routing, static assets, database models, CRUD operations, duplicate prevention, and authorization rules:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

**Results:**
```text
----------------------------------------------------------------------
Ran 17 tests in 12.882s

OK
```
- `test_homepage_loads` — Verifies landing page rendering.
- `test_health_api` — Verifies `/api/health`.
- `test_system_status_api` — Verifies `/api/status` with table counts.
- `test_categories_and_notices_api` — Verifies `/api/categories` and `/api/notices`.
- `test_ocr_service_isolation` — Verifies decoupled OCR interface.
- `test_static_assets` — Verifies CSS, JS, and SVG assets.
- `test_password_hashing_security` — Confirms no plaintext passwords and valid hashes.
- `test_user_unique_email_constraint` — Confirms duplicate emails are rejected.
- `test_role_attributes` — Confirms admin and student roles.
- `test_students_cannot_modify_admin_records` — Confirms students cannot edit notices.
- `test_category_creation_and_uniqueness` — Confirms category constraints.
- `test_notice_crud_operations` — Confirms notice creation, updates, and relations.
- `test_saved_notices_duplicate_prevention` — Confirms duplicate bookmarks are blocked.
- `test_data_access_save_notice_handles_duplicate` — Confirms DAL duplicate handling.
- `test_reminder_settings_configuration` — Confirms reminder creation.
- `test_cascade_delete_notice` — Confirms cascading deletions on bookmarks and reminders.
- `test_data_access_create_notice_authorization` — Confirms DAL role enforcement.

---

## 🏃 Starting the Application

```powershell
python run.py
```
Open your browser and navigate to:
```
http://127.0.0.1:5000/
```
