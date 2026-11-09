# NoticeLens – College Notice Intelligence Platform

NoticeLens is a web-based intelligence platform designed to ingest, digitize, and intelligently categorize college campus notices and circulars. Built on a modular Python Flask architecture, it features a robust relational database layer targeting MySQL, Optical Character Recognition (OCR) readiness, and role-based access control.

---

## 📌 Status & Milestones

- ✅ **Phase 1: Project Initialization** (Modular Flask factory, Vanilla JS frontend, decoupled OCR service, logging).
- ✅ **Phase 2: Database & Backend Architecture** (MySQL relational schema, SQLAlchemy models, secure hashing, duplicate prevention, student/admin access controls, test suite).
- ✅ **Phase 3: Modern SaaS Frontend Development** (6 responsive pages: Landing, Login, Register, Student Dashboard, Admin Command Center, Notice Details).
- ✅ **Phase 4: Authentication & Role-Based Access Control** (Student registration, Admin/Student login, PBKDF2 password hashing, session management, logout, `@login_required` & `@admin_required` route guards, CSRF synchronizer tokens, input validation, flash alerts, 403 Forbidden pages).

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
├── tests/                    # Automated unit and integration test suite (38 Tests)
│   ├── __init__.py
│   ├── test_app.py           # Web routes, API endpoints, and static assets test cases
│   ├── test_database.py      # Database models, CRUD, duplicate prevention & role permissions
│   ├── test_pages.py         # SaaS frontend pages and component test cases
│   └── test_auth.py          # Complete authentication, CSRF, session & access control test cases
└── app/                      # Application core package (Application Factory Pattern)
    ├── __init__.py           # Flask app factory, session loading, CSRF hook, error handlers
    ├── models/               # SQLAlchemy ORM relational models
    │   ├── __init__.py       # Exports: User, Category, Notice, SavedNotice, ReminderSetting
    │   ├── user.py           # User model with role checks & PBKDF2:SHA256 password hashing
    │   ├── category.py       # Notice categorization taxonomy
    │   ├── notice.py         # Notice metadata, OCR extracted text, event dates, deadlines
    │   ├── saved_notice.py   # Bookmarks with UniqueConstraint(user_id, notice_id)
    │   └── reminder.py       # Deadline & event reminder alert configurations
    ├── routes/               # Modular Blueprint routing layer
    │   ├── __init__.py
    │   └── main_routes.py    # Route handlers with authentication and authorization guards
    ├── services/             # Decoupled business and processing services
    │   ├── __init__.py
    │   ├── ocr_service.py    # Isolated OCR extraction and validation service
    │   └── data_access.py    # Reusable data access layer (DAL) with transaction safety
    ├── static/               # Client-side static assets
    │   ├── css/
    │   │   └── style.css     # Unified CSS3 design system (with alerts, cards, forms)
    │   ├── js/
    │   │   └── main.js       # Asynchronous Vanilla JS: live search, bookmarking, modals, CSRF
    │   └── images/
    │       ├── .gitkeep
    │       └── logo.svg      # NoticeLens vector logo and favicon
    ├── templates/            # Jinja2 layout and views
    │   ├── base.html         # Master layout (Navbar with auth states, flash alerts, CSRF meta)
    │   ├── index.html        # Page 1: SaaS Landing Page
    │   ├── login.html        # Page 2: Login Page with demo credentials autofill & CSRF
    │   ├── register.html     # Page 3: Student Registration with backend validation
    │   ├── student_dashboard.html # Page 4: Student Intelligence Portal (Protected)
    │   ├── admin_dashboard.html   # Page 5: Admin Command Center (Admin Only)
    │   ├── notice_details.html    # Page 6: Circular Details & Document Canvas
    │   └── errors/           # Custom error pages
    │       ├── 403.html      # 403 Forbidden - Access Denied page
    │       └── 404.html      # 404 Not Found page
    └── utils/                # Helper utilities
        ├── __init__.py       # Filename sanitization & extension checking
        ├── security.py       # Hashing, CSRF tokens, @login_required & @admin_required guards
        └── validators.py     # Backend email, password, and form data validators
