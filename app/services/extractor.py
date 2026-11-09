"""
Information Extraction Engine for NoticeLens.
Rule-based text analysis using regular expressions and heuristics to identify
candidate notice metadata without fabricating missing information.
"""
import re
import logging
from datetime import datetime
from typing import Dict, Any, Optional, List

logger = logging.getLogger(__name__)

# Predefined department names commonly found in college circulars
KNOWN_DEPARTMENTS = [
    "Computer Science & Engineering",
    "Computer Science & IT",
    "Computer Science",
    "Information Technology",
    "Electronics & Communication",
    "Electronics and Communication",
    "Mechanical Engineering",
    "Civil Engineering",
    "Biotechnology",
    "Business Administration",
    "Physical Education & Sports",
    "Physical Education",
    "Training & Placement Cell",
    "Training and Placement",
    "Controller of Examinations",
    "Directorate of Student Welfare",
    "Academic Affairs",
    "Central Library",
    "Institution Innovation Council",
    "Campus Wide"
]

# Predefined keywords for tagging circulars
NOTICE_KEYWORDS = [
    "Examination", "Timetable", "Hall Ticket", "Revaluation",
    "Placement", "Internship", "Interview", "Recruitment",
    "Hackathon", "Symposium", "Workshop", "Conference",
    "Scholarship", "Financial Aid", "Bursary",
    "Admission", "Registration", "Fee Payment",
    "Sports", "Tournament", "Trials", "Athletics",
    "Library", "Attendance", "Holiday", "Circular"
]

# Date format strings to attempt parsing
DATE_FORMATS = [
    "%d %B %Y",
    "%d %b %Y",
    "%B %d, %Y",
    "%B %d %Y",
    "%b %d, %Y",
    "%b %d %Y",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%Y-%m-%d",
    "%d/%m/%y",
    "%d-%m-%y"
]


