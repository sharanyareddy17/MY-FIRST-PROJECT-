"""Built-in ScholarConnect Scholarship Help Desk assistant.

Provides context-aware guidance using the student's session profile,
uploaded documents, tracked applications, scholarship database records,
and ScholarConnect's existing eligibility logic. Does not call any
external generative AI API.
"""

import re
import pandas as pd

from document_analyzer import normalize_document_name
from eligibility import check_eligibility
from recommendation_engine import evaluate_scholarships_for_student


SUGGESTED_QUESTIONS = [
    "How can I apply for a scholarship?",
    "What documents are required?",
    "Am I eligible for a particular scholarship?",
    "How can I check my application status?",
    "What are the eligibility requirements?",
    "What should I do if my application is rejected?",
    "How can I find scholarships based on my academic details?",
]


DEFAULT_WELCOME_MESSAGE = (
    "Hello! I am the **ScholarConnect Help Desk Assistant**. "
    "I can help you using your saved student profile, uploaded documents, "
    "tracked applications, and scholarship records in ScholarConnect.\n\n"
    "You can type a question below or click one of the **Suggested Questions** above."
)


STANDARD_DOCUMENTS = [
    ("Aadhaar Card", "Verifies student identity and Aadhaar-DBT linkage."),
    ("Income Certificate", "Verifies annual family income against scholarship limits."),
    ("Caste Certificate", "Required when applying under reserved categories (OBC/SC/ST/EWS)."),
    ("Previous Marksheet", "Verifies your CGPA, percentage, and past academic record."),
    ("Bonafide Certificate", "Confirms current enrollment at your college or university."),
    ("Bank Passbook", "Used for Direct Benefit Transfer (DBT) scholarship disbursement."),
]


def _has_value(value):
    """Return True when a profile field has a meaningful non-placeholder value."""
    if value is None:
        return False
    text = str(value).strip()
    return bool(text) and text.lower() != "select"


def _safe_float(value, default=None):
    """Convert numeric values safely for display and comparisons."""
    if value is None or str(value).strip() == "":
        return default
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return default


def _normalize_scholarship(record):
    """Adapt scholarship record keys to match eligibility.check_eligibility()."""
    normalized = dict(record)
    if normalized.get("min_cgpa") is None and normalized.get("minimum_cgpa") is not None:
        normalized["min_cgpa"] = normalized.get("minimum_cgpa")
    if normalized.get("max_family_income") is None and normalized.get("maximum_family_income") is not None:
        normalized["max_family_income"] = normalized.get("maximum_family_income")
    if not normalized.get("eligible_course") and normalized.get("course_level"):
        normalized["eligible_course"] = normalized.get("course_level")
    return normalized


def _scholarship_records(scholarships_df):
    """Convert a DataFrame or list of scholarship rows into normalized dicts."""
    if scholarships_df is None:
        return []
    if isinstance(scholarships_df, pd.DataFrame):
        if scholarships_df.empty:
            return []
        raw_records = scholarships_df.to_dict(orient="records")
    elif isinstance(scholarships_df, list):
        raw_records = scholarships_df
    else:
        return []
    return [_normalize_scholarship(row) for row in raw_records]


def _profile_missing_eligibility_fields(student_profile):
    """Return required eligibility fields that are missing from student_profile."""
    if not student_profile:
        return ["CGPA", "Annual Family Income", "State", "Category", "Course"]

    checks = [
        ("CGPA", student_profile.get("cgpa")),
        (
            "Annual Family Income",
            student_profile.get("family_income") or student_profile.get("annual_income"),
        ),
        ("State", student_profile.get("state")),
        ("Category", student_profile.get("category")),
        ("Course", student_profile.get("course")),
    ]
    return [label for label, val in checks if not _has_value(val)]