```

---

## 🔒 Security & Role-Based Access Control (Phase 4)

### 1. Password Security
- Passwords are **never stored in plaintext**.
- Salted and hashed using `werkzeug.security.generate_password_hash` with `pbkdf2:sha256` (minimum 6 characters enforced).
- Verified via `werkzeug.security.check_password_hash`.

### 2. Session Management & User Context
- Flask secure signed cookie sessions with `HttpOnly=True`, `SameSite=Lax`.
- Active user loaded into `flask.g.current_user` before each request.
- Injected globally into all Jinja templates via `@app.context_processor`.

### 3. Role-Based Route Guards
- **`@login_required`**:
  - Restricts routes like `/student/dashboard`, `/notices/<id>/reminder`, and `/api/notices/<id>/toggle-save`.
  - Unauthenticated requests are redirected to `/login` with an informational flash notice (preserving the `next` redirect target).
- **`@admin_required`**:
  - Restricts administrative routes like `/admin/dashboard` and `/admin/notices/create`.
  - Unauthenticated users are redirected to `/login`.
  - Authenticated students attempting to access administrative URLs directly are blocked with **HTTP 403 Forbidden** and a custom branded access-denied page.

### 4. CSRF Protection
- Implemented using OWASP-compliant cryptographically strong synchronizer tokens (`secrets.token_hex(32)`).
- Automatically generated and stored in session (`_csrf_token`).
- Injected into all HTML forms (`<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">`) and header `X-CSRFToken` for AJAX requests.
- Validated on all state-changing requests (`POST`, `PUT`, `DELETE`, `PATCH`).

### 5. Backend Input Validation
- Dedicated validator module (`app/utils/validators.py`) sanitizes and validates all incoming data:
  - RFC 5322 email syntax validation.
  - Password length constraints (6–128 characters).
  - Name, department, and academic year length and presence validation.
  - Safe error messages avoiding sensitive account enumeration.

### 6. Notifications & Feedback
- Responsive, dismissible flash notifications (`success`, `danger`, `warning`, `info`) styled in `style.css` and displayed seamlessly on all pages.

---

## 🧪 Automated Testing Suite (38 Tests)

The test suite now encompasses 38 automated test cases covering routing, database models, CRUD operations, frontend rendering, and security:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

**Results:**
```text
----------------------------------------------------------------------
Ran 38 tests in 26.546s

OK
```

#### Test Suite Breakdown:
- **`tests/test_auth.py` (13 Security & Auth Tests)**:
  - `test_valid_student_registration`: Validates student creation, PBKDF2 hashing, and redirect.
  - `test_duplicate_email_registration_rejected`: Rejects duplicate email with 409/400 and error flash.
  - `test_invalid_registration_data_validation`: Validates short passwords and bad email syntax rejection.
  - `test_valid_student_login_and_session`: Confirms student session establishment and redirection.
  - `test_valid_admin_login_and_session`: Confirms admin session establishment and redirection.
  - `test_invalid_login_wrong_password`: Confirms 401 rejection on bad password.
  - `test_invalid_login_nonexistent_email`: Confirms 401 rejection without credential leakage.
  - `test_logout_functionality`: Confirms session invalidation and redirect.
  - `test_unauthenticated_user_access_blocked`: Confirms unauthenticated access is redirected to login.
  - `test_student_cannot_access_admin_dashboard`: Enforces 403 Forbidden when student enters admin URL.
  - `test_student_cannot_execute_admin_create_notice`: Enforces 403 Forbidden on unauthorized admin POST actions.
  - `test_admin_can_access_admin_dashboard`: Confirms admin access to command center.
  - `test_csrf_token_validation_when_enabled`: Validates CSRF token rejection and acceptance.
- **`tests/test_database.py` (11 Relational & Security Tests)**
- **`tests/test_pages.py` (8 Frontend Pages Tests)**
- **`tests/test_app.py` (6 API & Static Asset Tests)**

---

## 🏃 Running & Testing Authentication in the Browser

1. Start the Flask server:
   ```powershell
   python run.py
   ```
2. Navigate to `http://127.0.0.1:5000/login`:
   - Click **"Student Account"** (`student@college.edu` / `StudentPassword123!`) to sign in and view the Student Portal.
   - Or click **"Admin Account"** (`admin@college.edu` / `AdminPassword123!`) to sign in and view the Admin Command Center.
3. Test URL Security:
   - While signed in as a student, type `http://127.0.0.1:5000/admin/dashboard` in the address bar.
   - Observe the **403 Forbidden Access Denied** screen preventing unauthorized access.
4. Test Registration:
   - Go to `http://127.0.0.1:5000/register` and register a new student account.
   - Observe automatic validation, duplicate check, and instant login into the student stream.
