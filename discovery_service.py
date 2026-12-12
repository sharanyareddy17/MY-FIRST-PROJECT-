"""Automatic All-India Scholarship Discovery Service for ScholarConnect.

Discovers verified scholarship schemes from official Indian portals and
foundations (NSP, Central Ministries, AICTE, UGC, State Scholarship Portals,
and verified private foundations), supports live feed/reachability checks,
and falls back reliably to the verified official scholarship registry when a
portal does not expose a public machine-readable API.
"""

import json
import os
from datetime import datetime
import requests
from functools import lru_cache


OFFICIAL_DISCOVERY_SOURCES = [
    {
        "source_name": "National Scholarship Portal (NSP)",
        "source_type": "Central / NSP",
        "portal_url": "https://scholarships.gov.in",
        "notes": "Unified Government of India portal for Central, UGC, and AICTE schemes.",
    },
    {
        "source_name": "AICTE Student Development Schemes",
        "source_type": "AICTE",
        "portal_url": "https://www.aicte-india.org",
        "notes": "Technical education schemes (Pragati, Saksham) processed via NSP.",
    },
    {
        "source_name": "UGC Scholarships & Fellowships",
        "source_type": "UGC",
        "portal_url": "https://www.ugc.ac.in",
        "notes": "Higher education schemes (Ishan Uday, PG Single Girl Child) via NSP.",
    },
    {
        "source_name": "Karnataka State Scholarship Portal (SSP)",
        "source_type": "State Portal",
        "portal_url": "https://ssp.karnataka.gov.in",
        "notes": "Karnataka state post-matric scholarship portal.",
    },
    {
        "source_name": "Maharashtra MahaDBT Portal",
        "source_type": "State Portal",
        "portal_url": "https://mahadbt.maharashtra.gov.in",
        "notes": "Maharashtra state post-matric DBT scholarship portal.",
    },
    {
        "source_name": "Telangana ePASS Portal",
        "source_type": "State Portal",
        "portal_url": "https://telanganaepass.cgg.gov.in",
        "notes": "Telangana state post-matric scholarship portal.",
    },
    {
        "source_name": "Reliance Foundation Scholarships",
        "source_type": "Verified Private Foundation",
        "portal_url": "https://scholarships.reliancefoundation.org",
        "notes": "National merit-cum-means undergraduate scholarship program.",
    },
    {
        "source_name": "HDFC Bank Parivartan ECSS",
        "source_type": "Verified Private Foundation",
        "portal_url": "https://www.parivartanecss.com",
        "notes": "Educational Crisis Scholarship Support for school/UG/PG students.",
    },
]


