"""Smart Scholarship Recommendation & Document Gap Analysis engine.

Reuses ScholarConnect's baseline `eligibility.check_eligibility()` while
evaluating expanded academic, financial, personal, disability, and
scheme-specific criteria across the automatically discovered All-India
scholarship catalogue.
"""

import re
import pandas as pd

from document_analyzer import combine_profile_with_documents, normalize_document_name
from eligibility import check_eligibility


SCHOLARSHIP_FILTERS = [
    "All India scholarships",
    "State scholarships",
    "Merit-based scholarships",
    "Income-based scholarships",
    "Category-based scholarships",
    "Technical education scholarships",
]


def _has_value(val):
    if val is None:
        return False
    text = str(val).strip()
    return bool(text) and text.lower() not in {"select", "none", "nan", ""}


def _to_float(val, default=None):
    if not _has_value(val):
        return default
    try:
        return float(str(val).replace(",", "").strip())
    except (ValueError, TypeError):
        return default


def _split_multi_values(spec):
    return [part.strip().lower() for part in re.split(r"[,/|]", str(spec)) if part.strip()]


def _infer_education_level(course):
    c = str(course or "").strip().lower()
    if not c or c == "select":
        return ""
    if c in {"b.tech", "b.sc", "b.com", "b.a", "bca", "b.e", "bba"}:
        return "UG"
    if c in {"m.tech", "m.sc", "mba", "mca", "m.a", "m.com"}:
        return "PG"
    if "diploma" in c:
        return "Diploma"
    return "Other"


def _normalize_scholarship_row(row):
    """Map MySQL scholarship column names to eligibility.py compatible keys."""
    sch = dict(row)
    if sch.get("min_cgpa") is None and sch.get("minimum_cgpa") is not None:
        sch["min_cgpa"] = sch.get("minimum_cgpa")
    if sch.get("max_family_income") is None and sch.get("maximum_family_income") is not None:
        sch["max_family_income"] = sch.get("maximum_family_income")
    if not sch.get("eligible_course") and sch.get("course_level"):
        sch["eligible_course"] = sch.get("course_level")
    return sch


def _extract_required_doc_list(scholarship, scholarship_docs_map=None):
    """Get canonical list of required documents for a scholarship."""
    sid = scholarship.get("scholarship_id")
    if scholarship_docs_map and sid in scholarship_docs_map:
        docs = [normalize_document_name(item["document_name"]) for item in scholarship_docs_map[sid]]
        if docs:
            return list(dict.fromkeys(docs))

    raw_req = scholarship.get("required_documents") or ""
    if str(raw_req).strip():
        parts = [normalize_document_name(p) for p in str(raw_req).split(",") if p.strip()]
        return list(dict.fromkeys(parts))

    return []


def compute_document_gap(required_docs, uploaded_documents):
    """Compare required documents against uploaded student documents across clear statuses."""
    uploaded_by_type = {}
    for doc in uploaded_documents or []:
        canonical = normalize_document_name(doc.get("name") or doc.get("document_type"))
        uploaded_by_type[canonical.lower()] = doc

    available = []
    missing = []
    requires_verification = []
    unreadable_or_expired = []
    officially_verified = []

    for req in required_docs:
        canonical_req = normalize_document_name(req)
        matched = uploaded_by_type.get(canonical_req.lower())
        if matched:
            v_status = str(matched.get("verification_status") or "Recognized – Awaiting Review")
            v_lower = v_status.lower()
            entry = {
                "document": canonical_req,
                "filename": matched.get("filename", "Uploaded"),
                "verification_status": v_status,
            }
            available.append(entry)
            if v_lower == "verified":
                officially_verified.append(entry)
            elif any(k in v_lower for k in ("could not read", "unreadable", "ocr unavailable", "low text", "expired", "outdated")):
                unreadable_or_expired.append(entry)
            else:
                requires_verification.append(entry)
        else:
            missing.append({"document": canonical_req})

    total = len(required_docs)
    readiness = round((len(available) / total) * 100.0, 1) if total > 0 else 100.0

    return {
        "required_documents": required_docs,
        "available_documents": available,
        "missing_documents": missing,
        "requires_verification_documents": requires_verification,
        "unreadable_or_expired_documents": unreadable_or_expired,
        "officially_verified_documents": officially_verified,
        "readiness_percent": readiness,
    }