def _format_profile_summary(student_profile):
    """Build a concise summary of the student's saved academic and profile details."""
    if not student_profile:
        return "No student profile is saved in this session yet."

    parts = []
    if _has_value(student_profile.get("full_name")):
        parts.append(f"**Name:** {student_profile['full_name']}")
    if _has_value(student_profile.get("course")):
        course_text = student_profile["course"]
        if _has_value(student_profile.get("branch")):
            course_text += f" ({student_profile['branch']})"
        parts.append(f"**Course:** {course_text}")
    if _has_value(student_profile.get("study_year")):
        parts.append(f"**Year:** {student_profile['study_year']}")
    if _has_value(student_profile.get("cgpa")):
        parts.append(f"**CGPA:** {student_profile['cgpa']}")
    if _has_value(student_profile.get("percentage")):
        parts.append(f"**Percentage:** {student_profile['percentage']}%")
    income = student_profile.get("family_income") or student_profile.get("annual_income")
    if _has_value(income):
        parts.append(f"**Family Income:** ₹{income}")
    if _has_value(student_profile.get("state")):
        parts.append(f"**State:** {student_profile['state']}")
    if _has_value(student_profile.get("category")):
        parts.append(f"**Category:** {student_profile['category']}")

    return " | ".join(parts) if parts else "Your profile has minimal details saved so far."


def _match_scholarship_in_question(question, records):
    """Find the scholarship most closely referenced in the user's question."""
    if not records:
        return None

    q_lower = question.lower()
    best_match = None
    best_score = 0

    for record in records:
        name = str(record.get("scholarship_name") or "").strip()
        provider = str(record.get("provider") or "").strip()
        if not name:
            continue

        name_lower = name.lower()
        if name_lower in q_lower:
            return record

        tokens = [
            tok for tok in re.findall(r"[a-z0-9]+", name_lower)
            if len(tok) > 2 and tok not in {"scholarship", "scheme", "yojana", "for", "and", "the"}
        ]
        if provider:
            tokens.extend(
                tok for tok in re.findall(r"[a-z0-9]+", provider.lower())
                if len(tok) > 3 and tok not in {"government", "india", "foundation", "trust"}
            )

        score = sum(1 for tok in set(tokens) if re.search(rf"\b{re.escape(tok)}\b", q_lower))
        if score > best_score and score >= 1:
            best_score = score
            best_match = record

    return best_match


def _format_scholarship_criteria(scholarship):
    """Format key eligibility criteria for a single scholarship."""
    details = []
    min_cgpa = scholarship.get("min_cgpa")
    max_income = scholarship.get("max_family_income")
    state = scholarship.get("state") or "All"
    category = scholarship.get("category") or "All"
    course = scholarship.get("eligible_course") or "All"
    deadline = scholarship.get("deadline") or "Not specified"

    details.append(f"**Provider:** {scholarship.get('provider') or 'Not specified'}")
    details.append(f"**Minimum CGPA:** {min_cgpa if min_cgpa not in (None, '') else 'Not specified'}")
    details.append(
        f"**Maximum Family Income:** ₹{max_income}" if max_income not in (None, "") else "**Maximum Family Income:** Not specified"
    )
    details.append(f"**Eligible State:** {state}")
    details.append(f"**Category:** {category}")
    details.append(f"**Eligible Course:** {course}")
    details.append(f"**Deadline:** {deadline}")

    if scholarship.get("required_documents"):
        details.append(f"**Listed Documents:** {scholarship['required_documents']}")

    return "\n".join(f"- {item}" for item in details)


def _evaluate_all_scholarships(student_profile, records):
    """Split scholarship records into eligible matches and unmatched with reasons."""
    eligible = []
    ineligible = []
    for record in records:
        result = check_eligibility(student_profile, record)
        if result["eligible"]:
            eligible.append(record)
        else:
            ineligible.append((record, result["reasons"]))
    return eligible, ineligible


def _handle_specific_scholarship(question, scholarship, student_profile):
    """Answer questions about a specific scholarship found in the database."""
    name = scholarship.get("scholarship_name", "this scholarship")
    lines = [
        f"Here are the details on file for **{name}**:",
        "",
        _format_scholarship_criteria(scholarship),
    ]

    if scholarship.get("description"):
        lines.extend(["", f"**Description:** {scholarship['description']}"])

    missing = _profile_missing_eligibility_fields(student_profile)
    if missing:
        lines.extend([
            "",
            f"To check your personal eligibility for **{name}**, please complete these fields in **My Profile**: "
            + ", ".join(missing) + ".",
        ])
    else:
        result = check_eligibility(student_profile, scholarship)
        lines.append("")
        if result["eligible"]:
            lines.append(
                f"✅ **Preliminary Eligibility Result:** Based on your saved profile "
                f"({_format_profile_summary(student_profile)}), you **appear to meet** the listed eligibility criteria for **{name}**. "
                "Please still verify the official provider guidelines before applying."
            )
        else:
            reasons_text = "\n".join(f"- {r}" for r in result["reasons"])
            lines.append(
                f"⚠️ **Preliminary Eligibility Result:** Based on your saved profile, you currently do **not** meet all listed criteria for **{name}**:\n{reasons_text}"
            )

    if any(word in question.lower() for word in ("apply", "how")):
        lines.extend([
            "",
            "**Next steps to apply:** Prepare the required documents in **Document Upload**, verify the deadline above, and submit your application on the provider's official portal.",
        ])

    return "\n".join(lines)


