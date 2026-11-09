"""
Automatic Notice Categorization Engine for NoticeLens.
Rule-based keyword matching to classify circulars into institutional taxonomy.
Supports:
- Examinations
- Workshops
- Internships
- Hackathons
- College Events
- Placements
- Scholarships
- Academic Announcements
- Other
"""
import re
import logging
from typing import Dict, List, Tuple, Any

logger = logging.getLogger(__name__)

# Predefined institutional category taxonomy
STANDARD_CATEGORIES = [
    "Examinations",
    "Workshops",
    "Internships",
    "Hackathons",
    "College Events",
    "Placements",
    "Scholarships",
    "Academic Announcements",
    "Other"
]

# Rule-based regex keyword mappings
CATEGORY_RULES: Dict[str, List[str]] = {
    "Examinations": [
        r"\bexam\b", r"\bexaminations?\b", r"\bhall\s*tickets?\b", r"\btimetables?\b",
        r"\brevaluation\b", r"\bmidterm\b", r"\bend\s*semester\b", r"\bgrade\s*cards?\b",
        r"\bmarksheets?\b", r"\bexam\s*fees?\b", r"\bcontroller\s*of\s*examinations\b",
        r"\bpractical\s*exams?\b", r"\bsupplementary\b", r"\bassessment\b"
    ],
    "Workshops": [
        r"\bworkshops?\b", r"\btraining\b", r"\bseminars?\b", r"\bhands-on\b",
        r"\bbootcamps?\b", r"\bfaculty\s*development\b", r"\bfdp\b", r"\bguest\s*lectures?\b",
        r"\bwebinars?\b", r"\btechnical\s*sessions?\b", r"\blab\s*sessions?\b"
    ],
    "Internships": [
        r"\binternships?\b", r"\binterns?\b", r"\bstipends?\b", r"\bsummer\s*intern\b",
        r"\bindustrial\s*training\b", r"\bresearch\s*intern\b", r"\bapprenticeships?\b",
        r"\bapply\s*for\s*intern\b"
    ],
    "Hackathons": [
        r"\bhackathons?\b", r"\bcoding\s*competition\b", r"\bcodefest\b", r"\bideathons?\b",
        r"\bdevpost\b", r"\bprogramming\s*contest\b", r"\bmakeathons?\b", r"\bappathons?\b",
        r"\bcode\s*sprint\b"
    ],
    "Placements": [
        r"\bplacements?\b", r"\brecruitments?\b", r"\bcampus\s*drive\b", r"\bctc\b",
        r"\blpa\b", r"\bpackages?\b", r"\bjob\s*offers?\b", r"\binterviews?\b",
        r"\bon-campus\b", r"\boff-campus\b", r"\bplacement\s*cells?\b", r"\btpo\b",
        r"\bhiring\b", r"\bshortlisted\b"
    ],
    "Scholarships": [
        r"\bscholarships?\b", r"\bfinancial\s*aid\b", r"\bfee\s*concessions?\b",
        r"\bbursary\b", r"\bfellowships?\b", r"\bgrants?\b", r"\btuition\s*waiver\b",
        r"\bmerit\s*awards?\b", r"\bscholarship\s*portal\b"
    ],
    "College Events": [
        r"\bcollege\s*events?\b", r"\bfests?\b", r"\bcultural\b", r"\bsports\b",
        r"\btournaments?\b", r"\bathletics?\b", r"\bannual\s*day\b", r"\bcelebrations?\b",
        r"\bconvocations?\b", r"\byouth\s*festivals?\b", r"\binter-college\b",
        r"\btrials?\b", r"\bmatches?\b"
    ],
    "Academic Announcements": [
        r"\bacademic\s*announcements?\b", r"\battendance\b", r"\bsyllabus\b",
        r"\bholidays?\b", r"\bcirculars?\b", r"\bregulations?\b", r"\bcurriculum\b",
        r"\bacademic\s*calendar\b", r"\bcommencement\s*of\s*classes\b",
        r"\bcourse\s*registration\b", r"\belectives?\b", r"\bvocation\b"
    ]
}


def categorize_notice(text: str, title: str = "") -> str:
    """
    Classify a notice into one of the standard categories using weighted keyword matching.
    Title matches carry 3x weight compared to body text matches.
    Falls back to 'Other' if no strong matches are found.
    """
    scores = calculate_category_scores(text=text, title=title)
    if not scores:
        return "Other"

    # Find category with highest positive score
    best_category, max_score = max(scores.items(), key=lambda item: item[1])
    if max_score > 0:
        return best_category

    return "Other"


def calculate_category_scores(text: str, title: str = "") -> Dict[str, float]:
    """
    Calculate match scores for each predefined category based on keywords in title and body.
    """
    title_norm = (title or "").lower()
    text_norm = (text or "").lower()
    scores: Dict[str, float] = {cat: 0.0 for cat in STANDARD_CATEGORIES}

    for category, patterns in CATEGORY_RULES.items():
        cat_score = 0.0
        for pattern in patterns:
            # Title matches have high significance (weight = 3.0)
            title_matches = len(re.findall(pattern, title_norm, re.IGNORECASE))
            cat_score += title_matches * 3.0

            # Body text matches (weight = 1.0)
            text_matches = len(re.findall(pattern, text_norm, re.IGNORECASE))
            cat_score += text_matches * 1.0

        scores[category] = cat_score

    return scores


def get_category_breakdown(text: str, title: str = "") -> Dict[str, Any]:
    """
    Return comprehensive classification breakdown with primary category and scores.
    """
    scores = calculate_category_scores(text=text, title=title)
    best_category = categorize_notice(text=text, title=title)
    confidence = scores.get(best_category, 0.0)

    # Normalize relative confidence
    total_score = sum(scores.values())
    pct = round((confidence / total_score * 100), 1) if total_score > 0 else 0.0

    return {
        "predicted_category": best_category,
        "score": confidence,
        "relative_confidence_pct": pct,
        "all_scores": scores
    }

