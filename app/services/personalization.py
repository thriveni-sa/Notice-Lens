"""
Notice Personalization & Relevance Engine for NoticeLens.
Prioritizes campus notices according to:
- Student department
- Academic year
- Student-selected interest categories
- Upcoming deadlines & recency

Guarantees:
Never hides other published notices; assigns explainable relevance scores
and highlights high-priority recommendations in the student portal.
"""
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Tuple
from app.models import Notice, User, Category


def calculate_notice_relevance(notice: Notice, student: Optional[User]) -> Tuple[float, List[str]]:
    """
    Compute personalized relevance score (0.0 - 100.0) and explainable match reasons
    for a notice relative to a given student profile.
    """
    if not student or not student.is_student:
        return 0.0, []

    score = 0.0
    match_reasons: List[str] = []
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # 1. Department Relevance (+10 points for specific, +5 for campus-wide)
    student_dept = (student.department or "").strip().lower()
    notice_dept = (notice.department or "").strip().lower()

    if student_dept and notice_dept:
        if student_dept in notice_dept or notice_dept in student_dept:
            score += 10.0
            match_reasons.append("Your Department")
        elif notice_dept in ["campus wide", "all", "all departments", "general", "institute wide"]:
            score += 5.0
            match_reasons.append("Campus Wide")
    elif notice_dept in ["campus wide", "all", "all departments", "general"]:
        score += 5.0
        match_reasons.append("Campus Wide")

    # 2. Academic Year Relevance (+8 points)
    student_year = (student.academic_year or "").strip().lower()
    if student_year:
        combined_text = f"{notice.title} {notice.eligibility or ''} {notice.description or ''} {notice.extracted_text or ''}".lower()
        year_matched = False

        if student_year in combined_text:
            year_matched = True
        # Academic year synonym checks
        elif "1st" in student_year or "first" in student_year:
            if any(term in combined_text for term in ["1st year", "first year", "freshers", "freshmen"]):
                year_matched = True
        elif "2nd" in student_year or "second" in student_year:
            if any(term in combined_text for term in ["2nd year", "second year", "sophomore"]):
                year_matched = True
        elif "3rd" in student_year or "third" in student_year:
            if any(term in combined_text for term in ["3rd year", "third year", "pre-final", "pre-final year"]):
                year_matched = True
        elif "4th" in student_year or "final" in student_year:
            if any(term in combined_text for term in ["4th year", "final year", "graduating batch", "passing out"]):
                year_matched = True

        if year_matched:
            score += 8.0
            match_reasons.append(f"Targeting {student.academic_year}")

    # 3. Student-Selected Interest Categories (+7 points)
    interest_list = student.interest_list
    if interest_list and notice.category:
        cat_name = notice.category.category_name.strip().lower()
        for interest in interest_list:
            if interest.lower() == cat_name or interest.lower() in cat_name:
                score += 7.0
                match_reasons.append(f"Interest: {notice.category.category_name}")
                break

    # 4. Urgent Deadline Boost (+4 points)
    if notice.deadline:
        d_naive = notice.deadline.replace(tzinfo=None) if notice.deadline.tzinfo else notice.deadline
        if now <= d_naive <= now + timedelta(days=7):
            score += 4.0
            match_reasons.append("Deadline in < 7 Days")
        elif now <= d_naive <= now + timedelta(days=14):
            score += 2.0

    # 5. Publication Recency Boost (+2 points for last 3 days)
    if notice.created_at:
        c_naive = notice.created_at.replace(tzinfo=None) if notice.created_at.tzinfo else notice.created_at
        if now - c_naive <= timedelta(days=3):
            score += 2.0

    return score, match_reasons


def rank_notices_for_student(notices: List[Notice], student: Optional[User]) -> List[Dict[str, Any]]:
    """
    Score and sort notices based on personalized relevance without hiding any notice.
    Returns list of dicts with notice entity and personalization metadata.
    """
    ranked = []
    for notice in notices:
        score, reasons = calculate_notice_relevance(notice, student)
        ranked.append({
            "notice": notice,
            "relevance_score": score,
            "match_reasons": reasons,
            "is_recommended": score >= 10.0 or (score >= 7.0 and len(reasons) >= 1)
        })

    # Sort descending by relevance score, secondary sorting by publication date
    ranked.sort(
        key=lambda item: (
            item["relevance_score"],
            item["notice"].created_at or datetime.min
        ),
        reverse=True
    )
    return ranked