def _handle_apply(student_profile, records, documents):
    """Guide the student through the scholarship application workflow."""
    missing = _profile_missing_eligibility_fields(student_profile)
    doc_count = len(documents or [])

    lines = [
        "### How to Apply for a Scholarship in ScholarConnect",
        "1. **Complete Your Student Profile:** Go to **My Profile** and save your personal, academic (CGPA, percentage, course, year), and annual family income details.",
        "2. **Prepare & Upload Documents:** Open **Document Upload** to stage your supporting certificates (Income Certificate, Caste Certificate if applicable, Previous Marksheet, Bonafide Certificate, and Bank Account Proof).",
        "3. **Find Matching Schemes:** Open **Scholarship Finder** and click **Find Matching Scholarships** to see schemes matching your profile.",
        "4. **Submit on the Official Portal:** Carefully verify each scholarship's deadline and document checklist, then submit the form on the scholarship provider's official website.",
        "5. **Save Reference & Track:** Save your application reference ID and monitor updates in **My Applications**.",
    ]

    status_notes = []
    if missing:
        status_notes.append(
            f"Your profile is missing: **{', '.join(missing)}**. Completing **My Profile** first will unlock personalized eligibility matching."
        )
    else:
        status_notes.append("Your core profile details for eligibility matching are already filled in.")

    status_notes.append(f"You currently have **{doc_count}** document(s) uploaded in this session.")

    if records:
        if not missing:
            eligible, _ = _evaluate_all_scholarships(student_profile, records)
            status_notes.append(
                f"There are **{len(records)}** scholarship(s) in the database, and **{len(eligible)}** match your current profile."
            )
        else:
            status_notes.append(f"There are **{len(records)}** scholarship(s) currently listed in the database.")
    else:
        status_notes.append(
            "No scholarship schemes are currently saved in the database yet—once records are added, **Scholarship Finder** will show matching schemes automatically."
        )

    lines.extend(["", "**Your Current Readiness:**"] + [f"- {note}" for note in status_notes])
    return "\n".join(lines)


def _handle_documents(student_profile, records, documents):
    """Answer questions about required documents and show uploaded progress & verification status."""
    uploaded_by_type = {}
    for doc in (documents or []):
        if doc.get("name"):
            canonical = normalize_document_name(doc.get("name"))
            uploaded_by_type[canonical.lower()] = doc

    lines = [
        "### Required Scholarship Documents & Verification Status",
        "Core documents used across scholarships (upload or replace them on **Document Upload**):",
        "",
    ]

    for doc_name, purpose in STANDARD_DOCUMENTS:
        canonical = normalize_document_name(doc_name)
        matched = uploaded_by_type.get(canonical.lower())
        if matched:
            fname = matched.get("filename", "Uploaded")
            v_status = matched.get("verification_status", "Pending Verification")
            marker = f"✅ `{fname}` — *{v_status}*"
        else:
            marker = "⬜ Not uploaded yet"
        lines.append(f"- **{doc_name}** — {marker}: {purpose}")

    category = (student_profile or {}).get("category", "")
    if _has_value(category) and category.lower() == "general":
        lines.append(
            "\n> Note: Since your profile category is **General**, a Caste Certificate is usually not required unless applying for a specific EWS/community scheme."
        )

    scheme_docs = [
        (r.get("scholarship_name", "Scholarship"), r.get("required_documents"))
        for r in records
        if r.get("required_documents")
    ]
    if scheme_docs:
        lines.extend(["", "**Scheme-Specific Document Requirements:**"])
        for s_name, req_docs in scheme_docs[:5]:
            lines.append(f"- **{s_name}:** {req_docs}")

    return "\n".join(lines)