def evaluate_single_scholarship(student, scholarship_row, uploaded_documents=None, scholarship_docs_map=None):
    """Evaluate a student against one scholarship for eligibility + document readiness.

    Never marks a student 'Eligible' when mandatory information is missing.
    """
    sch = _normalize_scholarship_row(scholarship_row)
    base_student = dict(student or {})
    combined_student, doc_confirmations, doc_discrepancies = combine_profile_with_documents(
        base_student,
        uploaded_documents or [],
    )

    # Keep a single-value course/state/category copy for baseline eligibility.check_eligibility()
    baseline_sch = dict(sch)
    if _has_value(baseline_sch.get("state")) and "," in str(baseline_sch.get("state")):
        baseline_sch["state"] = "All"
    if _has_value(baseline_sch.get("category")) and "," in str(baseline_sch.get("category")):
        baseline_sch["category"] = "All"
    if _has_value(baseline_sch.get("eligible_course")) and "," in str(baseline_sch.get("eligible_course")):
        baseline_sch["eligible_course"] = "All"

    base_result = check_eligibility(combined_student, baseline_sch)
    fail_reasons = [
        r for r in base_result["reasons"]
        if r not in {
            "Minimum CGPA requirement cannot be verified (CGPA missing)",
            "Family income information is missing",
        }
    ]
    satisfied_conditions = []
    verification_notes = []
    missing_info = []

    student_cgpa = _to_float(combined_student.get("cgpa"))
    student_pct = _to_float(combined_student.get("percentage"))
    raw_income = combined_student.get("family_income")
    if raw_income in (None, ""):
        raw_income = combined_student.get("annual_income")
    student_income = _to_float(raw_income)
    student_state = str(combined_student.get("state") or "").strip()
    student_cat = str(combined_student.get("category") or "").strip()
    student_course = str(combined_student.get("course") or "").strip()
    student_edu_level = _infer_education_level(student_course)

    min_cgpa = _to_float(sch.get("min_cgpa"), 0.0)
    min_pct = _to_float(sch.get("minimum_percentage"), 0.0)
    max_income = _to_float(sch.get("max_family_income"), 0.0)

    # 1. CGPA check
    if min_cgpa and min_cgpa > 0:
        if student_cgpa is None:
            missing_info.append(f"Current CGPA (minimum {min_cgpa} required)")
            verification_notes.append(f"Mandatory CGPA (>= {min_cgpa}) is missing from profile/documents.")
        elif student_cgpa < min_cgpa:
            fail_reasons = [
                f"Minimum CGPA ({min_cgpa}) not met (yours: {student_cgpa})."
                if r == "Minimum CGPA requirement not met" else r
                for r in fail_reasons
            ]
        else:
            satisfied_conditions.append(f"CGPA {student_cgpa} meets minimum {min_cgpa}")

    # 2. Percentage check
    if min_pct and min_pct > 0:
        if student_pct is None:
            missing_info.append(f"Previous Academic Percentage (minimum {min_pct}% required)")
            verification_notes.append(f"Mandatory academic percentage (>= {min_pct}%) is missing from profile/documents.")
        elif student_pct < min_pct:
            fail_reasons.append(f"Minimum percentage ({min_pct}%) not met (yours: {student_pct}%).")
        else:
            satisfied_conditions.append(f"Academic percentage {student_pct}% meets minimum {min_pct}%")

    # 3. Family income check
    if max_income and max_income > 0:
        if student_income is None:
            missing_info.append(f"Annual Family Income (limit ₹{int(max_income):,})")
            verification_notes.append(f"Mandatory annual family income (limit ₹{int(max_income):,}) is missing.")
        elif student_income <= max_income:
            satisfied_conditions.append(f"Annual family income ₹{int(student_income):,} is within limit ₹{int(max_income):,}")
        else:
            fail_reasons = [
                f"Annual family income ₹{int(student_income):,} exceeds limit ₹{int(max_income):,}"
                if r == "Family income exceeds the limit" else r
                for r in fail_reasons
            ]

    # 4. State / Domicile check (handles single & comma-separated states)
    state_req = sch.get("state")
    if _has_value(state_req) and str(state_req).strip().lower() != "all":
        allowed_states = _split_multi_values(state_req)
        if not _has_value(student_state):
            fail_reasons = [r for r in fail_reasons if r != "State requirement not met"]
            missing_info.append(f"State / Domicile ({state_req})")
            verification_notes.append(f"Mandatory state/domicile ({state_req}) is missing from profile.")
        elif student_state.lower() in allowed_states:
            satisfied_conditions.append(f"State matches requirement ({student_state})")
        else:
            fail_reasons = [r for r in fail_reasons if r != "State requirement not met"]
            fail_reasons.append(f"State requirement ({state_req}) not met (yours: {student_state}).")
    elif _has_value(student_state):
        satisfied_conditions.append("Open to all states/domiciles across India")
    else:
        missing_info.append("State / Domicile in student profile")

    # 5. Category check (handles single & comma-separated categories)
    cat_req = sch.get("category")
    if _has_value(cat_req) and str(cat_req).strip().lower() != "all":
        allowed_cats = _split_multi_values(cat_req)
        if not _has_value(student_cat):
            fail_reasons = [r for r in fail_reasons if r != "Category requirement not met"]
            missing_info.append(f"Category ({cat_req})")
            verification_notes.append(f"Mandatory category ({cat_req}) is missing from profile.")
        elif student_cat.lower() in allowed_cats:
            satisfied_conditions.append(f"Category matches requirement ({student_cat})")
        else:
            fail_reasons = [r for r in fail_reasons if r != "Category requirement not met"]
            fail_reasons.append(f"Category requirement ({cat_req}) not met (yours: {student_cat}).")
    elif not _has_value(student_cat):
        missing_info.append("Category in student profile")

    # 6. Course & Education level check
    course_req = sch.get("eligible_course") or sch.get("course_level")
    if _has_value(course_req) and str(course_req).strip().lower() != "all":
        allowed_courses = _split_multi_values(course_req)
        if not _has_value(student_course):
            fail_reasons = [r for r in fail_reasons if r != "Course requirement not met"]
            missing_info.append(f"Course ({course_req})")
            verification_notes.append(f"Mandatory course ({course_req}) is missing from profile.")
        elif student_course.lower() in allowed_courses:
            satisfied_conditions.append(f"Course matches requirement ({student_course})")
        else:
            fail_reasons = [r for r in fail_reasons if r != "Course requirement not met"]
            fail_reasons.append(f"Course requirement ({course_req}) not met (yours: {student_course}).")
    elif not _has_value(student_course):
        missing_info.append("Course in student profile")

    edu_req = sch.get("education_level")
    if _has_value(edu_req) and str(edu_req).strip().lower() != "all":
        allowed_edu = _split_multi_values(edu_req)
        if not student_edu_level:
            missing_info.append(f"Education level ({edu_req})")
            verification_notes.append(f"Education level ({edu_req}) cannot be confirmed without course.")
        elif student_edu_level.lower() in allowed_edu:
            satisfied_conditions.append(f"Education level ({student_edu_level}) matches ({edu_req})")
        elif student_edu_level == "Other":
            verification_notes.append(f"Confirm whether your course qualifies as {edu_req}.")
        else:
            fail_reasons.append(f"Education level requirement ({edu_req}) not met (inferred: {student_edu_level}).")

    # 7. Branch, Study Year, Semester
    branch_req = sch.get("eligible_branch")
    if _has_value(branch_req) and str(branch_req).strip().lower() != "all":
        student_branch = str(combined_student.get("branch") or "").strip().lower()
        allowed_branches = _split_multi_values(branch_req)
        if not student_branch:
            missing_info.append(f"Branch / Department ({branch_req})")
            verification_notes.append(f"Branch ({branch_req}) is missing from profile.")
        elif any(b in student_branch or student_branch in b for b in allowed_branches):
            satisfied_conditions.append(f"Branch matches ({combined_student.get('branch')})")
        else:
            fail_reasons.append(f"Branch requirement ({branch_req}) not met.")

    year_req = sch.get("eligible_study_year")
    if _has_value(year_req) and str(year_req).strip().lower() != "all":
        student_year = str(combined_student.get("study_year") or "").strip().lower()
        allowed_years = _split_multi_values(year_req)
        if not _has_value(student_year):
            missing_info.append(f"Current Year of Study ({year_req})")
            verification_notes.append(f"Year of study ({year_req}) is missing from profile.")
        elif any(y in student_year or student_year in y for y in allowed_years):
            satisfied_conditions.append(f"Year of study matches ({combined_student.get('study_year')})")
        else:
            fail_reasons.append(f"Study year requirement ({year_req}) not met (yours: {combined_student.get('study_year')}).")

    sem_req = sch.get("eligible_semester")
    if _has_value(sem_req) and str(sem_req).strip().lower() != "all":
        student_sem = str(combined_student.get("semester") or "").strip().lower()
        allowed_sems = _split_multi_values(sem_req)
        if not _has_value(student_sem):
            missing_info.append(f"Current Semester ({sem_req})")
            verification_notes.append(f"Semester ({sem_req}) is missing from profile.")
        elif student_sem in allowed_sems:
            satisfied_conditions.append(f"Semester matches ({combined_student.get('semester')})")
        else:
            fail_reasons.append(f"Semester requirement ({sem_req}) not met (yours: {combined_student.get('semester')}).")

    # 8. Gender requirement
    gender_req = sch.get("gender_requirement")
    if _has_value(gender_req) and str(gender_req).strip().lower() != "all":
        student_gender = str(combined_student.get("gender") or "").strip()
        if not _has_value(student_gender):
            missing_info.append(f"Gender ({gender_req} required)")
            verification_notes.append(f"Gender requirement ({gender_req}) is missing from profile.")
        elif student_gender.lower() == str(gender_req).strip().lower():
            satisfied_conditions.append(f"Gender matches ({student_gender})")
        else:
            fail_reasons.append(f"Gender requirement ({gender_req}) not met (yours: {student_gender}).")

    # 9. Disability & special scheme conditions
    uploaded_names = {
        normalize_document_name(d.get("name") or d.get("document_type")).lower()
        for d in (uploaded_documents or [])
    }
    dis_req = str(sch.get("disability_requirement") or "No").strip().lower()
    if dis_req == "yes":
        dis_status = str(combined_student.get("disability_status") or "").strip().lower()
        if dis_status == "no" and "disability certificate" not in uploaded_names:
            fail_reasons.append("Requires >= 40% Disability / UDID status (profile indicates No).")
        elif dis_status in {"yes", "true", "1"} or "disability certificate" in uploaded_names:
            satisfied_conditions.append("Disability status/certificate present (official verification required)")
        else:
            missing_info.append("Disability status (>= 40%) or Disability Certificate / UDID card")
            verification_notes.append(
                "Requires >= 40% Disability Certificate / UDID card verification."
            )

    other_cond = str(sch.get("other_conditions") or "").strip()
    if other_cond:
        lower_cond = other_cond.lower()
        if "minority" in lower_cond:
            verification_notes.append("Requires confirmation of notified minority community status.")
        elif "only girl child" in lower_cond or "single girl child" in lower_cond:
            verification_notes.append("Requires confirmation of single girl child status and age <= 30 years.")
        elif "80th percentile" in lower_cond:
            verification_notes.append("Requires confirmation that Class XII score is above board's 80th percentile.")
        elif "aptitude test" in lower_cond:
            verification_notes.append("Selection requires qualifying the provider's online aptitude test.")

    # Note when key eligibility data came from an unverified uploaded document rather than saved profile
    for conf in doc_confirmations:
        field_key = conf.get("field")
        if not _has_value(base_student.get(field_key)) and _has_value(combined_student.get(field_key)):
            verification_notes.append(
                f"{conf['label']} ({conf['extracted_value']}) was read from unverified '{conf['source_document']}' — save to profile and await official verification."
            )

    # 10. Document gap analysis
    required_docs = _extract_required_doc_list(sch, scholarship_docs_map)
    doc_gap = compute_document_gap(required_docs, uploaded_documents)

    mismatch_docs = [
        d["document"]
        for d in doc_gap["available_documents"]
        if "mismatch" in str(d.get("verification_status", "")).lower()
    ]
    if mismatch_docs:
        verification_notes.append(
            f"Document mismatch detected for: {', '.join(mismatch_docs)}. Please review or re-upload."
        )

    if doc_gap["unreadable_or_expired_documents"]:
        flagged = [d["document"] for d in doc_gap["unreadable_or_expired_documents"]]
        verification_notes.append(
            f"Manual review or re-upload needed for unreadable/expired document(s): {', '.join(flagged)}."
        )

    # Strict rule: never mark Eligible if mandatory criteria failed or mandatory information/verification is missing
    if fail_reasons:
        category = "Not Eligible"
    elif missing_info or verification_notes:
        category = "Needs More Information"
    else:
        category = "Eligible"

    if category == "Eligible":
        match_explanation = (
            f"Potentially eligible based on available profile information ({len(satisfied_conditions)} condition(s) matched). "
            "Official document verification and portal approval remain separate steps."
        )
    elif category == "Needs More Information":
        match_explanation = (
            f"Eligibility cannot yet be fully confirmed: {len(satisfied_conditions)} condition(s) matched, "
            f"while {len(missing_info) + len(verification_notes)} item(s) need completion, confirmation, or document review."
        )
    else:
        match_explanation = f"Not eligible: fails {len(fail_reasons)} mandatory requirement(s)."

    next_steps = []
    if category == "Not Eligible":
        next_steps.append("You do not meet the mandatory criteria above for this scheme.")
    else:
        if missing_info:
            next_steps.append("Complete missing profile details in My Profile: " + ", ".join(dict.fromkeys(missing_info)) + ".")
        if doc_gap["missing_documents"]:
            next_steps.append(
                "Upload missing required document(s): " + ", ".join(m["document"] for m in doc_gap["missing_documents"]) + "."
            )
        if doc_gap["unreadable_or_expired_documents"] or mismatch_docs:
            next_steps.append("Resolve unreadable, expired, or mismatched documents in Document Upload.")
        if doc_gap["requires_verification_documents"]:
            next_steps.append("Wait for official document verification by an administrator / scholarship portal.")
        if verification_notes and not missing_info and not doc_gap["missing_documents"]:
            next_steps.append("Confirm the scheme-specific condition(s) above on the provider's official portal.")
        if not next_steps:
            next_steps.append("Verify the official application deadline and submit on the provider's portal.")

    return {
        "scholarship": sch,
        "category": category,
        "match_explanation": match_explanation,
        "satisfied_conditions": list(dict.fromkeys(satisfied_conditions)),
        "reasons": list(dict.fromkeys(fail_reasons)),
        "missing_info": list(dict.fromkeys(missing_info)),
        "verification_notes": list(dict.fromkeys(verification_notes)),
        "next_steps": list(dict.fromkeys(next_steps)),
        "required_documents": doc_gap["required_documents"],
        "available_documents": doc_gap["available_documents"],
        "missing_documents": doc_gap["missing_documents"],
        "requires_verification_documents": doc_gap["requires_verification_documents"],
        "unreadable_or_expired_documents": doc_gap["unreadable_or_expired_documents"],
        "officially_verified_documents": doc_gap["officially_verified_documents"],
        "readiness_percent": doc_gap["readiness_percent"],
    }