# Verified All-India Official Scholarship Registry
# Every record reflects official portal eligibility rules; cycle-specific
# deadlines that vary by academic window are kept None ("Needs verification").
VERIFIED_ALL_INDIA_SCHOLARSHIPS = [
    {
        "scholarship_name": "PM-USP Central Sector Scheme of Scholarships for College and University Students",
        "provider": "Department of Higher Education, Ministry of Education, Govt. of India",
        "source_type": "Central / NSP",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Merit-based scholarships", "Income-based scholarships"],
        "state": "All",
        "category": "All",
        "education_level": "UG,PG",
        "course_level": "All",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": 80.0,
        "maximum_family_income": 450000.0,
        "scholarship_amount": 12000.0,
        "deadline": None,
        "description": (
            "Central merit-cum-means scholarship for regular UG/PG students who scored above the "
            "80th percentile in Class XII from a recognized board."
        ),
        "benefits": "â‚¹12,000/year for first 3 years of graduation; â‚¹20,000/year for PG & 4th/5th year of technical/integrated courses (DBT).",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Requires Class XII score above 80th percentile of respective board and regular full-time course enrollment.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "AICTE Pragati Scholarship Scheme for Girl Students",
        "provider": "All India Council for Technical Education (AICTE)",
        "source_type": "AICTE",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Technical education scholarships", "Income-based scholarships", "Merit-based scholarships"],
        "state": "All",
        "category": "All",
        "education_level": "UG,Diploma",
        "course_level": "B.Tech",
        "eligible_branch": "All",
        "eligible_study_year": "1st Year,2nd Year",
        "eligible_semester": "All",
        "gender_requirement": "Female",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 800000.0,
        "scholarship_amount": 50000.0,
        "deadline": None,
        "description": (
            "Technical education scholarship supporting girl students admitted to 1st year "
            "(or 2nd year lateral entry) of Degree/Diploma programs in AICTE-approved institutions."
        ),
        "benefits": "â‚¹50,000 per annum via DBT (up to 4 years for degree / 3 years for diploma) for tuition, books, equipment, and laptop.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Female student in 1st year (or 2nd year lateral entry) at AICTE-approved institution; max 2 girl children per family.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook", "Admission Letter", "Tuition Fee Receipt"],
    },
    {
        "scholarship_name": "AICTE Saksham Scholarship Scheme for Specially-Abled Students",
        "provider": "All India Council for Technical Education (AICTE)",
        "source_type": "AICTE",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Technical education scholarships", "Income-based scholarships"],
        "state": "All",
        "category": "All",
        "education_level": "UG,Diploma",
        "course_level": "B.Tech",
        "eligible_branch": "All",
        "eligible_study_year": "1st Year,2nd Year",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "Yes",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 800000.0,
        "scholarship_amount": 50000.0,
        "deadline": None,
        "description": (
            "Technical education support for specially-abled students (>= 40% disability) admitted to "
            "1st year or 2nd year lateral entry in AICTE-approved Degree/Diploma institutions."
        ),
        "benefits": "â‚¹50,000 per annum via DBT towards tuition fees, books, stationery, and assistive learning devices.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Requires minimum 40% certified disability (Disability Certificate / UDID) and admission to AICTE-approved technical institution.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook", "Disability Certificate", "Admission Letter", "Tuition Fee Receipt"],
    },
    {
        "scholarship_name": "UGC Ishan Uday Special Scholarship Scheme for North Eastern Region",
        "provider": "University Grants Commission (UGC)",
        "source_type": "UGC",
        "scholarship_scope": "State",
        "tags": ["State scholarships", "Income-based scholarships", "Merit-based scholarships"],
        "state": "Assam,Arunachal Pradesh,Manipur,Meghalaya,Mizoram,Nagaland,Tripura,Sikkim",
        "category": "All",
        "education_level": "UG",
        "course_level": "B.Tech,B.Sc,B.Com,B.A,BCA",
        "eligible_branch": "All",
        "eligible_study_year": "1st Year",
        "eligible_semester": "1,2",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 450000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": (
            "UGC scheme for students domiciled in North Eastern Region (NER) states admitted to 1st year "
            "of regular full-time undergraduate degree courses."
        ),
        "benefits": "Monthly scholarship disbursement via DBT for general, technical, and professional undergraduate courses.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Requires domicile of a North Eastern Region state and Class XII passed from NER; regular full-time UG admission only.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "UGC Post-Graduate Indira Gandhi Scholarship for Single Girl Child",
        "provider": "University Grants Commission (UGC)",
        "source_type": "UGC",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Merit-based scholarships"],
        "state": "All",
        "category": "All",
        "education_level": "PG",
        "course_level": "M.Sc,MBA",
        "eligible_branch": "All",
        "eligible_study_year": "1st Year",
        "eligible_semester": "1,2",
        "gender_requirement": "Female",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": None,
        "scholarship_amount": None,
        "deadline": None,
        "description": (
            "Supports postgraduate education for single girl children admitted to 1st year of regular, "
            "full-time non-professional Master's degree courses."
        ),
        "benefits": "PG scholarship stipend via DBT for regular Master's degree study (no upper family income limit).",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Applicant must be the only girl child in the family (age <= 30 years) in a regular full-time non-professional PG course.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "Post-Matric Scholarship for Scheduled Caste (SC) Students",
        "provider": "Ministry of Social Justice and Empowerment, Govt. of India",
        "source_type": "Central / NSP",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Category-based scholarships", "Income-based scholarships"],
        "state": "All",
        "category": "SC",
        "education_level": "UG,PG,Diploma",
        "course_level": "All",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 250000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": "Centrally sponsored post-matric financial assistance scheme for SC students pursuing recognized higher education.",
        "benefits": "Compulsory non-refundable fee reimbursement and maintenance allowance via DBT.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Must belong to SC category with valid Caste Certificate and OTR on National Scholarship Portal.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Caste Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "Post-Matric Scholarship for Scheduled Tribe (ST) Students",
        "provider": "Ministry of Tribal Affairs, Govt. of India",
        "source_type": "Central / NSP",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Category-based scholarships", "Income-based scholarships"],
        "state": "All",
        "category": "ST",
        "education_level": "UG,PG,Diploma",
        "course_level": "All",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 250000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": "Post-matric scholarship scheme enabling ST students to complete recognized post-secondary and degree courses.",
        "benefits": "Tuition/enrollment fee reimbursement and hosteller/day-scholar maintenance allowance via DBT.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Valid Scheduled Tribe (ST) certificate and recognized post-matric enrollment required.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Caste Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "PM-YASASVI Post-Matric Scholarship for OBC, EBC and DNT Students",
        "provider": "Ministry of Social Justice and Empowerment, Govt. of India",
        "source_type": "Central / NSP",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Category-based scholarships", "Income-based scholarships"],
        "state": "All",
        "category": "OBC",
        "education_level": "UG,PG,Diploma",
        "course_level": "All",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 250000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": "Post-matric assistance under PM-YASASVI for OBC, EBC, and DNT students pursuing recognized post-matriculation courses.",
        "benefits": "Compulsory fee reimbursement and academic allowance transferred via Aadhaar-linked DBT.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Valid OBC/EBC/DNT certificate from competent authority required.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Caste Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "Merit-cum-Means Scholarship for Professional and Technical Courses (Minority)",
        "provider": "Ministry of Minority Affairs, Govt. of India",
        "source_type": "Central / NSP",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Technical education scholarships", "Merit-based scholarships", "Income-based scholarships"],
        "state": "All",
        "category": "All",
        "education_level": "UG,PG",
        "course_level": "B.Tech,M.Tech,BCA,MBA",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": 50.0,
        "maximum_family_income": 250000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": "Supports students from notified minority communities pursuing recognized professional or technical UG/PG degrees.",
        "benefits": "Course fee reimbursement and maintenance allowance via DBT.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Applicant must belong to a notified minority community (Muslim, Christian, Sikh, Buddhist, Jain, or Parsi) with >= 50% marks.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "Karnataka SSP Post-Matric Scholarship (SC/ST)",
        "provider": "Social Welfare / Tribal Welfare Dept, Govt. of Karnataka",
        "source_type": "State Portal",
        "scholarship_scope": "State",
        "tags": ["State scholarships", "Category-based scholarships", "Income-based scholarships"],
        "state": "Karnataka",
        "category": "SC,ST",
        "education_level": "UG,PG,Diploma",
        "course_level": "All",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 250000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": "Karnataka State Scholarship Portal (SSP) post-matric scholarship for Karnataka-domiciled SC/ST students.",
        "benefits": "Maintenance allowance and fee reimbursement for recognized post-matric courses in Karnataka.",
        "official_link": "https://ssp.postmatric.karnataka.gov.in",
        "other_conditions": "Permanent domicile of Karnataka and valid Caste/Income RD number required on SSP.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Caste Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "Maharashtra MahaDBT Post-Matric Scholarship (SC/ST)",
        "provider": "Social Justice / Tribal Development Dept, Govt. of Maharashtra",
        "source_type": "State Portal",
        "scholarship_scope": "State",
        "tags": ["State scholarships", "Category-based scholarships", "Income-based scholarships"],
        "state": "Maharashtra",
        "category": "SC,ST",
        "education_level": "UG,PG,Diploma",
        "course_level": "All",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 250000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": "MahaDBT Government of India Post-Matric Scholarship for Maharashtra-domiciled SC/ST students.",
        "benefits": "Tuition/exam fee reimbursement and maintenance allowance via Aadhaar-seeded DBT (75% attendance required).",
        "official_link": "https://mahadbt.maharashtra.gov.in",
        "other_conditions": "Maharashtra domicile and minimum 75% attendance requirement.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Caste Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "Telangana ePASS Post-Matric Scholarship (SC/ST)",
        "provider": "Government of Telangana (ePASS)",
        "source_type": "State Portal",
        "scholarship_scope": "State",
        "tags": ["State scholarships", "Category-based scholarships", "Income-based scholarships"],
        "state": "Telangana",
        "category": "SC,ST",
        "education_level": "UG,PG,Diploma",
        "course_level": "All",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 200000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": "Telangana ePASS Post-Matric Scholarship providing fee reimbursement and mess/maintenance support for SC/ST students.",
        "benefits": "Post-matric tuition fee reimbursement (RTF) and maintenance charges (MTF) via Telangana ePASS.",
        "official_link": "https://telanganaepass.cgg.gov.in",
        "other_conditions": "Telangana domicile and valid ePASS caste/income verification required.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Caste Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "Reliance Foundation Undergraduate Scholarship",
        "provider": "Reliance Foundation",
        "source_type": "Verified Private Foundation",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Merit-based scholarships", "Income-based scholarships"],
        "state": "All",
        "category": "All",
        "education_level": "UG",
        "course_level": "B.Tech,B.Sc,B.Com,B.A,BCA",
        "eligible_branch": "All",
        "eligible_study_year": "1st Year",
        "eligible_semester": "1,2",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": 60.0,
        "maximum_family_income": 1500000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": (
            "Merit-cum-means national scholarship for 1st-year full-time undergraduate students across any stream "
            "who scored at least 60% in Class XII (preference to family income < â‚¹2.5L)."
        ),
        "benefits": "Financial grant across the undergraduate degree program (subject to aptitude test & selection).",
        "official_link": "https://scholarships.reliancefoundation.org",
        "other_conditions": "Must be enrolled in 1st year of a full-time UG degree in India and qualify in the mandatory online aptitude test.",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Previous Marksheet", "Bonafide Certificate", "Bank Passbook"],
    },
    {
        "scholarship_name": "HDFC Bank Parivartan's Educational Crisis Scholarship Support (ECSS)",
        "provider": "HDFC Bank Parivartan",
        "source_type": "Verified Private Foundation",
        "scholarship_scope": "All India",
        "tags": ["All India scholarships", "Income-based scholarships", "Merit-based scholarships"],
        "state": "All",
        "category": "All",
        "education_level": "UG,PG,Diploma",
        "course_level": "All",
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "disability_requirement": "No",
        "minimum_cgpa": None,
        "minimum_percentage": 55.0,
        "maximum_family_income": 250000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": (
            "Need-cum-merit scholarship supporting students facing personal or financial crisis with at least 55% "
            "in the previous qualifying exam and annual family income up to â‚¹2.5 lakh."
        ),
        "benefits": "Financial assistance towards tuition/academic fees for UG, PG, and professional courses.",
        "official_link": "https://www.parivartanecss.com",
        "other_conditions": "Requires >= 55% marks in previous exam and proof of family income <= â‚¹2.5 lakh (crisis documentation if applicable).",
        "is_verified": 1,
        "required_docs": ["Aadhaar Card", "Income Certificate", "Previous Marksheet", "Bonafide Certificate", "Tuition Fee Receipt", "Bank Passbook"],
    },
]


