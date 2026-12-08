
def check_eligibility(student, scholarship):
    reasons = []

    cgpa = float(student.get("cgpa") or 0)
    income = float(
        student.get("family_income",
        student.get("annual_income", 0)) or 0
    )

    min_cgpa = float(scholarship.get("min_cgpa") or 0)
    max_income = float(scholarship.get("max_family_income") or 0)

    if cgpa < min_cgpa:
        reasons.append("Minimum CGPA requirement not met")

    if max_income > 0 and income > max_income:
        reasons.append("Family income exceeds the limit")

    state = scholarship.get("state")
    if state and state.lower() != "all":
        if (student.get("state") or "").lower() != state.lower():
            reasons.append("State requirement not met")

    category = scholarship.get("category")
    if category and category.lower() != "all":
        if (student.get("category") or "").lower() != category.lower():
            reasons.append("Category requirement not met")

    course = scholarship.get("eligible_course")
    if course and course.lower() != "all":
        if (student.get("course") or "").lower() != course.lower():
            reasons.append("Course requirement not met")

    return {
        "eligible": len(reasons) == 0,
        "reasons": reasons
    }