def evaluate_scholarships_for_student(student, scholarships_df, uploaded_documents=None, scholarship_docs_map=None):
    """Evaluate all scholarships and group into Eligible, Needs More Information, and Not Eligible."""
    if scholarships_df is None:
        return {
            "eligible": [],
            "needs_more_information": [],
            "potentially_eligible": [],
            "not_eligible": [],
            "all": [],
        }

    if isinstance(scholarships_df, pd.DataFrame):
        if scholarships_df.empty:
            return {
                "eligible": [],
                "needs_more_information": [],
                "potentially_eligible": [],
                "not_eligible": [],
                "all": [],
            }
        records = scholarships_df.to_dict(orient="records")
    else:
        records = list(scholarships_df)

    needs_info_list = []
    grouped = {
        "eligible": [],
        "needs_more_information": needs_info_list,
        "potentially_eligible": needs_info_list,
        "not_eligible": [],
        "all": [],
    }
    for row in records:
        evaluation = evaluate_single_scholarship(
            student,
            row,
            uploaded_documents=uploaded_documents,
            scholarship_docs_map=scholarship_docs_map,
        )
        grouped["all"].append(evaluation)
        if evaluation["category"] == "Eligible":
            grouped["eligible"].append(evaluation)
        elif evaluation["category"] == "Needs More Information":
            needs_info_list.append(evaluation)
        else:
            grouped["not_eligible"].append(evaluation)

    return grouped