def _handle_application_status(applications):
    """Explain how to check application status and summarize tracked applications."""
    apps = applications or []
    lines = ["### Checking Your Scholarship Application Status"]

    if apps:
        lines.append(f"You currently have **{len(apps)}** application record(s) in this session:")
        for idx, app_item in enumerate(apps, start=1):
            if isinstance(app_item, dict):
                title = app_item.get("scholarship_name") or app_item.get("name") or f"Application {idx}"
                status = app_item.get("application_status") or app_item.get("status") or "Recorded"
                lines.append(f"- **{title}:** {status}")
            else:
                lines.append(f"- {app_item}")
    else:
        lines.append(
            "You do not have any application records saved in **My Applications** for this session yet."
        )

    lines.extend([
        "",
        "**How to check your official status:**",
        "1. Open **My Applications** in the left sidebar to review any applications tracked inside ScholarConnect.",
        "2. If you submitted your application on an external government or institutional portal (such as NSP or a state scholarship portal), log in to that official portal using your **Application ID / Reference Number** and date of birth to view live verification, institute approval, and payment status.",
        "3. Keep your bank account Aadhaar-seeded/active and watch your registered email or SMS for defect/correction alerts.",
    ])
    return "\n".join(lines)


def _handle_rejection():
    """Provide clear, actionable steps if a scholarship application is rejected."""
    return "\n".join([
        "### What to Do If Your Application Is Rejected",
        "A rejection usually happens due to a document mismatch, missed verification step, or an unmet eligibility cutoff. Follow these steps:",
        "",
        "1. **Check the Exact Rejection Reason:** Log in to the scholarship portal (or check remarks in **My Applications**) to see whether it was rejected for eligibility, incorrect details, or defective/missing documents.",
        "2. **Review & Fix Document Issues:** Ensure scans are clear, readable, and valid for the current financial/academic year—especially your **Income Certificate**, **Caste Certificate**, **Previous Marksheet**, **Bonafide Certificate**, and **Bank Account Proof** (correct account number and IFSC).",
        "3. **Check Re-submission or Grievance Options:** Some portals allow you to correct and resubmit a *defective* application before the grievance deadline. Act quickly if a correction window is open.",
        "4. **Contact Your College Coordinator:** If your institute/college rejected or held the form, speak with your institution's scholarship nodal officer to verify enrollment, attendance, and bonafide details.",
        "5. **Apply to Alternative Eligible Schemes:** Do not alter facts to force eligibility. Instead, update your details in **My Profile** and use **Scholarship Finder** to discover other scholarships you qualify for.",
    ])


def _handle_eligibility_requirements(student_profile, records):
    """Explain eligibility rules used by ScholarConnect and summarize DB criteria."""
    lines = [
        "### Scholarship Eligibility Requirements",
        "In ScholarConnect, eligibility is evaluated across five core criteria:",
        "- **Minimum CGPA:** Your current CGPA must meet or exceed the scheme's minimum CGPA.",
        "- **Maximum Family Income:** Your annual family income must be within the scheme's income ceiling (when an income limit is specified).",
        "- **State:** Some scholarships are restricted to students from a specific state, while others allow `All` states.",
        "- **Category:** Certain schemes target specific categories (e.g., General, OBC, SC, ST, EWS), while merit schemes may allow `All`.",
        "- **Course:** Some scholarships apply only to specific courses (such as B.Tech, B.Sc, etc.), while others cover `All` courses.",
        "",
        "In addition, scholarship providers commonly check enrollment/bonafide status, minimum attendance, and active bank account details.",
    ]

    if records:
        lines.extend(["", f"**Criteria Summary for Available Scholarships ({len(records)} found):**"])
        for rec in records[:5]:
            name = rec.get("scholarship_name", "Scholarship")
            min_cgpa = rec.get("min_cgpa") or "None"
            max_inc = rec.get("max_family_income") or "No limit"
            state = rec.get("state") or "All"
            cat = rec.get("category") or "All"
            course = rec.get("eligible_course") or "All"
            lines.append(
                f"- **{name}:** Min CGPA `{min_cgpa}`, Max Income `₹{max_inc}`, State `{state}`, Category `{cat}`, Course `{course}`"
            )
    else:
        lines.extend([
            "",
            "No scholarship records are currently stored in the database, so scheme-specific cutoffs will appear once scholarships are added.",
        ])

    if student_profile:
        lines.extend(["", f"**Your Profile on Record:** {_format_profile_summary(student_profile)}"])

    return "\n".join(lines)