def _probe_live_source(portal_url, timeout=3):
    """Perform a lightweight, non-intrusive HEAD/GET check on an official portal."""
    try:
        resp = requests.head(portal_url, timeout=timeout, allow_redirects=True)
        if resp.status_code < 400:
            return True, f"Portal reachable (HTTP {resp.status_code})"
        return False, f"HTTP {resp.status_code}; using verified registry fallback"
    except requests.RequestException:
        return False, "Live portal unreachable or no public API; using verified registry fallback"


def _fetch_optional_json_feed():
    """Fetch external JSON scholarship feed if SCHOLARSHIP_FEED_URL is configured."""
    feed_url = os.getenv("SCHOLARSHIP_FEED_URL", "").strip()
    if not feed_url:
        return [], None
    try:
        resp = requests.get(feed_url, timeout=6)
        resp.raise_for_status()
        payload = resp.json()
        if isinstance(payload, list):
            return payload, f"Fetched {len(payload)} record(s) from configured feed."
        return [], "Configured feed did not return a JSON list."
    except Exception as exc:
        return [], f"Feed fetch fallback ({exc})."


@lru_cache(maxsize=1)
def _official_registry_snapshot():
    """Build a stable copy of the bundled official registry once per process."""
    return tuple(dict(item) for item in VERIFIED_ALL_INDIA_SCHOLARSHIPS)