def filter_evaluations(evaluations, selected_filters):
    """Filter evaluated scholarship items by user-selected category/scope tags."""
    if not selected_filters:
        return evaluations

    active = {f.strip().lower() for f in selected_filters if f.strip()}
    filtered = []
    for item in evaluations:
        sch = item["scholarship"]
        raw_tags = str(sch.get("tags") or "")
        item_tags = {t.strip().lower() for t in raw_tags.split(",") if t.strip()}

        scope = str(sch.get("scholarship_scope") or "").strip().lower()
        if scope == "all india":
            item_tags.add("all india scholarships")
        elif scope == "state":
            item_tags.add("state scholarships")

        if _has_value(sch.get("minimum_cgpa")) or _has_value(sch.get("minimum_percentage")):
            item_tags.add("merit-based scholarships")
        if _has_value(sch.get("max_family_income") or sch.get("maximum_family_income")):
            item_tags.add("income-based scholarships")
        if _has_value(sch.get("category")) and str(sch.get("category")).lower() != "all":
            item_tags.add("category-based scholarships")
        if "b.tech" in str(sch.get("eligible_course") or sch.get("course_level") or "").lower() or "aicte" in str(sch.get("source_type") or "").lower():
            item_tags.add("technical education scholarships")

        if active & item_tags:
            filtered.append(item)

    return filtered