def _handle_find_by_profile(student_profile, records, is_academic_query=False, documents=None):
    """Help the student check eligibility and document gaps from their profile."""
    missing = _profile_missing_eligibility_fields(student_profile)
    lines = []

    if is_academic_query:
        lines.append("### Finding Scholarships Based on Your Academic Details")
    else:
        lines.append("### Scholarship Eligibility & Document Readiness")

    if student_profile:
        lines.append(f"**Your Saved Profile:** {_format_profile_summary(student_profile)}")
    else:
        lines.append("You have not saved a student profile in this session yet.")

    if missing:
        lines.extend([
            "",
            f"To match scholarships accurately, please complete these required fields in **My Profile**: **{', '.join(missing)}**.",
            "Once saved, open **Scholarship Finder** to view Eligible, Potentially Eligible, and Missing Document checklists.",
        ])
        if records:
            lines.append(f"\nCurrently, **{len(records)}** scholarship(s) are available in the database.")
        return "\n".join(lines)

    if not records:
        lines.extend([
            "",
            "Your profile has all required eligibility fields (**CGPA, family income, state, category, and course**), "
            "but there are currently **0 scholarship records** in the database.",
        ])
        return "\n".join(lines)

    grouped = evaluate_scholarships_for_student(
        student_profile,
        records,
        uploaded_documents=documents or [],
    )

    eligible = grouped["eligible"]
    potentially = grouped["potentially_eligible"]
    not_eligible = grouped["not_eligible"]

    if eligible:
        lines.extend(["", f"✅ **Eligible Scholarships ({len(eligible)}):**"])
        for item in eligible[:5]:
            rec = item["scholarship"]
            lines.append(
                f"- **{rec.get('scholarship_name', 'Scholarship')}** — Document Readiness: `{item['readiness_percent']:.0f}%`"
            )

    if potentially:
        lines.extend(["", f"🟡 **Potentially Eligible Scholarships ({len(potentially)}):**"])
        for item in potentially[:5]:
            rec = item["scholarship"]
            missing_docs = [d["document"] for d in item["missing_documents"]]
            notes = "; ".join(item["verification_notes"][:2])
            detail = f"Missing docs: {', '.join(missing_docs)}" if missing_docs else notes
            lines.append(f"- **{rec.get('scholarship_name', 'Scholarship')}** — {detail}")

    if not_eligible:
        lines.extend(["", f"❌ **Not Eligible Scholarships ({len(not_eligible)}):**"])
        for item in not_eligible[:3]:
            rec = item["scholarship"]
            lines.append(f"- **{rec.get('scholarship_name', 'Scholarship')}:** {', '.join(item['reasons'])}")

    lines.extend([
        "",
        "Open **Scholarship Finder** to inspect full scholarship details, upload missing documents directly, and track applications.",
    ])
    return "\n".join(lines)


def _handle_deadlines(records):
    """List scholarship deadlines when available in the database."""
    if not records:
        return (
            "No scholarship records are currently loaded in the database, so specific deadlines are unavailable right now. "
            "Always verify closing dates directly on the scholarship provider's official portal before applying."
        )

    lines = ["### Scholarship Deadlines Currently on Record"]
    for rec in records[:8]:
        name = rec.get("scholarship_name", "Scholarship")
        deadline = rec.get("deadline") or "Not specified"
        provider = rec.get("provider") or "Not specified"
        lines.append(f"- **{name}** ({provider}): `{deadline}`")
    return "\n".join(lines)


