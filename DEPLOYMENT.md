# NoticeLens – Production Deployment Guide

This guide provides step-by-step instructions for deploying NoticeLens to cloud platforms (such as Render, Railway, AWS, DigitalOcean) and on-premises Linux/Windows servers.

---

## 1. Architecture Overview for Production

```text
       [ Internet Traffic / Students / Faculty ]
                         │ (HTTPS)
                         ▼
        [ Reverse Proxy / Cloudflare / Nginx ]
                         │
                         ▼
      [ WSGI Server: Waitress (Win) / Gunicorn (Linux) ]
                         │
                         ▼
              [ NoticeLens Flask App ]
                ├── OCR Pipeline (pypdf + Tesseract)
                ├── Local File Uploads / S3
                └── MySQL Relational Database (Port 3306)
```

---

## 2. Platform Deployment: Render

Render provides managed hosting for web services and background workers. NoticeLens includes a pre-configured [`render.yaml`](render.yaml) specification.

### Step 1: Provision a MySQL Database
Render offers PostgreSQL by default. For MySQL, you can:
1. Use an external managed MySQL service such as:
   - **Aiven for MySQL** (Free tier available)
   - **Clever Cloud MySQL** (Free tier available)
   - **PlanetScale** or **Amazon RDS for MySQL**
2. Or use Render's Docker runtime to deploy MySQL alongside NoticeLens.
3. *Note*: For lightweight evaluation/demo on Render, `USE_SQLITE_DEV_FALLBACK=True` allows NoticeLens to run immediately without configuring an external MySQL instance.

### Step 2: Connect Repository to Render
1. Push your NoticeLens repository to GitHub or GitLab.
2. Sign in to the [Render Dashboard](https://dashboard.render.com).
3. Click **New +** → **Blueprint** and select your repository (Render will automatically detect `render.yaml`).
4. Or create a **New Web Service**:
   - **Environment**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt && python init_db.py`
   - **Start Command**: `gunicorn wsgi:application --bind 0.0.0.0:$PORT --workers 4`

### Step 3: Configure Environment Variables in Render
In the Render Web Service Settings under **Environment**:

| Variable | Value | Description |
| :--- | :--- | :--- |
| `FLASK_ENV` | `production` | Enables production configuration |
| `FLASK_DEBUG` | `0` | Disables debug mode and hot-reloading |
| `SECRET_KEY` | *(Click "Generate")* | Cryptographic session signing key |
| `DB_HOST` | `your-mysql-host.com` | MySQL server host |
| `DB_PORT` | `3306` | MySQL port |
| `DB_NAME` | `noticelens_db` | Relational database name |
| `DB_USER` | `noticelens_user` | MySQL user credentials |
| `DB_PASSWORD` | `your_mysql_password` | MySQL user password |
| `USE_SQLITE_DEV_FALLBACK` | `False` | Enforce MySQL in production |
| `UPLOAD_FOLDER` | `uploads` | Directory for uploaded attachments |
| `MAX_CONTENT_LENGTH` | `16777216` | 16 MB upload limit |
| `ALLOWED_EXTENSIONS` | `pdf,png,jpg,jpeg` | Permitted file extensions |

---

## 3. Database Initialization on MySQL

Before starting traffic, execute the pure SQL schema or run the database initialization utility:

### Option A: Using `init_db.py` (Automated)
```bash
python init_db.py
```
This utility:
1. Connects to MySQL using your `.env` configuration.
2. Creates the database `noticelens_db` if not exists.
3. Executes table definitions for all 6 tables.
4. Seeds the 9 standard categories, demo accounts (`admin@college.edu`, `student@college.edu`), and sample verified notices.

### Option B: Using Pure SQL (`schema.sql`)
```bash
mysql -u root -p < schema.sql
```

---

## 4. Production WSGI Server Options

### Linux / Container (Gunicorn)
```bash
gunicorn wsgi:application \
  --bind 0.0.0.0:5000 \
  --workers 4 \
  --threads 2 \
  --timeout 120 \
  --access-logfile - \
  --error-logfile -
```

### Windows Server (Waitress)
NoticeLens includes [`wsgi.py`](wsgi.py) powered by Waitress:
```powershell
python wsgi.py
```
Waitress binds natively to Windows TCP sockets, multi-threads requests, and eliminates the limitations of Flask's development server.

---

## 5. Security & Production Checklist

- [x] **Secret Keys**: `SECRET_KEY` is randomized and not committed to source control.
- [x] **Debug Disabled**: `FLASK_DEBUG=0` in production to prevent stack trace leaks.
- [x] **File Uploads**:
  - Secure UUID file naming via `uuid.uuid4().hex[:12]`.
  - Stored files kept strictly outside public static directory.
  - MIME and magic byte validation for `pdf`, `png`, `jpg`, `jpeg`.
- [x] **SQL Injection**: All database operations use SQLAlchemy ORM parameterized queries.
- [x] **CSRF Protection**: Synchronizer tokens on every state-changing POST request.
- [x] **Session Hardening**: HTTP-only, SameSite=Lax session cookies.
- [x] **Role Authorization**: Route decorators enforce role checks (`ROLE_ADMIN` vs `ROLE_STUDENT`).