def format_scholarship_details(sch):
    """Build structured, verified display fields without inventing missing data."""
    def _val_or_verify(val, prefix=""):
        if not _has_value(val):
            return "Needs verification"
        return f"{prefix}{val}"

    income_val = sch.get("max_family_income") or sch.get("maximum_family_income")
    cgpa_val = sch.get("min_cgpa") or sch.get("minimum_cgpa")
    pct_val = sch.get("minimum_percentage")

    academic_parts = []
    if _has_value(cgpa_val):
        academic_parts.append(f"Minimum CGPA: {cgpa_val}")
    if _has_value(pct_val):
        academic_parts.append(f"Minimum Percentage: {pct_val}%")
    if _has_value(sch.get("education_level")) and str(sch.get("education_level")).lower() != "all":
        academic_parts.append(f"Level: {sch.get('education_level')}")
    if _has_value(sch.get("eligible_course") or sch.get("course_level")):
        academic_parts.append(f"Course: {sch.get('eligible_course') or sch.get('course_level')}")
    if _has_value(sch.get("eligible_branch")) and str(sch.get("eligible_branch")).lower() != "all":
        academic_parts.append(f"Branch: {sch.get('eligible_branch')}")
    if _has_value(sch.get("eligible_study_year")) and str(sch.get("eligible_study_year")).lower() != "all":
        academic_parts.append(f"Year: {sch.get('eligible_study_year')}")

    eligibility_parts = [
        f"Scope: {sch.get('scholarship_scope') or 'All India'}",
        f"State: {sch.get('state') or 'All'}",
        f"Category: {sch.get('category') or 'All'}",
        f"Gender: {sch.get('gender_requirement') or 'All'}",
    ]
    if _has_value(sch.get("other_conditions")):
        eligibility_parts.append(f"Other: {sch.get('other_conditions')}")

    benefits = sch.get("benefits")
    if not _has_value(benefits) and _has_value(sch.get("scholarship_amount")):
        benefits = f"₹{sch.get('scholarship_amount')}"

    return {
        "scholarship_name": sch.get("scholarship_name") or "Needs verification",
        "provider": _val_or_verify(sch.get("provider")),
        "source_type": _val_or_verify(sch.get("source_type")),
        "eligibility_criteria": " | ".join(eligibility_parts),
        "income_limit": f"₹{int(float(income_val)):,}" if _has_value(income_val) else "Needs verification",
        "academic_requirements": " | ".join(academic_parts) if academic_parts else "Needs verification",
        "benefits": _val_or_verify(benefits),
        "deadline": _val_or_verify(sch.get("deadline")),
        "official_link": _val_or_verify(sch.get("official_link")),
    }
