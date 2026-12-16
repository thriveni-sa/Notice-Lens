"""
SMTP Email Notification Service for NoticeLens.
Dispatches deadline reminders via email using environment variable configurations.
Never hardcodes credentials; handles SMTP connectivity issues gracefully.
"""
import os
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


def send_deadline_email(recipient_email: str, recipient_name: str,
                        notice_title: str, deadline_str: str,
                        notice_id: int, venue: Optional[str] = None) -> bool:
    """
    Send an email notification for an upcoming notice deadline.
    Reads SMTP server, port, and credentials securely from environment variables.
    """
    mail_server = os.getenv("MAIL_SERVER")
    mail_port = int(os.getenv("MAIL_PORT", "587"))
    mail_username = os.getenv("MAIL_USERNAME")
    mail_password = os.getenv("MAIL_PASSWORD")
    mail_use_tls = os.getenv("MAIL_USE_TLS", "true").lower() in ("true", "1", "yes")
    default_sender = os.getenv("MAIL_DEFAULT_SENDER", "notifications@noticelens.edu")

    # If SMTP is not configured in local environment, log mock delivery safely
    if not mail_server or not mail_username:
        logger.info(
            "[MOCK EMAIL DISPATCH] To: %s <%s> | Subject: Deadline Reminder: %s | Due: %s",
            recipient_name, recipient_email, notice_title, deadline_str
        )
        return True

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"NoticeLens Deadline Reminder: {notice_title}"
    msg["From"] = default_sender
    msg["To"] = recipient_email

    text_body = (
        f"Hello {recipient_name},\n\n"
        f"This is an automated reminder from the NoticeLens College Intelligence Platform.\n\n"
        f"Notice: {notice_title}\n"
        f"Upcoming Deadline: {deadline_str}\n"
        f"Venue / Scope: {venue or 'Campus Wide'}\n\n"
        f"Please ensure all required registrations or submissions are completed on time.\n\n"
        f"NoticeLens Platform\n"
    )

    msg.attach(MIMEText(text_body, "plain"))

    try:
        server = smtplib.SMTP(mail_server, mail_port, timeout=10)
        if mail_use_tls:
            server.starttls()
        server.login(mail_username, mail_password)
        server.sendmail(default_sender, [recipient_email], msg.as_string())
        server.quit()
        logger.info("Successfully delivered deadline email to %s for notice #%s", recipient_email, notice_id)
        return True
    except Exception as exc:
        logger.warning("SMTP email dispatch failed to %s: %s (Continuing gracefully)", recipient_email, exc)
        return False


def send_student_welcome_email(recipient_email: str, recipient_name: str,
                               temp_password: str, login_url: str) -> tuple[bool, bool]:
    """
    Send admin-authorized student credentials via SMTP if configured.
    Returns (delivery_succeeded, smtp_is_configured). Never logs plaintext passwords.
    """
    mail_server = os.getenv("MAIL_SERVER")
    mail_port = int(os.getenv("MAIL_PORT", "587"))
    mail_username = os.getenv("MAIL_USERNAME")
    mail_password = os.getenv("MAIL_PASSWORD")
    mail_use_tls = os.getenv("MAIL_USE_TLS", "true").lower() in ("true", "1", "yes")
    default_sender = os.getenv("MAIL_DEFAULT_SENDER", "notifications@noticelens.edu")

    if not mail_server or not mail_username:
        logger.info(
            "[SMTP UNCONFIGURED] Authorized account created for %s <%s> (first-login password change required)",
            recipient_name, recipient_email
        )
        return False, False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "Your SJC Institute of Technology NoticeLens Account Credentials"
    msg["From"] = default_sender
    msg["To"] = recipient_email

    text_body = (
        f"Hello {recipient_name},\n\n"
        f"An administrator has authorized your student account on NoticeLens (SJC Institute of Technology).\n\n"
        f"Login URL: {login_url}\n"
        f"Registered Email: {recipient_email}\n"
        f"Temporary Password: {temp_password}\n\n"
        f"For security, you will be required to change this temporary password upon your first login.\n\n"
        f"NoticeLens Platform\n"
    )
    msg.attach(MIMEText(text_body, "plain"))

    try:
        server = smtplib.SMTP(mail_server, mail_port, timeout=10)
        if mail_use_tls:
            server.starttls()
        server.login(mail_username, mail_password)
        server.sendmail(default_sender, [recipient_email], msg.as_string())
        server.quit()
        logger.info("Sent student onboarding email to %s", recipient_email)
        return True, True
    except Exception as exc:
        logger.warning("Failed sending onboarding email to %s: %s", recipient_email, exc)
        return False, True