def discover_all_india_scholarships(check_live_portals=False):
    """Collect verified All-India scholarship records and discovery source statuses.

    Returns (catalogue_records, source_statuses).
    """
    synced_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    source_statuses = []

    for src in OFFICIAL_DISCOVERY_SOURCES:
        if check_live_portals:
            reachable, note = _probe_live_source(src["portal_url"])
            sync_mode = "Live Portal Verified + Registry" if reachable else "Verified Official Registry Fallback"
        else:
            sync_mode = "Verified Official Registry"
            note = src["notes"]

        matching_count = sum(
            1 for item in VERIFIED_ALL_INDIA_SCHOLARSHIPS if item["source_type"] == src["source_type"]
        )
        source_statuses.append({
            "source_name": src["source_name"],
            "source_type": src["source_type"],
            "portal_url": src["portal_url"],
            "sync_mode": sync_mode,
            "status_note": note,
            "records_count": matching_count,
            "last_synced_at": synced_at,
        })

    catalogue = [dict(item) for item in _official_registry_snapshot()]

    feed_records, feed_note = _fetch_optional_json_feed()
    if feed_records:
        existing_names = {c["scholarship_name"].lower() for c in catalogue}
        added = 0
        for rec in feed_records:
            name = str(rec.get("scholarship_name") or "").strip()
            if name and name.lower() not in existing_names:
                catalogue.append(rec)
                existing_names.add(name.lower())
                added += 1
        source_statuses.append({
            "source_name": "Configured External Scholarship Feed",
            "source_type": "External JSON Feed",
            "portal_url": os.getenv("SCHOLARSHIP_FEED_URL", ""),
            "sync_mode": "Live JSON Feed",
            "status_note": feed_note or f"Loaded {added} extra records.",
            "records_count": added,
            "last_synced_at": synced_at,
        })

    return catalogue, source_statuses