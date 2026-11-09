"""
Calendar Integration Service for NoticeLens.
Generates RFC 5545 compliant iCalendar (.ics) files for campus events and deadlines.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional
from app.models import Notice


def _format_ics_datetime(dt: datetime) -> str:
    """Format datetime into standard iCalendar UTC string: YYYYMMDDTHHMMSSZ."""
    # Ensure datetime is treated as UTC
    if dt.tzinfo is None:
        dt_utc = dt
    else:
        dt_utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt_utc.strftime("%Y%m%dT%H%M%SZ")


def _escape_ics_text(text: Optional[str]) -> str:
    """Escape text characters according to RFC 5545 specification."""
    if not text:
        return ""
    # In RFC 5545: backslash, semicolon, comma must be escaped; newlines formatted as \n
    escaped = text.replace("\\", "\\\\")
    escaped = escaped.replace(";", "\\;")
    escaped = escaped.replace(",", "\\,")
    escaped = escaped.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")
    return escaped.strip()


def generate_ics_calendar(notice: Notice) -> str:
    """
    Export notice event details into an RFC 5545 iCalendar (.ics) formatted string.
    Includes:
    - Event title (SUMMARY)
    - Event / deadline date (DTSTART, DTEND)
    - Venue (LOCATION)
    - Description (DESCRIPTION)
    
    Validation:
    Raises ValueError if notice lacks a verified calendar date.
    """
    if not notice:
        raise ValueError("Invalid notice record provided for calendar generation.")

    # Determine event date or deadline date
    if notice.event_date:
        dt_start = notice.event_date
        # Default duration: 2 hours
        dt_end = dt_start + timedelta(hours=2)
        summary_prefix = "Event: "
    elif notice.deadline:
        dt_start = notice.deadline
        # Default deadline block: 1 hour prior to deadline
        dt_end = dt_start + timedelta(hours=1)
        summary_prefix = "Deadline: "
    else:
        raise ValueError(f"Notice #{notice.id} does not contain a verified event date or deadline for calendar export.")

    now_utc = datetime.now(timezone.utc)
    dtstamp_str = _format_ics_datetime(now_utc)
    dtstart_str = _format_ics_datetime(dt_start)
    dtend_str = _format_ics_datetime(dt_end)

    title = _escape_ics_text(f"{summary_prefix}{notice.title}")
    venue = _escape_ics_text(notice.venue or "Campus Wide")
    
    desc_lines = []
    if notice.description:
        desc_lines.append(notice.description)
    if notice.department:
        desc_lines.append(f"Department: {notice.department}")
    if notice.eligibility:
        desc_lines.append(f"Eligibility: {notice.eligibility}")
    desc_lines.append(f"NoticeLens Reference ID: NL-{notice.id}")
    description = _escape_ics_text("\n\n".join(desc_lines))

    uid = f"noticelens-notice-{notice.id}@noticelens.edu"

    ics_content = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//NoticeLens//College Notice Intelligence Platform//EN\r\n"
        "CALSCALE:GREGORIAN\r\n"
        "METHOD:PUBLISH\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\n"
        f"DTSTAMP:{dtstamp_str}\r\n"
        f"DTSTART:{dtstart_str}\r\n"
        f"DTEND:{dtend_str}\r\n"
        f"SUMMARY:{title}\r\n"
        f"LOCATION:{venue}\r\n"
        f"DESCRIPTION:{description}\r\n"
        "STATUS:CONFIRMED\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )

    return ics_content

