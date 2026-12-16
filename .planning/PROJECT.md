# NoticeLens – Supabase Cloud Backend Integration

## Overview

NoticeLens is an existing Flask-based College Notice Intelligence Platform (`app/`, `config.py`, `dev.py`, `tests/`) built for SJC Institute of Technology. It currently runs on Flask + SQLAlchemy (MySQL / SQLite dev fallback) with server-rendered Jinja2 templates, vanilla JavaScript (`app/static/js/main.js`), local `uploads/` storage, and an OCR/metadata extraction pipeline (`OCRService`, `categorizer`, `personalization`, `calendar_service`).

This milestone migrates NoticeLens's authentication, relational persistence, and document storage to **Supabase** (Supabase Auth, PostgreSQL with Row Level Security, and private Supabase Storage) while strictly preserving the existing UI, layout, sidebar, navigation, colors, OCR pipeline, and feature set.

## Core Value

Secure, persistent cloud authentication, role-isolated database access (Postgres RLS), and private document storage for NoticeLens without breaking or redesigning the existing student and admin experience.

## Locked Architectural Decisions

| Area | Decision | Rationale |
|---|---|---|
| Database Access | Supabase Python SDK (`supabase-py`) with user JWT on authenticated requests; `service_role` strictly backend-only for privileged operations | Ensures Postgres Row Level Security (`auth.uid()`, `profiles.role`) actually enforces Student vs Admin boundaries at the DB layer |
| Registration & Approval | Preserve `pending` admin approval (`approval_status`, `is_active`) in `profiles` plus optional Supabase email verification | Prevents unauthorized self-registration from bypassing institutional approval |
| Storage Formats & Bucket | Private Supabase Storage bucket (`notice-documents`) accepting PDF + scanned circular images (`png`, `jpg`, `jpeg`) up to 16 MB | Keeps existing OCR ingestion (`pypdf` + `pytesseract`) functional while preventing direct public file access |
| Credentials & Secrets | `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, and backend-only `SUPABASE_SERVICE_ROLE_KEY` in `.env` (git-ignored) and `.env.example` | Zero secrets exposed in Jinja templates, JS, or git |

## Constraints

- **No UI redesign:** Preserve all existing HTML templates, CSS classes, sidebar navigation, modals, filters, and interactions.
- **No role trust from client:** Role (`student` / `admin`) is stored in `profiles` in Postgres and resolved server-side from verified Supabase JWTs.
- **UUID primary keys:** Core Supabase tables (`profiles`, `notices`, `notice_documents`, `notifications`, `activity_logs`, plus `categories`, `saved_notices`, `reminder_settings`) use UUID primary keys and foreign keys.
- **Preserve existing features:** Maintain OCR extraction, rule-based categorization, personalization, bookmarks, reminders, `.ics` calendar export, and Student ID/USN login support.
