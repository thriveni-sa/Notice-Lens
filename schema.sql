-- =============================================================================
-- NoticeLens – College Notice Intelligence Platform
-- Phase 2 Database Architecture & Relational Schema
-- Target Engine: MySQL 8.0+ / MariaDB 10.5+
-- Collation: utf8mb4_unicode_ci
-- =============================================================================

CREATE DATABASE IF NOT EXISTS noticelens_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE noticelens_db;

-- -----------------------------------------------------------------------------
-- 1. Table: users
-- Represents students, faculty, and administrative officers with role permissions.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(120) NOT NULL,
    email VARCHAR(150) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('admin', 'student') NOT NULL DEFAULT 'student',
    student_id VARCHAR(50) NULL,
    college_name VARCHAR(150) NULL,
    department VARCHAR(100) NULL,
    academic_year VARCHAR(50) NULL,
    phone VARCHAR(30) NULL,
    section VARCHAR(20) NULL,
    current_semester VARCHAR(50) NULL,
    interests VARCHAR(255) NULL,
    in_app_alerts_enabled TINYINT(1) NOT NULL DEFAULT 1,
    email_notifications_enabled TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_users_email UNIQUE (email),
    INDEX idx_users_role (role),
    INDEX idx_users_department (department)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- 2. Table: categories
-- Academic and administrative classification of college circulars.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS categories (
    id INT AUTO_INCREMENT PRIMARY KEY,
    category_name VARCHAR(100) NOT NULL,
    description TEXT NULL,
    CONSTRAINT uq_categories_name UNIQUE (category_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- 3. Table: notices
-- Ingested and digitized notices, extracted OCR text, dates, and metadata.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS notices (
    id INT AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    description TEXT NULL,
    original_filename VARCHAR(255) NULL,
    stored_filename VARCHAR(255) NULL,
    file_type VARCHAR(50) NULL,
    extracted_text LONGTEXT NULL,
    event_date DATETIME NULL,
    deadline DATETIME NULL,
    venue VARCHAR(255) NULL,
    department VARCHAR(100) NULL,
    eligibility VARCHAR(255) NULL,
    category_id INT NULL,
    status ENUM('draft', 'published', 'archived') NOT NULL DEFAULT 'published',
    uploaded_by INT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_notices_category FOREIGN KEY (category_id)
        REFERENCES categories(id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_notices_uploader FOREIGN KEY (uploaded_by)
        REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    INDEX idx_notices_title (title),
    INDEX idx_notices_status (status),
    INDEX idx_notices_department (department),
    INDEX idx_notices_deadline (deadline),
    INDEX idx_notices_event_date (event_date),
    INDEX idx_notices_category_id (category_id),
    INDEX idx_notices_uploaded_by (uploaded_by)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- 4. Table: saved_notices
-- Student bookmarks for quick recall and offline viewing.
-- Enforces unique constraint (user_id, notice_id) to eliminate duplicates.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS saved_notices (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    notice_id INT NOT NULL,
    saved_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_saved_notices_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_saved_notices_notice FOREIGN KEY (notice_id)
        REFERENCES notices(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT uq_user_notice_save UNIQUE (user_id, notice_id),
    INDEX idx_saved_notices_user (user_id),
    INDEX idx_saved_notices_notice (notice_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- 5. Table: reminder_settings
-- Personalized alerts for upcoming deadlines and campus events.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reminder_settings (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    notice_id INT NOT NULL,
    reminder_date DATETIME NOT NULL,
    reminder_type VARCHAR(50) NOT NULL DEFAULT 'email',
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT fk_reminders_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_reminders_notice FOREIGN KEY (notice_id)
        REFERENCES notices(id) ON DELETE CASCADE ON UPDATE CASCADE,
    INDEX idx_reminders_user_date (user_id, reminder_date),
    INDEX idx_reminders_notice (notice_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- 6. Table: notifications
-- In-app alert notifications for deadlines, events, and circular updates.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS notifications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    notice_id INT NULL,
    title VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    notification_type VARCHAR(50) NOT NULL DEFAULT 'deadline',
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_notifications_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_notifications_notice FOREIGN KEY (notice_id)
        REFERENCES notices(id) ON DELETE CASCADE ON UPDATE CASCADE,
    INDEX idx_user_unread_notifications (user_id, is_read),
    INDEX idx_notifications_notice (notice_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- Initial Seed Data: Categories
-- -----------------------------------------------------------------------------
INSERT INTO categories (category_name, description) VALUES
('Examinations', 'Semester examination schedules, hall tickets, revaluation, timetables, and grading circulars.'),
('Workshops', 'Hands-on technical workshops, training bootcamps, and faculty development.'),
('Internships', 'Summer internship opportunities, research fellowships, and stipends.'),
('Hackathons', 'Coding competitions, hackathons, ideathons, and innovation challenges.'),
('College Events', 'Cultural fests, sports tournaments, athletics, and annual day celebrations.'),
('Placements', 'Campus placement drives, corporate recruitment, and salary packages.'),
('Scholarships', 'Merit-based scholarships, financial aid, and fee concessions.'),
('Academic Announcements', 'Syllabus updates, attendance requirements, holiday lists, and official circulars.'),
('Other', 'General institutional circulars and miscellaneous notices.')
ON DUPLICATE KEY UPDATE description=VALUES(description);

-- -----------------------------------------------------------------------------
-- Initial Seed Data: Default Administrative & Student Accounts
-- Passwords hashed using PBKDF2:SHA256 (Default password: "AdminPassword123!" & "StudentPassword123!")
-- -----------------------------------------------------------------------------
INSERT INTO users (full_name, email, password_hash, role, department, academic_year) VALUES
('Campus Administrator', 'admin@college.edu', 'scrypt:32768:8:1$n40O3U7156L8gZvh$3be77bf3fb741ce5e4eeb0201389e6eb1b9b9a674faaaae273c52e1f2b60451bfd4f6c44933932822d3b4e6db6509f6d132644ce094a4c688d6ef7d37a2ae55c', 'admin', 'Administration', NULL),
('Alice Sharma', 'alice.student@college.edu', 'scrypt:32768:8:1$n40O3U7156L8gZvh$3be77bf3fb741ce5e4eeb0201389e6eb1b9b9a674faaaae273c52e1f2b60451bfd4f6c44933932822d3b4e6db6509f6d132644ce094a4c688d6ef7d37a2ae55c', 'student', 'Computer Science', '3rd Year')
ON DUPLICATE KEY UPDATE full_name=VALUES(full_name);