def _detect_intent(question):
    """Classify the student's question into a supported Help Desk intent."""
    q = question.lower().strip()

    if any(word in q for word in ("reject", "rejected", "rejection", "denied", "disapproved", "failed verification")):
        return "rejection"

    if any(word in q for word in ("document", "documents", "certificate", "marksheet", "bonafide", "income proof", "caste", "bank", "upload")):
        return "documents"

    if any(phrase in q for phrase in ("application status", "check status", "track", "my application", "my applications", "status of")):
        return "status"

    if any(phrase in q for phrase in ("how can i apply", "how do i apply", "how to apply", "apply for", "application process", "steps to apply")):
        return "apply"

    if any(phrase in q for phrase in ("based on my academic", "academic details", "find scholarship", "find scholarships", "matching scholarship", "recommend", "suggest scholarship", "which scholarship")):
        return "find_by_profile"

    if any(phrase in q for phrase in ("eligibility requirement", "eligibility criteria", "what are the eligibility", "requirements", "criteria", "cutoff")):
        return "requirements"

    if any(word in q for word in ("eligible", "eligibility", "qualify", "am i")):
        return "check_eligibility"

    if any(word in q for word in ("deadline", "last date", "due date", "when")):
        return "deadlines"

    if any(phrase in q for phrase in ("my profile", "my cgpa", "my details", "profile summary")):
        return "profile_summary"

    if re.fullmatch(r"(hi|hello|hey|good morning|good afternoon|good evening)[!.\s]*", q):
        return "greeting"

    if any(phrase in q for phrase in ("thank", "thanks")):
        return "thanks"

    return "fallback"


def generate_helpdesk_response(
    question,
    student_profile=None,
    scholarships_df=None,
    documents=None,
    applications=None,
):
    """Generate a helpful, accurate response for the AI Help Desk page.

    Returns a dictionary with keys:
      - ``answer``: Markdown string to display in the chat UI.
      - ``intent``: Detected intent identifier for transparency and testing.
    """
    cleaned = (question or "").strip()
    if not cleaned:
        return {
            "intent": "empty",
            "answer": "Please enter a scholarship question or select one of the suggested questions above.",
        }

    records = _scholarship_records(scholarships_df)
    matched_scholarship = _match_scholarship_in_question(cleaned, records)
    intent = _detect_intent(cleaned)

    if matched_scholarship is not None and intent in {"check_eligibility", "requirements", "apply", "fallback", "deadlines"}:
        return {
            "intent": "specific_scholarship",
            "answer": _handle_specific_scholarship(cleaned, matched_scholarship, student_profile),
        }

    if intent == "apply":
        answer = _handle_apply(student_profile, records, documents)
    elif intent == "documents":
        answer = _handle_documents(student_profile, records, documents)
    elif intent == "status":
        answer = _handle_application_status(applications)
    elif intent == "rejection":
        answer = _handle_rejection()
    elif intent == "requirements":
        answer = _handle_eligibility_requirements(student_profile, records)
    elif intent == "find_by_profile":
        answer = _handle_find_by_profile(student_profile, records, is_academic_query=True, documents=documents)
    elif intent == "check_eligibility":
        answer = _handle_find_by_profile(student_profile, records, is_academic_query=False, documents=documents)
    elif intent == "deadlines":
        answer = _handle_deadlines(records)
    elif intent == "profile_summary":
        missing = _profile_missing_eligibility_fields(student_profile)
        answer = f"**Your Saved Profile:** {_format_profile_summary(student_profile)}"
        if missing:
            answer += f"\n\nMissing fields for eligibility matching: **{', '.join(missing)}**."
    elif intent == "greeting":
        answer = (
            "Hello! How can I assist you today? You can ask me about **applying for scholarships**, "
            "**required documents**, **eligibility requirements**, **matching scholarships for your profile**, "
            "**application status**, or **what to do if an application is rejected**."
        )
    elif intent == "thanks":
        answer = "You're welcome! Let me know if you have any other questions about scholarships, documents, or eligibility."
    else:
        answer = "\n".join([
            "I can help with questions about **ScholarConnect** and scholarship applications, such as:",
            "- How to apply for a scholarship",
            "- What documents are required (and what you have uploaded so far)",
            "- Eligibility requirements and checking if you qualify",
            "- Finding scholarships based on your academic & financial profile",
            "- How to check your application status",
            "- What to do if an application is rejected",
            "",
            "Try rephrasing your question or click one of the **Suggested Questions** above.",
        ])

    return {
        "intent": intent,
        "answer": answer,
    }
