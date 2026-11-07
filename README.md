# NoticeLens – College Notice Intelligence Platform

NoticeLens is a web-based intelligence platform designed to ingest, digitize, and intelligently categorize college campus notices and circulars. Built on a modular Python Flask architecture, it prepares the ground for Optical Character Recognition (OCR), metadata extraction, and MySQL relational persistence.

---

## 📌 Phase 1 Status: Project Initialization Complete

This release completes **Phase 1 – Project Initialization**, providing:
- ✅ Modular application factory pattern (`app/`)
- ✅ Isolated blueprints for clean routing (`app/routes/`)
- ✅ Decoupled OCR service interface (`app/services/ocr_service.py`)
- ✅ Database configuration prepared for **MySQL via PyMySQL**
- ✅ Responsive modern frontend built with **Vanilla HTML5, CSS3, and JavaScript**
- ✅ Live frontend-backend communication verification console
- ✅ Production-ready environment variable management (`.env` & `.env.example`)
- ✅ Standard `.gitignore` and version control readiness

---

## 📂 Project Structure

```text
Notice/
├── app/
│   ├── __init__.py           # Application Factory & extension initialization
│   ├── models/               # SQLAlchemy ORM models (prepared for MySQL)
│   │   └── __init__.py
│   ├── routes/               # Blueprint routing layer
│   │   ├── __init__.py
│   │   └── main_routes.py    # Home, /api/health, and /api/status routes
│   ├── services/             # Decoupled business and processing services
│   │   ├── __init__.py
│   │   └── ocr_service.py    # Dedicated OCR processing module (isolated from routes)
│   ├── static/               # Client-side static assets
│   │   ├── css/
│   │   │   └── style.css     # Responsive design system
│   │   ├── js/
│   │   │   └── main.js       # Asynchronous Vanilla JS API probes
│   │   └── images/           # Static graphics & icons
│   ├── templates/            # Jinja2 HTML templates
│   │   ├── base.html         # Base HTML layout
│   │   └── index.html        # Landing page with interactive API verification
│   └── utils/                # Helper utilities (filename sanitization, validation)
│       └── __init__.py
├── uploads/                  # Secure notice document and image upload staging
│   └── .gitkeep
├── .env                      # Local environment configuration (git-ignored)
├── .env.example              # Environment variables template
├── .gitignore                # Git ignore specifications
├── config.py                 # Multi-environment configuration classes
├── requirements.txt          # Python dependencies
├── run.py                    # Application launch entry point
└── README.md                 # Project documentation
```

---

## ⚙️ Prerequisites

- **Python**: Version 3.10 or higher (Tested with Python 3.13)
- **Git**: Version 2.20+
- **MySQL Server**: (Optional for Phase 1 verification; required for Phase 2 database migrations)

---

## 🚀 Setup & Installation Instructions

### 1. Clone or Open the Repository
```bash
cd "c:\Users\SHARANYA R GOWDA\Desktop\Notice"
```

### 2. Set Up Python Virtual Environment
```powershell
# Create the virtual environment
python -m venv .venv

# Activate the virtual environment (Windows PowerShell)
.\.venv\Scripts\Activate.ps1

# Or in Windows Command Prompt (cmd.exe):
# .\.venv\Scripts\activate.bat
```

### 3. Install Required Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Copy `.env.example` to `.env` if not already created:
```powershell
Copy-Item .env.example .env
```

Review and adjust variables in `.env`:
```ini
FLASK_APP=run.py
FLASK_ENV=development
FLASK_DEBUG=1
SECRET_KEY=dev-secret-key-noticelens-change-in-production

# Server Configuration
HOST=127.0.0.1
PORT=5000

# MySQL Configuration (Phase 2 readiness)
DB_HOST=localhost
DB_PORT=3306
DB_NAME=noticelens_db
DB_USER=root
DB_PASSWORD=your_mysql_password_here

# Dev Fallback toggle (allows testing without live MySQL daemon in Phase 1)
USE_SQLITE_DEV_FALLBACK=True
```

---

## 🏃 Running the Application

Ensure the virtual environment is activated, then launch the Flask development server:

```powershell
python run.py
```

Or using the Flask CLI:
```powershell
flask --app run.py run --debug
```

Once started, open your web browser and navigate to:
```
http://127.0.0.1:5000/
```

---

## 🧪 Testing & Verification

1. **Frontend-to-Backend Ping**:
   - On the homepage (`/`), view the **Frontend & Backend Verification** console.
   - Click the **"Ping Flask API (/api/health)"** button.
   - Observe the live roundtrip latency measurement and the JSON response payload.
2. **System Status Probe**:
   - Click **"Query System Status (/api/status)"** to inspect active database dialect, upload directories, and runtime environment.
3. **Automated Endpoint Check**:
   ```powershell
   # In PowerShell:
   Invoke-RestMethod -Uri "http://127.0.0.1:5000/api/health"
   ```

---

## 🔮 Roadmap (Phase 2 Preview)

- Implement SQLAlchemy models (`Notice`, `Department`, `Category`, `NoticeAttachment`)
- Connect and run migrations against a live MySQL instance
- Integrate full OCR pipeline in `app/services/ocr_service.py` (Tesseract / EasyOCR / PyMuPDF)
- Build notice upload and multi-page preview interfaces