class InformationExtractor:
    """Extracts structured candidate metadata from unstructured circular text."""

    @classmethod
    def extract_all(cls, text: str) -> Dict[str, Any]:
        """
        Extract all candidate fields from raw notice text.
        Never invents missing information; unidentifiable fields remain None.
        """
        if not text or not text.strip():
            return {
                "event_name": None,
                "event_date": None,
                "event_date_str": None,
                "deadline": None,
                "deadline_str": None,
                "venue": None,
                "department": None,
                "eligibility": None,
                "keywords": []
            }

        return {
            "event_name": cls.extract_event_name(text),
            "event_date": cls.extract_event_date(text),
            "deadline": cls.extract_deadline(text),
            "venue": cls.extract_venue(text),
            "department": cls.extract_department(text),
            "eligibility": cls.extract_eligibility(text),
            "keywords": cls.extract_keywords(text)
        }

    @classmethod
    def extract_event_name(cls, text: str) -> Optional[str]:
        """Identify candidate event name or circular subject line."""
        # 1. Look for explicit Subject or Title headers
        subject_pattern = re.search(
            r"(?:SUBJECT|SUB|TITLE|REGARDING|RE)\s*[:\-]\s*([^\n\r]+)",
            text,
            re.IGNORECASE
        )
        if subject_pattern:
            title = subject_pattern.group(1).strip()
            # Clean up trailing punctuation
            title = re.sub(r"[\.:\-_]+$", "", title).strip()
            if len(title) >= 5:
                return title

        # 2. Look for lines with NOTICE or CIRCULAR followed by text
        notice_pattern = re.search(
            r"(?:NOTICE|CIRCULAR|ANNOUNCEMENT)\s*[:\-]?\s*([^\n\r]+)",
            text,
            re.IGNORECASE
        )
        if notice_pattern:
            candidate = notice_pattern.group(1).strip()
            if len(candidate) >= 8:
                return candidate

        # 3. Look for prominent uppercase headline in first 5 lines
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for line in lines[:6]:
            # Skip generic institutional headers
            if any(h in line.upper() for h in ["OFFICE OF", "DEPARTMENT OF", "COLLEGE OF", "UNIVERSITY", "CIRCULAR NO"]):
                continue
            if line.isupper() and len(line) >= 10:
                return line

        return None

    @classmethod
    def extract_deadline(cls, text: str) -> Optional[datetime]:
        """
        Identify registration or submission deadline using context keywords and date parsing.
        Never guesses without strong deadline contextual phrasing.
        """
        # Patterns with explicit deadline indicator words
        deadline_patterns = [
            r"(?:last date|deadline|due date|submit before|submit on or before|apply before|apply by|register before|register by|fee clearance deadline)\s*(?:is|for|of|to)?\s*[:\-]?\s*([A-Za-z0-9\s,\/\-]+?)(?:\.|\n|\r|$|5:00|at\s+\d)",
            r"(?:on or before)\s+([A-Za-z0-9\s,\/\-]+?)(?:\.|\n|\r|$|5:00|at\s+\d)"
        ]

        for pattern in deadline_patterns:
            matches = re.finditer(pattern, text, re.IGNORECASE)
            for match in matches:
                candidate_date_str = match.group(1).strip()
                parsed = cls._parse_date_string(candidate_date_str)
                if parsed:
                    return parsed

        return None

    @classmethod
    def extract_event_date(cls, text: str) -> Optional[datetime]:
        """
        Identify event commencement or conduction date using context keywords.
        """
        event_patterns = [
            r"(?:event date|commencing on|commences on|commence on|held on|scheduled on|scheduled for|conducted on|date of (?:the )?(?:event|examination|exam|trials|drive))\s*[:\-]?\s*([A-Za-z0-9\s,\/\-]+?)(?:\.|\n|\r|$|at\s+\d)",
            r"(?:starting from|starting|starts on)\s+([A-Za-z0-9\s,\/\-]+?)(?:\.|\n|\r|$|at\s+\d)",
            r"(?:Date)\s*[:\-]\s*([A-Za-z0-9\s,\/\-]+?)(?:\.|\n|\r|$)"
        ]

        for pattern in event_patterns:
            matches = re.finditer(pattern, text, re.IGNORECASE)
            for match in matches:
                candidate_date_str = match.group(1).strip()
                parsed = cls._parse_date_string(candidate_date_str)
                if parsed:
                    return parsed

        return None

    @classmethod
    def _parse_date_string(cls, raw: str) -> Optional[datetime]:
        """Attempt to parse date from raw candidate substring using regular expressions and formats."""
        if not raw:
            return None

        # Clean ordinals: 1st -> 1, 2nd -> 2, 3rd -> 3, 20th -> 20
        cleaned = re.sub(r"(\d+)(?:st|nd|rd|th)", r"\1", raw, flags=re.IGNORECASE)
        # Normalize whitespace
        cleaned = re.sub(r"\s+", " ", cleaned).strip()

        # Look for date patterns inside candidate string
        date_candidates = re.findall(
            r"\b(?:\d{1,2}[\s/-]+[A-Za-z]+[\s/-]+\d{2,4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})\b",
            cleaned
        )

        for candidate in date_candidates:
            cand_clean = candidate.replace(",", "").strip()
            for fmt in DATE_FORMATS:
                try:
                    dt = datetime.strptime(cand_clean, fmt)
                    # Filter out implausible years (e.g. before 2020 or after 2040)
                    if 2020 <= dt.year <= 2040:
                        return dt
                except ValueError:
                    continue

        return None

    @classmethod
    def extract_venue(cls, text: str) -> Optional[str]:
        """Extract event location or venue."""
        venue_pattern = re.search(
            r"(?:\b(?:VENUE|LOCATION|PLACE)\s*[:\-]\s*|\bHELD AT\s+)([^\n\r\.]+)",
            text,
            re.IGNORECASE
        )
        if venue_pattern:
            venue = venue_pattern.group(1).strip()
            venue = re.sub(r"[\.:\-_]+$", "", venue).strip()
            if len(venue) >= 3 and not any(kw in venue.lower() for kw in ["examination", "timetable", "student", "deadline"]):
                return venue

        # Keyword based search in lines
        venue_keywords = [
            r"auditorium", r"seminar hall", r"block [a-z0-9]+", r"room no\.?\s*\w+",
            r"central computing facility", r"sports ground", r"placement cell", r"placement center"
        ]
        for line in text.splitlines():
            line_str = line.strip()
            for kw in venue_keywords:
                match = re.search(rf"\b({kw})\b", line_str, re.IGNORECASE)
                if match:
                    at_match = re.search(rf"(?:at|in|venue[:\s]+)\s+([A-Za-z0-9\s\-]+)", line_str, re.IGNORECASE)
                    if at_match:
                        cand = at_match.group(1).strip().rstrip(".,")
                        if len(cand) >= 4:
                            return cand[:80]
                    return line_str[:100]

        return None

    @classmethod
    def extract_department(cls, text: str) -> Optional[str]:
        """Identify matching academic department or administrative body."""
        for dept in KNOWN_DEPARTMENTS:
            if re.search(rf"\b{re.escape(dept)}\b", text, re.IGNORECASE):
                return dept
        return None

    @classmethod
    def extract_eligibility(cls, text: str) -> Optional[str]:
        """Extract eligibility criteria requirements."""
        elig_pattern = re.search(
            r"(?:ELIGIBILITY|ELIGIBLE BRANCHES|ELIGIBLE CRITERIA|CRITERIA)\s*[:\-]\s*([^\n\r]+)",
            text,
            re.IGNORECASE
        )
        if elig_pattern:
            elig = elig_pattern.group(1).strip()
            if len(elig) >= 4:
                return elig

        # Look for CGPA or Year requirement
        cgpa_match = re.search(r"([^\n\r]*(?:CGPA|backlogs?|pre-final year|all students)[^\n\r]*)", text, re.IGNORECASE)
        if cgpa_match:
            candidate = cgpa_match.group(1).strip()
            if len(candidate) <= 120 and len(candidate) >= 8:
                return candidate

        return None

    @classmethod
    def extract_keywords(cls, text: str) -> List[str]:
        """Identify relevant categorization tags present in document."""
        found = []
        for kw in NOTICE_KEYWORDS:
            if re.search(rf"\b{re.escape(kw)}\b", text, re.IGNORECASE):
                if kw not in found:
                    found.append(kw)
        return found
