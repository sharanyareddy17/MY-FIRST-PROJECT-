
def _to_float_or_none(value):
    if value is None:
        return None
    text = str(value).replace(",", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except (ValueError, TypeError):
        return None


def check_eligibility(student, scholarship):
    reasons = []
    student = student or {}
    scholarship = scholarship or {}

    cgpa = _to_float_or_none(student.get("cgpa"))
    raw_income = student.get("family_income")
    if raw_income in (None, ""):
        raw_income = student.get("annual_income")
    income = _to_float_or_none(raw_income)

    min_cgpa = _to_float_or_none(scholarship.get("min_cgpa")) or 0.0
    max_income = _to_float_or_none(scholarship.get("max_family_income")) or 0.0

    if min_cgpa > 0:
        if cgpa is None:
            reasons.append("Minimum CGPA requirement cannot be verified (CGPA missing)")
        elif cgpa < min_cgpa:
            reasons.append("Minimum CGPA requirement not met")

    if max_income > 0:
        if income is None:
            reasons.append("Family income information is missing")
        elif income > max_income:
            reasons.append("Family income exceeds the limit")

    state = scholarship.get("state")
    if state and str(state).lower() != "all":
        if (student.get("state") or "").strip().lower() != str(state).strip().lower():
            reasons.append("State requirement not met")

    category = scholarship.get("category")
    if category and str(category).lower() != "all":
        if (student.get("category") or "").strip().lower() != str(category).strip().lower():
            reasons.append("Category requirement not met")

    course = scholarship.get("eligible_course")
    if course and str(course).lower() != "all":
        if (student.get("course") or "").strip().lower() != str(course).strip().lower():
            reasons.append("Course requirement not met")

    return {
        "eligible": len(reasons) == 0,
        "reasons": reasons,
    }
