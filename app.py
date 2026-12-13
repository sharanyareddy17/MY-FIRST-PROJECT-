import os
import re
import hmac
import hashlib
import time
from datetime import timedelta
import extra_streamlit_components as stx
from datetime import date, datetime
from zoneinfo import ZoneInfo
import streamlit as st
import mysql.connector
from mysql.connector import Error
# These modules must be in the same folder as app.py
from database import (
    ensure_schema_extensions,
    backfill_known_scholarship_deadlines,
    authenticate_student_account,
    get_student_account_by_id,
    create_student_account,
    link_student_account_to_profile,
    link_unlinked_account_by_email,
    get_database as db_get_database,
    get_all_applications_admin,
    get_all_scholarships,
    get_all_student_documents_admin,
    get_all_students,
    get_discovery_sources,
    get_scholarship_documents_map,
    get_student_applications,
    get_student_by_email,
    get_student_by_id,
    get_student_documents,
    get_not_interested_scholarship_ids,
    save_not_interested_scholarship,
    clear_not_interested_scholarship,
    get_document_file,
    get_student_matches_admin,
    get_unlinked_student_accounts_admin,
    admin_link_student_account,
    save_student_profile_record,
    sync_discovered_scholarships,
    upsert_application,
    upsert_scholarship_matches,
    upsert_student_document,
)
from document_analyzer import (
    SUPPORTED_DOCUMENT_TYPES,
    analyze_uploaded_document,
    combine_profile_with_documents,
    compare_document_with_profile,
    normalize_document_name,
)
from eligibility import check_eligibility
from help_desk import (
    DEFAULT_WELCOME_MESSAGE,
    SUGGESTED_QUESTIONS,
    generate_helpdesk_response,
)
from recommendation_engine import (
    SCHOLARSHIP_FILTERS,
    evaluate_scholarships_for_student,
    filter_evaluations,
    format_scholarship_details,
)


# --------------------------------------------------
# 1. PAGE CONFIGURATION
# --------------------------------------------------

st.set_page_config(
    page_title="ScholarConnect | Scholarship Portal",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="auto"
)


@st.cache_data(ttl=300, show_spinner=False)
def _load_scholarships_cached():
    """Reuse scholarship rows across Streamlit reruns for five minutes."""
    return get_all_scholarships()


def _parse_scholarship_deadline(value):
    """Convert a stored scholarship deadline to a date; unknown formats stay unknown."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    for fmt in (
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
    ):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _format_scholarship_amount(value):
    """Display the stored amount without inventing a value when it is missing."""
    if value in (None, ""):
        return "Not specified / varies by scheme"
    try:
        amount = float(str(value).replace(",", "").replace("₹", "").strip())
        return f"₹{amount:,.0f}" if amount.is_integer() else f"₹{amount:,.2f}"
    except (TypeError, ValueError):
        return str(value)


@st.cache_data(ttl=300, show_spinner=False)
def _load_scholarship_documents_map_cached():
    """Reuse scholarship document requirements across Streamlit reruns."""
    return get_scholarship_documents_map()


@st.cache_data(ttl=86400, show_spinner=False)
def _ensure_schema_extensions_cached():
    """Run additive schema checks once per day per server process, not per student rerun."""
    return ensure_schema_extensions()


@st.cache_data(ttl=86400, show_spinner=False)
def _backfill_known_deadlines_cached():
    """Run the small scholarship deadline backfill at most once per day."""
    return backfill_known_scholarship_deadlines()


# --------------------------------------------------
# 2. PROFESSIONAL PORTAL DESIGN
# --------------------------------------------------

st.markdown("""
<style>
/* ScholarConnect: balanced, medium-rich colors with readable text. */
:root {
  --sc-blue: #3978B8;
  --sc-purple: #7956A8;
  --sc-teal: #27877F;
  --sc-coral: #D65D70;
  --sc-amber: #D99A36;
  --sc-green: #31845C;
  --sc-ink: #263648;
  --sc-muted: #58697B;
  --sc-border: #D8E0E8;
}
#MainMenu, footer { visibility: hidden; }
header[data-testid="stHeader"] { background: transparent; }
.stApp { background: #F5F7FA !important; color: var(--sc-ink) !important; }
.stApp p, .stApp li, .stApp label, .stApp [data-testid="stMarkdownContainer"] { color: var(--sc-ink); }

/* Navigation */
section[data-testid="stSidebar"] {
  background: #E8EFF6 !important;
  border-right: 1px solid #CCD9E6 !important;
}
section[data-testid="stSidebar"] * { color: #304B65 !important; }
section[data-testid="stSidebar"] [aria-current="page"] {
  background: #D4E4F2 !important; border-radius: 8px;
}

/* Headings and welcome banner */
.main-title { color: #3978B8 !important; font-size: 30px; font-weight: 750; }
.section-heading { color: #3978B8 !important; font-size: 19px; font-weight: 750;
  padding-bottom: 8px; border-bottom: 2px solid #DCE5EE; margin-bottom: 15px; }
.subtitle, .service-caption, .metric-label { color: var(--sc-muted) !important; font-size: 13px; }
.portal-banner {
  background: linear-gradient(110deg, #3978B8 0%, #568FC2 100%) !important;
  color: #FFFFFF !important; padding: 24px 26px; border-radius: 14px;
  border-left: 6px solid #D99A36; margin: 12px 0 22px 0;
}
.portal-banner h2, .portal-banner p { color: #FFFFFF !important; }
.portal-banner h2 { margin: 0 0 7px 0; font-size: 27px; }
.portal-banner p { margin: 0; font-size: 14px; }

/* Cards */
.service-card, .metric-card, .profile-card, div[data-testid="stChatMessage"] {
  background: #FFFFFF !important; border: 1px solid var(--sc-border) !important;
  border-radius: 12px;
}
.service-card { padding: 17px 16px; min-height: 125px; margin-bottom: 10px; border-top: 4px solid var(--sc-blue) !important; }
.service-card:nth-child(4n+1) { border-top-color: var(--sc-purple) !important; }
.service-card:nth-child(4n+2) { border-top-color: var(--sc-teal) !important; }
.service-card:nth-child(4n+3) { border-top-color: var(--sc-coral) !important; }
.service-card:nth-child(4n) { border-top-color: var(--sc-amber) !important; }
.service-icon { font-size: 27px; margin-bottom: 5px; }
.service-title { color: #3978B8 !important; font-weight: 750; font-size: 16px; }
.metric-card { padding: 20px; box-shadow: 0 2px 8px rgba(40,65,90,.06); }
.metric-value { color: #3978B8 !important; font-size: 27px; font-weight: 750; }
.profile-card { padding: 22px; margin-bottom: 15px; }
.announcement { background: #FFF4DF; border: 1px solid #EED39D; border-left: 5px solid #D99A36;
  border-radius: 9px; padding: 13px 16px; color: #684B1E !important; }
.helpdesk-context-card { background: #FFFFFF !important; border: 1px solid var(--sc-border);
  border-left: 5px solid #3978B8; border-radius: 10px; padding: 12px 16px;
  margin-bottom: 14px; font-size: 13px; color: var(--sc-ink) !important; }

/* Forms and buttons */
.stTextInput label, .stSelectbox label, .stDateInput label, .stTextArea label,
div[data-testid="stCheckbox"] label { color: #40566C !important; font-weight: 650 !important; }
.stTextInput input, .stTextArea textarea {
  background: #FFFFFF !important; color: #263648 !important;
  border: 1px solid #B9C8D7 !important; border-radius: 8px !important;
}
.stSelectbox div[data-baseweb="select"] { background: #FFFFFF !important; border-radius: 8px; }
.stButton button, .stFormSubmitButton button {
  background: #3978B8 !important; color: #FFFFFF !important;
  border-radius: 8px !important; border: 1px solid #326DA8 !important;
  font-weight: 700 !important; min-height: 44px;
}
.stButton button:hover, .stFormSubmitButton button:hover { background: #2F679F !important; color: #FFFFFF !important; }
div[data-testid="stDownloadButton"] button {
  background: #31845C !important; color: #FFFFFF !important;
  border: 1px solid #286F4C !important; font-weight: 750 !important; min-height: 44px !important;
}
div[data-testid="stDownloadButton"] button:hover { background: #286F4C !important; color: #FFFFFF !important; }
div[data-testid="stFileUploader"] section {
  background: #EAF2F9 !important; border: 2px dashed #6E9CC5 !important; border-radius: 10px !important;
}
div[data-testid="stFileUploader"] section, div[data-testid="stFileUploader"] section * { color: #344B61 !important; }
.st-key-upload_doc_btn button, .st-key-replace_doc_btn button {
  background: #27877F !important; color: #FFFFFF !important;
  border: 1px solid #20756E !important; font-weight: 750 !important; min-height: 44px !important;
}
.st-key-upload_doc_btn button:hover, .st-key-replace_doc_btn button:hover { background: #206F69 !important; color: #FFFFFF !important; }

/* Login, registration and admin selector: distinct colors without overly dark fills. */
div[data-testid="stRadio"] div[role="radiogroup"] { gap: .6rem !important; }
div[data-testid="stRadio"] div[role="radiogroup"] label {
  border-radius: 10px !important; padding: .65rem .85rem !important;
  border: 1px solid #C8D5E1 !important; background: #EAF1F7 !important;
}
div[data-testid="stRadio"] div[role="radiogroup"] label p { color: #263648 !important; font-weight: 750 !important; }
div[data-testid="stRadio"] div[role="radiogroup"] label:nth-of-type(1) { background: #DCEAF7 !important; border-color: #9DBDDA !important; }
div[data-testid="stRadio"] div[role="radiogroup"] label:nth-of-type(2) { background: #EAE2F3 !important; border-color: #BDA9D4 !important; }
div[data-testid="stRadio"] div[role="radiogroup"] label:nth-of-type(3) { background: #DDEFEA !important; border-color: #9FCFC2 !important; }
div[data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked) {
  outline: 2px solid #3978B8 !important; outline-offset: 1px !important;
  box-shadow: 0 0 0 2px #FFFFFF inset !important;
}

/* Status pills */
.status-pill { display:inline-block; padding:3px 10px; border-radius:14px; font-size:12px;
  font-weight:700; margin-right:6px; line-height:1.7 !important; }
.status-eligible { background:#DDF1E5 !important; color:#236443 !important; border:1px solid #B9DEC8; }
.status-potential { background:#FFF0D2 !important; color:#795316 !important; border:1px solid #EED39D; }
.status-ineligible { background:#FBE2E6 !important; color:#9E3047 !important; border:1px solid #EDBAC4; }
.status-pending { background:#DCEAF7 !important; color:#285F91 !important; border:1px solid #B9D2E8; }
div[data-testid="stProgressBar"] { background:#DCE5EE !important; border-radius:999px !important; }
div[data-testid="stProgressBar"] > div > div { background:#3978B8 !important; border-radius:999px !important; }
div[data-testid="stAlert"] { border-radius:9px; }
.portal-footer { color:#657789 !important; text-align:center; font-size:12px; padding:25px; }

/* Honor device dark mode with a true charcoal canvas and readable light text. */
@media (prefers-color-scheme: dark) {
  .stApp { background:#202833 !important; color:#EDF2F7 !important; }
  .stApp p, .stApp li, .stApp [data-testid="stMarkdownContainer"] { color:#E1E8F0; }
  section[data-testid="stSidebar"] { background:#293747 !important; border-color:#3B4B5D !important; }
  section[data-testid="stSidebar"] * { color:#E8EFF7 !important; }
  .service-card, .metric-card, .profile-card, div[data-testid="stChatMessage"], .helpdesk-context-card {
    background:#2B3745 !important; border-color:#465568 !important; color:#EDF2F7 !important;
  }
  .service-title, .main-title, .section-heading, .metric-value { color:#8DBBE3 !important; }
  .service-caption, .subtitle, .metric-label, .portal-footer { color:#C0CCD8 !important; }
  .stTextInput label, .stSelectbox label, .stDateInput label, .stTextArea label,
  div[data-testid="stCheckbox"] label { color:#E1E8F0 !important; }
  .stTextInput input, .stTextArea textarea, .stSelectbox div[data-baseweb="select"] {
    background:#303D4B !important; color:#FFFFFF !important; border-color:#607286 !important;
  }
  div[data-testid="stFileUploader"] section { background:#303D4B !important; border-color:#7FA9D0 !important; }
  div[data-testid="stFileUploader"] section, div[data-testid="stFileUploader"] section * { color:#F0F4F8 !important; }
  div[data-testid="stRadio"] div[role="radiogroup"] label p { color:#243447 !important; }
  .status-eligible { background:#244C3A !important; color:#D9F3E3 !important; }
  .status-potential { background:#5A4522 !important; color:#FFF0C8 !important; }
  .status-ineligible { background:#5B2D39 !important; color:#FFE1E7 !important; }
  .status-pending { background:#294A68 !important; color:#E0F0FF !important; }
}
@media (max-width: 768px) {
  .block-container { padding:1rem .85rem 2rem .85rem !important; }
  [data-testid="stHorizontalBlock"] { flex-wrap:wrap !important; gap:.65rem !important; }
  [data-testid="stHorizontalBlock"] > [data-testid="column"] { flex:1 1 100% !important; width:100% !important; min-width:100% !important; }
  .main-title { font-size:23px !important; }
  .portal-banner { padding:17px !important; }
  .portal-banner h2 { font-size:21px !important; }
  .metric-card, .profile-card, .service-card { padding:13px !important; min-height:auto !important; }
  .metric-value { font-size:22px !important; }
  div[data-testid="stButton"] button, div[data-testid="stFormSubmitButton"] button,
  div[data-testid="stDownloadButton"] button { min-height:46px !important; width:100% !important; white-space:normal !important; }
  input, textarea, [data-baseweb="select"] { font-size:16px !important; }
  [data-testid="stFileUploader"] section { padding:.75rem !important; }
  [data-testid="stDataFrame"], [data-testid="stTable"] { overflow-x:auto !important; }
}
</style>
""", unsafe_allow_html=True)


# --------------------------------------------------
# 3. DATABASE CONNECTION
# --------------------------------------------------


def get_database():
    return db_get_database()


# --------------------------------------------------
# 4. SAVE STUDENT PROFILE & SESSION MANAGEMENT
# --------------------------------------------------

def save_profile(data):
    student_id = st.session_state.get("student_id")
    account_id = st.session_state.get("account_id")
    auth_email = st.session_state.get("auth_email")
    success, message, saved_id = save_student_profile_record(
        data,
        student_id=student_id,
        account_id=account_id,
        auth_email=auth_email,
    )
    if success and saved_id:
        st.session_state.student_id = int(saved_id)
        fresh_profile = get_student_by_id(saved_id)
        st.session_state.student_profile = fresh_profile or dict(data)
        st.session_state.profile_saved = True
        if auth_email and not link_student_account_to_profile(auth_email, saved_id):
            return False, "The profile was saved, but linking it to your login account failed. Please contact the portal administrator before uploading documents."
    return success, message


def _get_admin_credentials():
    """Read admin credentials from Streamlit secrets or environment variables."""
    username = os.getenv("ADMIN_USERNAME", "")
    password = os.getenv("ADMIN_PASSWORD", "")
    try:
        admin_settings = st.secrets.get("admin", {})
        username = admin_settings.get("username", username)
        password = admin_settings.get("password", password)
    except Exception:
        pass
    return str(username), str(password)


def _load_student_session(account):
    """Restore the student's permanent database identity and load saved records safely."""
    st.session_state.user_role = "student"
    st.session_state.account_id = account.get("account_id")
    st.session_state.auth_email = account["email"]
    st.session_state.profile_edit_mode = False
    st.session_state.document_download_cache = {}
    st.session_state.data_load_warning = None

    # Keep the account's linked ID even if one database read temporarily fails.
    resolved_id = account.get("student_id")
    profile = get_student_by_id(resolved_id) if resolved_id else {}

    if resolved_id and profile is None:
        st.session_state.data_load_warning = (
            "We could not load your profile from the database just now. Your saved data is safe; "
            "please refresh or try again shortly."
        )
    elif not resolved_id and account.get("account_id"):
        linked_id = link_unlinked_account_by_email(account["account_id"], account["email"])
        if linked_id:
            resolved_id = linked_id
            profile = get_student_by_id(resolved_id)
            if profile is None:
                st.session_state.data_load_warning = (
                    "Your account was found, but your saved profile could not be loaded right now. "
                    "Your data has not been deleted. Please refresh shortly."
                )

    st.session_state.student_id = int(resolved_id) if resolved_id else None

    if profile:
        st.session_state.student_profile = profile
        st.session_state.profile_saved = True
        st.session_state.finder_triggered = True
    elif profile == {}:
        # A successful query with no matching row means the account has no linked profile yet.
        st.session_state.student_profile = {}
        st.session_state.profile_saved = False
        st.session_state.finder_triggered = False
    # If profile is None (database read failed), don't overwrite any existing cached profile.

    if resolved_id:
        loaded_documents = get_student_documents(resolved_id)
        if loaded_documents is not None:
            st.session_state.documents = loaded_documents
        else:
            st.session_state.data_load_warning = (
                "Your account was restored, but documents could not be loaded from the database "
                "right now. They have not been deleted; refresh to retry."
            )
        loaded_applications = get_student_applications(resolved_id)
        if loaded_applications is not None:
            st.session_state.applications = loaded_applications
        else:
            st.session_state.applications = st.session_state.get("applications", [])
    else:
        st.session_state.documents = []
        st.session_state.applications = []

    st.session_state["pending_menu"] = "Home"


def _refresh_student_state_from_db():
    """Refresh from the database without replacing saved data with an outage's empty result."""
    if st.session_state.get("user_role") != "student":
        return
    student_id = st.session_state.get("student_id")
    if not student_id and st.session_state.get("account_id") and st.session_state.get("auth_email"):
        linked_id = link_unlinked_account_by_email(
            st.session_state["account_id"], st.session_state["auth_email"]
        )
        if linked_id:
            student_id = int(linked_id)
            st.session_state.student_id = student_id

    if not student_id:
        return

    load_warning = None
    if not st.session_state.get("profile_edit_mode"):
        fresh_profile = get_student_by_id(student_id)
        if fresh_profile:
            st.session_state.student_profile = fresh_profile
            st.session_state.profile_saved = True
        elif fresh_profile is None:
            load_warning = "Database temporarily unavailable. Your saved profile is being kept; please retry."

    fresh_documents = get_student_documents(student_id)
    if fresh_documents is not None:
        st.session_state.documents = fresh_documents
    else:
        load_warning = "Database temporarily unavailable. Your saved documents are being kept; please retry."

    fresh_applications = get_student_applications(student_id)
    if fresh_applications is not None:
        st.session_state.applications = fresh_applications
    st.session_state.data_load_warning = load_warning


def _get_document_download_bytes(doc):
    """Load a stored file only on document pages; cache it in this user's session."""
    existing = doc.get("document_data")
    if existing:
        return existing
    document_id = doc.get("document_id")
    student_id = st.session_state.get("student_id")
    if not document_id or not student_id:
        return None
    cache = st.session_state.setdefault("document_download_cache", {})
    if document_id not in cache:
        cache[document_id] = get_document_file(document_id, student_id)
    return cache.get(document_id)


def _logout():
    try:
        login_cookie_manager.delete("scholarconnect_login", key="scholarconnect_login_deleter")
    except Exception:
        pass
    for key in (
        "user_role", "account_id", "auth_email", "student_id", "student_profile",
        "profile_saved", "documents", "applications", "main_menu", "pending_menu",
        "finder_triggered", "profile_edit_mode", "matching_scholarships", "document_download_cache",
        "data_load_warning",
    ):
        st.session_state.pop(key, None)
    st.rerun()


def _compute_profile_completion(profile):
    """Compute profile completion status and list missing important fields."""
    if not profile:
        return "Not Saved", 0, ["Full Name", "Mobile", "State", "Course", "Annual Family Income", "Category"]

    required_fields = [
        ("full_name", "Full Name"),
        ("email", "Email Address"),
        ("mobile", "Phone Number"),
        ("dob", "Date of Birth"),
        ("gender", "Gender"),
        ("state", "State"),
        ("city", "City / District"),
        ("college", "College / University"),
        ("course", "Course"),
        ("branch", "Branch / Department"),
        ("study_year", "Current Year of Study"),
        ("semester", "Current Semester"),
        ("cgpa", "CGPA"),
        ("percentage", "Academic Percentage"),
        ("family_income", "Annual Family Income"),
        ("category", "Category"),
    ]
    missing_fields = []
    filled_count = 0
    for key, label in required_fields:
        val = str(profile.get(key) or "").strip()
        if val and val.lower() not in {"select", "none", "nan"}:
            filled_count += 1
        else:
            missing_fields.append(label)

    # University is optional if college is filled, occupations optional for completion
    percent = min(int(round((filled_count / len(required_fields)) * 100)), 100)
    core_missing = [
        label for key, label in [
            ("full_name", "Full Name"),
            ("mobile", "Phone Number"),
            ("state", "State"),
            ("course", "Course"),
            ("family_income", "Annual Family Income"),
            ("category", "Category"),
        ]
        if label in missing_fields
    ]
    if not missing_fields:
        status_label = "Complete"
    elif not core_missing and percent >= 75:
        status_label = "Incomplete (Optional/Academic Details Missing)"
    else:
        status_label = "Incomplete"
    return status_label, percent, missing_fields


def _build_student_status_summary(profile, documents, applications, grouped_eval=None):
    """Build honest, DB-backed status summary across profile, documents, eligibility, and applications."""
    profile_status, completion_pct, missing_profile_fields = _compute_profile_completion(profile)

    docs = documents or []
    doc_count = len(docs)
    doc_submission_status = f"{doc_count} Document(s) Submitted" if doc_count > 0 else "No Documents Submitted"

    recognized_count = 0
    unreadable_count = 0
    mismatch_count = 0
    verified_count = 0
    awaiting_review_count = 0

    for doc in docs:
        comp = compare_document_with_profile(doc, profile)
        v_status = str(doc.get("verification_status") or "").strip()
        v_lower = v_status.lower()
        if comp["recognition_status"] == "Recognized":
            recognized_count += 1
        else:
            unreadable_count += 1
        if comp["mismatches"] or "mismatch" in v_lower:
            mismatch_count += 1
        if v_lower == "verified":
            verified_count += 1
        else:
            awaiting_review_count += 1

    if doc_count == 0:
        recognition_status = "No documents analyzed yet"
        review_status = "Not Submitted"
    else:
        rec_parts = [f"{recognized_count} Recognized"]
        if unreadable_count:
            rec_parts.append(f"{unreadable_count} Could Not Read")
        if mismatch_count:
            rec_parts.append(f"{mismatch_count} Mismatch")
        recognition_status = ", ".join(rec_parts)

        if verified_count == doc_count:
            review_status = "All Documents Recognized"
        elif verified_count > 0:
            review_status = "Some Documents Need a Check"
        elif mismatch_count > 0 or unreadable_count > 0:
            review_status = "Action Required (Mismatch / Unreadable)"
        else:
            review_status = "Documents Uploaded"

    if grouped_eval and profile:
        elig_n = len(grouped_eval.get("eligible", []))
        need_n = len(grouped_eval.get("needs_more_information", []))
        not_n = len(grouped_eval.get("not_eligible", []))
        eligibility_status = f"{elig_n} Eligible | {need_n} Needs Info | {not_n} Not Eligible"
    elif profile:
        eligibility_status = "Ready for evaluation"
    else:
        eligibility_status = "Save profile to evaluate"

    apps = applications or []
    if apps:
        submitted_count = sum(
            1 for a in apps if str(a.get("application_status") or "").lower() in {"submitted", "under review", "approved"}
        )
        approved_count = sum(
            1 for a in apps if str(a.get("application_status") or "").lower() == "approved"
        )
        if approved_count:
            app_status = f"{len(apps)} Tracked ({approved_count} Approved)"
        elif submitted_count:
            app_status = f"{len(apps)} Tracked ({submitted_count} Submitted/In Review)"
        else:
            app_status = f"{len(apps)} Tracked (Draft / Interested)"
    else:
        app_status = "No applications tracked yet"

    return {
        "profile_status": profile_status,
        "completion_pct": completion_pct,
        "missing_profile_fields": missing_profile_fields,
        "doc_submission_status": doc_submission_status,
        "recognition_status": recognition_status,
        "review_status": review_status,
        "eligibility_status": eligibility_status,
        "application_status": app_status,
        "verified_count": verified_count,
        "doc_count": doc_count,
    }


def _render_student_status_panel(status_summary):
    """Render clear, honest status indicators on Dashboard and My Profile."""
    st.markdown('<div class="section-heading">📊 Current Student Status</div>', unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    with c1:
        p_label = status_summary["profile_status"]
        p_cls = "status-eligible" if p_label == "Complete" else ("status-potential" if "Incomplete" in p_label else "status-ineligible")
        st.markdown(
            f'<div class="profile-card"><b>Profile Status</b><br>'
            f'<span class="status-pill {p_cls}">{p_label} ({status_summary["completion_pct"]}%)</span></div>',
            unsafe_allow_html=True,
        )
    with c2:
        r_label = status_summary["review_status"]
        if r_label.startswith("Verified"):
            r_cls = "status-eligible"
        elif "Action Required" in r_label:
            r_cls = "status-ineligible"
        else:
            r_cls = "status-potential" if status_summary["doc_count"] > 0 else "status-pending"
        st.markdown(
            f'<div class="profile-card"><b>Documents</b><br>'
            f'<span class="status-pill status-pending">{status_summary["doc_submission_status"]}</span><br>'
            f'<small>OCR: {status_summary["recognition_status"]}</small><br>'
            f'<span class="status-pill {r_cls}">{r_label}</span></div>',
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            f'<div class="profile-card"><b>Eligibility & Applications</b><br>'
            f'<span class="status-pill status-pending">{status_summary["eligibility_status"]}</span><br>'
            f'<small>Applications: {status_summary["application_status"]}</small></div>',
            unsafe_allow_html=True,
        )


# --------------------------------------------------
# PERSISTENT STUDENT LOGIN (signed 30-day browser cookie)
# --------------------------------------------------
def _auth_cookie_secret():
    """Read the signing secret from Streamlit secrets or environment."""
    secret = os.getenv("AUTH_COOKIE_SECRET", "")
    try:
        auth_settings = st.secrets.get("auth", {})
        secret = auth_settings.get("cookie_secret", secret)
    except Exception:
        pass
    return str(secret).strip()


def _make_login_cookie(account_id):
    secret = _auth_cookie_secret()
    if not secret:
        return None
    expires = int(time.time()) + 30 * 24 * 60 * 60
    payload = f"{int(account_id)}.{expires}"
    signature = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def _read_login_cookie(value):
    secret = _auth_cookie_secret()
    if not secret or not value:
        return None
    try:
        account_id_text, expires_text, supplied_sig = str(value).split(".", 2)
        payload = f"{int(account_id_text)}.{int(expires_text)}"
        expected_sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_sig, supplied_sig) or int(expires_text) < int(time.time()):
            return None
        return int(account_id_text)
    except (ValueError, TypeError):
        return None


def _restore_student_login(cookie_manager):
    """Restore a student session after refresh using a signed, expiring cookie."""
    if st.session_state.get("user_role"):
        return
    try:
        account_id = _read_login_cookie(cookie_manager.get("scholarconnect_login"))
        if account_id:
            account = get_student_account_by_id(account_id)
            if account:
                _load_student_session(account)
    except Exception:
        # If cookies are unavailable or invalid, safely show the login screen.
        return


def _persist_student_login(cookie_manager, account_id):
    token = _make_login_cookie(account_id)
    if token:
        cookie_manager.set(
            "scholarconnect_login", token,
            expires_at=datetime.now() + timedelta(days=30),
            key="scholarconnect_login_setter",
        )


# --------------------------------------------------
# 5. SESSION STATE & INITIALIZATION
# --------------------------------------------------

if "db_initialized" not in st.session_state:
    schema_ok, schema_message = _ensure_schema_extensions_cached()
    deadline_ok, deadline_message = _backfill_known_deadlines_cached()
    _load_scholarships_cached.clear()
    st.session_state.db_initialized = True
    st.session_state.schema_message = schema_message
    st.session_state.deadline_message = deadline_message

if "finder_triggered" not in st.session_state:
    st.session_state.finder_triggered = False

if "student_id" not in st.session_state:
    st.session_state.student_id = None

if "student_profile" not in st.session_state:
    st.session_state.student_profile = {}

if "profile_saved" not in st.session_state:
    st.session_state.profile_saved = False

if "documents" not in st.session_state:
    st.session_state.documents = []

if "document_download_cache" not in st.session_state:
    st.session_state.document_download_cache = {}

if "applications" not in st.session_state:
    st.session_state.applications = []

if "helpdesk_messages" not in st.session_state:
    st.session_state.helpdesk_messages = [
        {"role": "assistant", "content": DEFAULT_WELCOME_MESSAGE}
    ]


def _sync_session_document(doc_record, file_bytes=None):
    """Persist the original file in TiDB, then keep only lightweight metadata in session."""
    if not st.session_state.get("student_id") or not st.session_state.get("profile_saved"):
        return False, "Save your student profile before uploading documents."

    if file_bytes is None:
        file_bytes = doc_record.get("document_data")
    if not file_bytes:
        return False, "The selected file is empty or could not be read. Please choose it again."

    # Pass the original bytes explicitly to the database layer.
    doc_record["document_data"] = bytes(file_bytes)
    target_type = normalize_document_name(doc_record.get("name"))
    doc_record["name"] = target_type

    current_status = str(doc_record.get("verification_status") or "").strip()
    has_recognition = bool(doc_record.get("detected_type") or doc_record.get("extracted_text") or doc_record.get("extracted_data"))
    if not current_status or "awaiting review" in current_status.lower() or "awaiting verification" in current_status.lower() or current_status.lower() in {"verification needed", "pending verification", "needs verification"}:
        doc_record["verification_status"] = "Recognized & Saved" if has_recognition else "Needs Review – Could Not Read"

    replaced = any(
        normalize_document_name(existing.get("name")) == target_type
        for existing in st.session_state.documents
    )
    doc_record["upload_status"] = "Replaced" if replaced else "Uploaded"

    saved, message, document_id = upsert_student_document(
        st.session_state.student_id, doc_record
    )
    if not saved:
        return False, message

    # Do not retain large file bytes in Streamlit session state; fetch them only on download.
    doc_record.pop("document_data", None)
    doc_record["document_id"] = document_id
    refreshed_documents = get_student_documents(st.session_state.student_id)
    if refreshed_documents is not None:
        st.session_state.documents = refreshed_documents
    else:
        st.session_state.documents = [
            d for d in st.session_state.documents
            if normalize_document_name(d.get("name")) != target_type
        ] + [doc_record]
    st.session_state.document_download_cache = {}
    return True, message


# --------------------------------------------------
# 6. LOGIN / AUTHENTICATION GATE
# --------------------------------------------------

login_cookie_manager = stx.CookieManager(key="scholarconnect_cookie_manager")
_restore_student_login(login_cookie_manager)

if not st.session_state.get("user_role"):
    st.markdown(
        "<div style='text-align:center;padding:25px 0 8px 0;'>"
        "<div style='font-size:48px;'>🎓</div>"
        "<h1 style='color:#477FAE;margin-bottom:4px;'>ScholarConnect</h1>"
        "<p style='color:#64748B;'>Scholarship Assistance Portal</p></div>",
        unsafe_allow_html=True,
    )
    login_choice = st.radio(
        "Choose how you want to continue",
        ["Student Login", "Student Registration", "Admin Login"],
        horizontal=True,
        key="login_choice",
    )
    left, center, right = st.columns([1, 1.35, 1])
    with center:
        if login_choice == "Student Login":
            st.subheader("Student Login")
            with st.form("student_login_form"):
                login_email = st.text_input("Registered email", key="login_email")
                login_password = st.text_input("Password", type="password", key="login_password")
                remember_login = st.checkbox("Keep me signed in on this device for 30 days", value=True, key="remember_student_login")
                login_submit = st.form_submit_button("Login", use_container_width=True, type="primary")
            if login_submit:
                account = authenticate_student_account(login_email, login_password)
                if account:
                    _load_student_session(account)
                    if remember_login:
                        _persist_student_login(login_cookie_manager, account["account_id"])
                    st.rerun()
                else:
                    st.error("Invalid email or password. If you are new, create a student account first.")
        elif login_choice == "Student Registration":
            st.subheader("Create Student Account")
            st.caption("Use the email address associated with your student profile, if you already have one.")
            with st.form("student_registration_form"):
                register_email = st.text_input("Email address", key="register_email")
                register_password = st.text_input("Create password", type="password", key="register_password")
                confirm_password = st.text_input("Confirm password", type="password", key="confirm_password")
                register_submit = st.form_submit_button("Create Account", use_container_width=True, type="primary")
            if register_submit:
                if register_password != confirm_password:
                    st.error("The passwords do not match.")
                elif len(register_password) < 10:
                    st.error("Use a password with at least 10 characters.")
                elif not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", register_email.strip()):
                    st.error("Enter a valid email address.")
                else:
                    ok, message, linked_student_id = create_student_account(register_email, register_password)
                    if ok:
                        st.success(message + " Select Student Login to continue.")
                    else:
                        st.error(message)
        else:
            st.subheader("Administrator Login")
            with st.form("admin_login_form"):
                admin_username = st.text_input("Admin username", key="admin_username")
                admin_password = st.text_input("Admin password", type="password", key="admin_password")
                admin_submit = st.form_submit_button("Admin Login", use_container_width=True, type="primary")
            if admin_submit:
                expected_user, expected_password = _get_admin_credentials()
                import hmac
                if not expected_user or not expected_password:
                    st.error("Admin credentials are not configured. Set [admin] username/password in .streamlit/secrets.toml or ADMIN_USERNAME / ADMIN_PASSWORD environment variables.")
                elif hmac.compare_digest(admin_username, expected_user) and hmac.compare_digest(admin_password, expected_password):
                    st.session_state.user_role = "admin"
                    st.session_state.auth_email = None
                    st.session_state["pending_menu"] = "Admin Dashboard"
                    st.rerun()
                else:
                    st.error("Incorrect administrator username or password.")
    st.stop()


# Show retrieval problems as temporary connection issues, never as deleted student data.
if st.session_state.get("data_load_warning"):
    st.warning(st.session_state["data_load_warning"])
    if st.button("Retry loading my saved information", key="retry_saved_student_data"):
        _refresh_student_state_from_db()
        st.rerun()

# --------------------------------------------------
# 7. SIDEBAR NAVIGATION
# --------------------------------------------------

menu_options = [
    "Home",
    "My Profile",
    "Document Upload",
    "Scholarship Finder",
    "My Applications",
    "AI Help Desk",
]
if st.session_state.get("user_role") == "admin":
    menu_options.append("Admin Dashboard")
menu_icons = {
    "Home": "⌂",
    "My Profile": "👤",
    "Document Upload": "📁",
    "Scholarship Finder": "🔎",
    "My Applications": "📋",
    "AI Help Desk": "🤖",
    "Admin Dashboard": "🏛️"
}

def go_to_page(page):
    """Queue navigation via pending_menu so main_menu is updated before st.radio instantiates."""
    if page in menu_options:
        st.session_state["pending_menu"] = page


with st.sidebar:

    st.markdown("""
    <div style="text-align:center; padding:18px 5px 13px 5px;">
        <div style="font-size:40px;">🎓</div>
        <h2 style="margin:2px 0 0 0; color:white;">ScholarConnect</h2>
        <p style="font-size:12px; color:#DCE8F5; margin-top:5px;">Scholarship Assistance Portal</p>
        <div style="display:inline-block; padding:4px 10px; border:1px solid #7895B2; border-radius:20px; font-size:10px; color:#F4D7A0;">STUDENT SERVICES</div>
    </div>
    """, unsafe_allow_html=True)

    st.divider()
    st.markdown("<div style='font-size:11px; letter-spacing:1px; color:#C9D8E7; font-weight:700;'>PORTAL NAVIGATION</div>", unsafe_allow_html=True)

    pending_page = st.session_state.pop("pending_menu", None)
    if pending_page in menu_options:
        st.session_state["main_menu"] = pending_page
    elif st.session_state.get("main_menu") not in menu_options:
        st.session_state["main_menu"] = "Admin Dashboard" if st.session_state.get("user_role") == "admin" else "Home"

    menu = st.radio(
        "MAIN MENU",
        menu_options,
        format_func=lambda item: f"{menu_icons[item]}   {item}",
        key="main_menu",
        label_visibility="collapsed"
    )

    st.caption("Signed in as: " + ("Administrator" if st.session_state.get("user_role") == "admin" else st.session_state.get("auth_email", "Student")))
    if st.button("Log out", key="portal_logout", use_container_width=True):
        _logout()

    st.divider()
    st.markdown("""
    <div style="font-size:12px; text-align:center; color:#DCE8F5; line-height:1.7;">
        Need assistance?<br><b style="color:#F4D7A0;">ScholarConnect Help Desk</b><br>
        Helping students access opportunities.
    </div>
    """, unsafe_allow_html=True)

# Consistent in-page navigation for mobile users (Streamlit's sidebar may be collapsed).
if menu != "Home":
    st.button("← Back to Dashboard", key="mobile_back_to_dashboard", on_click=go_to_page, args=("Home",))


# 7. HOME DASHBOARD
# --------------------------------------------------

if menu == "Home":

    profile = st.session_state.student_profile or {}
    saved_name = (profile.get("full_name") or "").strip()
    banner_heading = f"Welcome back, {saved_name}" if saved_name else "Welcome to ScholarConnect"

    st.markdown(f"""
    <div class="portal-banner">
        <h2>{banner_heading}</h2>
        <p>Your one-stop portal to manage your student profile, verify documents, check scholarship eligibility, and track applications.</p>
    </div>
    """, unsafe_allow_html=True)

    home_scholarships_df = _load_scholarships_cached()
    total_sch_count = len(home_scholarships_df) if home_scholarships_df is not None else 0
    sch_docs_map = _load_scholarship_documents_map_cached()
    if profile and total_sch_count > 0:
        home_grouped = evaluate_scholarships_for_student(
            profile,
            home_scholarships_df,
            uploaded_documents=st.session_state.documents,
            scholarship_docs_map=sch_docs_map,
        )
        eligible_count = len(home_grouped["eligible"])
        needs_info_count = len(home_grouped["needs_more_information"])
        not_eligible_count = len(home_grouped["not_eligible"])
    else:
        home_grouped = None
        eligible_count = "—"
        needs_info_count = "—"
        not_eligible_count = "—"

    status_summary = _build_student_status_summary(
        profile,
        st.session_state.documents,
        st.session_state.applications,
        grouped_eval=home_grouped,
    )
    _render_student_status_panel(status_summary)
    st.write("")

    st.markdown('<div class="section-heading">Portal Services & Quick Access</div>', unsafe_allow_html=True)

    service_cols = st.columns(3)
    services = [
        ("👤", "My Profile", "View or edit your saved personal, academic, and financial profile.", "My Profile"),
        ("📁", "Document Upload & Analysis", "Upload certificates, inspect OCR analysis, and check review status.", "Document Upload"),
        ("🔎", "Scholarship Finder", "View scholarships you are eligible for or need more info for.", "Scholarship Finder"),
        ("📋", "My Applications", "Track submitted applications and their current statuses.", "My Applications"),
        ("🤖", "AI Help Desk", "Get guidance using your profile, documents, and applications.", "AI Help Desk"),
    ]

    for index, (symbol, title, caption, target) in enumerate(services):
        with service_cols[index % 3]:
            st.markdown(f"""<div class="service-card">
                <div class="service-icon">{symbol}</div>
                <div class="service-title">{title}</div>
                <div class="service-caption">{caption}</div>
            </div>""", unsafe_allow_html=True)
            st.button("Open " + title, key="home_" + str(index), use_container_width=True, on_click=go_to_page, args=(target,))

    st.write("")
    completion = status_summary["completion_pct"]

    left, right = st.columns([1.25, 1])
    with left:
        st.markdown('<div class="section-heading">Your Profile Progress</div>', unsafe_allow_html=True)
        st.progress(completion)
        st.write(f"Profile status: **{status_summary['profile_status']}** (**{completion}%**)")
        if status_summary["missing_profile_fields"]:
            st.info(
                "Missing profile fields: " + ", ".join(status_summary["missing_profile_fields"])
            )
    with right:
        st.markdown('<div class="section-heading">Important Information</div>', unsafe_allow_html=True)
        st.markdown("""<div class="announcement">
            <b>📢 Document Information</b><br>
            OCR extracts readable information from uploaded documents. Administrators can view documents, but their approval is not required.
        </div>""", unsafe_allow_html=True)

    st.markdown('<div class="section-heading">Your Overview</div>', unsafe_allow_html=True)

    col1, col2, col3, col4 = st.columns(4)
    metrics = [
        ("🎓", "Scholarships", str(total_sch_count)),
        ("✅", "Eligible (Prelim.)", str(eligible_count)),
        ("🟡", "Needs More Info", str(needs_info_count)),
        ("📄", "Documents / Apps", f"{len(st.session_state.documents)} / {len(st.session_state.applications)}"),
    ]
    for col, (icon, label, value) in zip([col1, col2, col3, col4], metrics):
        with col:
            st.markdown(f"""<div class="metric-card">
                <div style="font-size:23px;">{icon}</div>
                <div class="metric-value">{value}</div>
                <div class="metric-label">{label}</div>
            </div>""", unsafe_allow_html=True)

    if home_grouped is not None:
        st.write("")
        dash_left, dash_right = st.columns(2)
        with dash_left:
            st.markdown('<div class="section-heading">Scholarship Eligibility Summary</div>', unsafe_allow_html=True)
            if home_grouped["eligible"]:
                st.success("**Potentially Eligible (based on saved profile):**")
                for item in home_grouped["eligible"][:4]:
                    sch = item["scholarship"]
                    st.write(f"- ✅ **{sch.get('scholarship_name')}** (Doc readiness: {item['readiness_percent']:.0f}%)")
            else:
                st.info("No scholarships currently fall under Eligible without additional info.")
            if home_grouped["needs_more_information"]:
                st.warning(f"**Needs More Information ({len(home_grouped['needs_more_information'])}):**")
                for item in home_grouped["needs_more_information"][:3]:
                    sch = item["scholarship"]
                    note = (item.get("missing_info") or item.get("verification_notes") or ["Additional details needed"])[0]
                    st.write(f"- 🟡 **{sch.get('scholarship_name')}** — {note}")
            st.button("View Full Eligibility Breakdown", key="home_view_finder", on_click=go_to_page, args=("Scholarship Finder",))

        with dash_right:
            st.markdown('<div class="section-heading">My Applications & Document Review</div>', unsafe_allow_html=True)
            if st.session_state.applications:
                for app_row in st.session_state.applications[:5]:
                    st.write(
                        f"- 📋 **{app_row.get('scholarship_name', 'Scholarship')}** — "
                        f"Status: **{app_row.get('application_status', 'Interested')}**"
                    )
            else:
                st.info("No scholarship applications tracked yet. Use Scholarship Finder to track schemes.")

            if st.session_state.documents:
                st.markdown("**Document Review Status:**")
                for doc in st.session_state.documents[:5]:
                    st.write(f"- 📄 **{doc.get('name')}** (`{doc.get('filename')}`): *{doc.get('verification_status')}*")
            else:
                st.info("No documents uploaded yet.")


elif menu == "AI Help Desk":

    st.markdown('<div class="main-title">🤖 AI Scholarship Help Desk</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="subtitle">Ask questions about applications, required documents, eligibility, application status, or matching scholarships.</div>',
        unsafe_allow_html=True
    )
    st.write("")

    st.info(
        "Built-in ScholarConnect Assistant: Answers are generated locally using your saved student profile, "
        "uploaded documents, tracked applications, and scholarship database records. No external generative AI API is connected."
    )

    scholarships_df = _load_scholarships_cached()
    scholarship_count = len(scholarships_df) if scholarships_df is not None else 0
    profile = st.session_state.student_profile
    profile_status = "Saved" if profile else "Not saved yet"

    ctx_col, clear_col = st.columns([4, 1])
    with ctx_col:
        st.markdown(
            f"""<div class="helpdesk-context-card">
                <b>Live Context Used by Assistant:</b>
                Profile: <b>{profile_status}</b> &nbsp;|&nbsp;
                Documents Uploaded: <b>{len(st.session_state.documents)}</b> &nbsp;|&nbsp;
                Tracked Applications: <b>{len(st.session_state.applications)}</b> &nbsp;|&nbsp;
                Scholarships in Database: <b>{scholarship_count}</b>
            </div>""",
            unsafe_allow_html=True,
        )
    with clear_col:
        if st.button("🗑️ Clear Chat", key="clear_helpdesk_chat", use_container_width=True):
            st.session_state.helpdesk_messages = [
                {"role": "assistant", "content": DEFAULT_WELCOME_MESSAGE}
            ]
            st.rerun()

    st.markdown('<div class="section-heading">Suggested Questions</div>', unsafe_allow_html=True)
    selected_prompt = None
    prompt_cols = st.columns(2)
    for idx, question_text in enumerate(SUGGESTED_QUESTIONS):
        with prompt_cols[idx % 2]:
            if st.button(question_text, key=f"helpdesk_suggested_{idx}", use_container_width=True):
                selected_prompt = question_text

    st.write("")
    st.markdown('<div class="section-heading">Conversation</div>', unsafe_allow_html=True)

    for message in st.session_state.helpdesk_messages:
        role = message.get("role", "assistant")
        with st.chat_message(role):
            st.markdown(message.get("content", ""))

    typed_prompt = st.chat_input("Type your scholarship question here...")
    active_question = selected_prompt or typed_prompt

    if active_question:
        st.session_state.helpdesk_messages.append({
            "role": "user",
            "content": active_question,
        })
        reply = generate_helpdesk_response(
            active_question,
            student_profile=st.session_state.student_profile,
            scholarships_df=scholarships_df,
            documents=st.session_state.documents,
            applications=st.session_state.applications,
        )
        st.session_state.helpdesk_messages.append({
            "role": "assistant",
            "content": reply["answer"],
        })
        st.rerun()


# 8. STUDENT PROFILE PAGE
# --------------------------------------------------

elif menu == "My Profile":

    st.markdown(
        '<div class="main-title">My Student Profile</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        '<div class="subtitle">View and manage your saved personal, academic, and financial information.</div>',
        unsafe_allow_html=True
    )

    st.write("")

    saved = st.session_state.student_profile or {}
    profile_sch_df = _load_scholarships_cached()
    profile_grouped = (
        evaluate_scholarships_for_student(
            saved,
            profile_sch_df,
            uploaded_documents=st.session_state.documents,
            scholarship_docs_map=_load_scholarship_documents_map_cached(),
        )
        if saved and profile_sch_df is not None and not profile_sch_df.empty
        else None
    )
    _render_student_status_panel(
        _build_student_status_summary(
            saved,
            st.session_state.documents,
            st.session_state.applications,
            grouped_eval=profile_grouped,
        )
    )
    st.write("")

    if st.session_state.get("student_id") is None or not st.session_state.get("profile_saved"):
        st.info("Your login is active. Complete and save your student profile below to link it to this account.")

    def _display_val(val, prefix=""):
        text = str(val or "").strip()
        if not text or text.lower() in {"select", "none", "nan"}:
            return "Not provided"
        return f"{prefix}{text}"

    if st.session_state.get("profile_saved") and saved and not st.session_state.get("profile_edit_mode", False):
        profile = saved
        left, right = st.columns(2)
        with left:
            st.markdown('<div class="section-heading">👤 Personal & Location Information</div>', unsafe_allow_html=True)
            st.write(f"**Full Name:** {_display_val(profile.get('full_name'))}")
            st.write(f"**Email Address:** {_display_val(profile.get('email') or st.session_state.get('auth_email'))}")
            st.write(f"**Phone Number:** {_display_val(profile.get('mobile'))}")
            st.write(f"**Date of Birth:** {_display_val(profile.get('dob'))}")
            st.write(f"**Gender:** {_display_val(profile.get('gender'))}")
            st.write(f"**State:** {_display_val(profile.get('state'))}")
            st.write(f"**City / District:** {_display_val(profile.get('city'))}")
            st.write(f"**Disability Status (>= 40% PwD):** {_display_val(profile.get('disability_status'))}")
        with right:
            st.markdown('<div class="section-heading">🎓 Academic & Financial Information</div>', unsafe_allow_html=True)
            st.write(f"**College / Institution:** {_display_val(profile.get('college'))}")
            st.write(f"**University:** {_display_val(profile.get('university'))}")
            st.write(f"**Course:** {_display_val(profile.get('course'))}")
            st.write(f"**Branch / Department:** {_display_val(profile.get('branch'))}")
            st.write(f"**Current Year of Study:** {_display_val(profile.get('study_year'))}")
            st.write(f"**Current Semester:** {_display_val(profile.get('semester'))}")
            st.write(f"**Current CGPA:** {_display_val(profile.get('cgpa'))}")
            st.write(f"**Previous Academic Percentage:** {_display_val(profile.get('percentage'))}{'%' if _display_val(profile.get('percentage')) != 'Not provided' else ''}")
            st.write(f"**Annual Family Income:** {_display_val(profile.get('family_income'), prefix='₹')}")
            st.write(f"**Category:** {_display_val(profile.get('category'))}")
            st.write(f"**Father / Guardian Occupation:** {_display_val(profile.get('father_occupation'))}")
            st.write(f"**Mother's Occupation:** {_display_val(profile.get('mother_occupation'))}")

        st.caption(f"Linked Student ID: #{st.session_state.get('student_id')} | Persisted in MySQL")
        btn_col1, btn_col2 = st.columns([1, 3])
        with btn_col1:
            if st.button("✏️ Edit Profile", key="edit_student_profile", type="primary", use_container_width=True):
                st.session_state.profile_edit_mode = True
                st.rerun()
        with btn_col2:
            st.button("📁 Go to Document Upload & Analysis", key="profile_to_docs", on_click=go_to_page, args=("Document Upload",))
    else:
        is_editing = bool(st.session_state.get("profile_edit_mode") and st.session_state.get("profile_saved"))
        if is_editing:
            if st.button("Cancel Editing", key="cancel_profile_edit"):
                st.session_state.profile_edit_mode = False
                st.rerun()

        def _options_with_saved(base_options, saved_value):
            opts = list(base_options)
            val = str(saved_value or "").strip()
            if val and val not in opts:
                opts.append(val)
            return opts

        with st.form("student_profile_form"):

            st.markdown(
                '<div class="section-heading">👤 Personal Information</div>',
                unsafe_allow_html=True
            )

            c1, c2 = st.columns(2)

            with c1:

                full_name = st.text_input(
                    "Full Name *",
                    value=saved.get("full_name", ""),
                    placeholder="Enter your full name"
                )

                dob = st.text_input(
                    "Date of Birth",
                    value=saved.get("dob", ""),
                    placeholder="YYYY-MM-DD or DD/MM/YYYY"
                )

                email = st.text_input(
                    "Email Address *",
                    value=st.session_state.get("auth_email") or saved.get("email", ""),
                    disabled=True,
                    help="Your profile email is fixed to the email used for your student login."
                )

            with c2:

                mobile = st.text_input(
                    "Phone Number *",
                    value=saved.get("mobile", ""),
                    placeholder="Enter 10-digit mobile number"
                )

                gender_options = _options_with_saved(["Select", "Female", "Male", "Other"], saved.get("gender"))

                gender = st.selectbox(
                    "Gender",
                    gender_options,
                    index=gender_options.index(
                        saved.get("gender", "Select")
                    ) if saved.get("gender", "Select") in gender_options else 0
                )

                state_options = _options_with_saved([
                    "Select", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar",
                    "Chhattisgarh", "Delhi", "Goa", "Gujarat", "Haryana",
                    "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka",
                    "Kerala", "Ladakh", "Madhya Pradesh", "Maharashtra", "Manipur",
                    "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry",
                    "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
                    "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Other"
                ], saved.get("state"))

                state = st.selectbox(
                    "State *",
                    state_options,
                    index=state_options.index(
                        saved.get("state", "Select")
                    ) if saved.get("state", "Select") in state_options else 0
                )

            city = st.text_input(
                "City / District",
                value=saved.get("city", ""),
                placeholder="Enter city or district"
            )

            st.divider()

            st.markdown(
                '<div class="section-heading">🎓 Academic Information</div>',
                unsafe_allow_html=True
            )

            c1, c2 = st.columns(2)

            with c1:

                college = st.text_input(
                    "College / Institution Name",
                    value=saved.get("college", ""),
                    placeholder="Enter your college name"
                )

                university = st.text_input(
                    "University",
                    value=saved.get("university", ""),
                    placeholder="Enter university name"
                )

                course_options = _options_with_saved([
                    "Select", "B.Tech", "B.E", "B.Sc", "B.Com",
                    "B.A", "BCA", "BBA", "Diploma", "M.Tech", "M.Sc", "MBA", "MCA", "Other"
                ], saved.get("course"))

                course = st.selectbox(
                    "Course *",
                    course_options,
                    index=course_options.index(
                        saved.get("course", "Select")
                    ) if saved.get("course", "Select") in course_options else 0
                )

                branch = st.text_input(
                    "Branch / Department",
                    value=saved.get("branch", ""),
                    placeholder="Example: Data Science"
                )

            with c2:

                year_options = _options_with_saved([
                    "Select", "1st Year", "2nd Year",
                    "3rd Year", "4th Year", "Other"
                ], saved.get("study_year"))

                study_year = st.selectbox(
                    "Current Year of Study",
                    year_options,
                    index=year_options.index(
                        saved.get("study_year", "Select")
                    ) if saved.get("study_year", "Select") in year_options else 0
                )

                semester_options = _options_with_saved([
                    "Select", "1", "2", "3", "4",
                    "5", "6", "7", "8"
                ], saved.get("semester"))

                semester = st.selectbox(
                    "Current Semester",
                    semester_options,
                    index=semester_options.index(
                        saved.get("semester", "Select")
                    ) if saved.get("semester", "Select") in semester_options else 0
                )

                cgpa = st.text_input(
                    "Current CGPA",
                    value=saved.get("cgpa", ""),
                    placeholder="Example: 8.75"
                )

                percentage = st.text_input(
                    "Previous Academic Percentage",
                    value=saved.get("percentage", ""),
                    placeholder="Example: 85.5"
                )

            st.caption(
                "Enter CGPA and percentage directly. "
                "Example: 8.75 or 85.5."
            )

            st.divider()

            st.markdown(
                '<div class="section-heading">💰 Family & Financial Information</div>',
                unsafe_allow_html=True
            )

            c1, c2 = st.columns(2)

            with c1:

                family_income = st.text_input(
                    "Annual Family Income (₹) *",
                    value=saved.get("family_income", ""),
                    placeholder="Example: 150000"
                )

                father_occupation = st.text_input(
                    "Father / Guardian Occupation",
                    value=saved.get("father_occupation", ""),
                    placeholder="Enter occupation"
                )

                disability_options = _options_with_saved(["Select", "No", "Yes"], saved.get("disability_status"))
                disability_status = st.selectbox(
                    "Specially-Abled / PwD (>= 40% Disability)",
                    disability_options,
                    index=disability_options.index(
                        saved.get("disability_status", "Select")
                    ) if saved.get("disability_status", "Select") in disability_options else 0
                )

            with c2:

                category_options = _options_with_saved([
                    "Select", "General", "OBC",
                    "SC", "ST", "EWS", "Other"
                ], saved.get("category"))

                category = st.selectbox(
                    "Category *",
                    category_options,
                    index=category_options.index(
                        saved.get("category", "Select")
                    ) if saved.get("category", "Select") in category_options else 0
                )

                mother_occupation = st.text_input(
                    "Mother's Occupation",
                    value=saved.get("mother_occupation", ""),
                    placeholder="Enter occupation"
                )

            st.divider()

            submit_label = "💾 Save Changes" if is_editing else "💾 Save Student Profile"
            submitted = st.form_submit_button(
                submit_label,
                use_container_width=True
            )

        # PROFILE VALIDATION

        if submitted:

            errors = []

            if not full_name.strip():
                errors.append("Full name is required.")

            if not email.strip() or not re.match(
                r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email.strip()
            ):
                errors.append("Enter a valid email address.")

            if not re.fullmatch(r"\d{10}", mobile.strip()):
                errors.append("Enter a valid 10-digit mobile number.")

            if dob.strip():
                from database import _parse_dob_for_mysql
                if _parse_dob_for_mysql(dob.strip()) is None:
                    errors.append("Enter Date of Birth as YYYY-MM-DD, DD/MM/YYYY, or DD-MM-YYYY.")

            if not family_income.strip():
                errors.append("Annual family income is required.")
            else:
                income_value = family_income.replace(",", "").strip()

                if not income_value.isdigit():
                    errors.append("Family income must be a whole number.")

            if cgpa.strip():
                try:
                    value = float(cgpa)

                    if not 0 <= value <= 10:
                        errors.append("CGPA must be between 0 and 10.")

                except ValueError:
                    errors.append("Enter a valid CGPA.")

            if percentage.strip():
                try:
                    value = float(percentage)

                    if not 0 <= value <= 100:
                        errors.append("Percentage must be between 0 and 100.")

                except ValueError:
                    errors.append("Enter a valid percentage.")

            if state == "Select":
                errors.append("Please select your state.")

            if course == "Select":
                errors.append("Please select your course.")

            if category == "Select":
                errors.append("Please select your category.")

            if errors:

                for error in errors:
                    st.error(error)

            else:

                data = {
                    "full_name": full_name.strip(),
                    "dob": dob.strip(),
                    "email": email.strip(),
                    "mobile": mobile.strip(),
                    "gender": gender,
                    "state": state,
                    "city": city.strip(),
                    "college": college.strip(),
                    "university": university.strip(),
                    "course": course,
                    "branch": branch.strip(),
                    "study_year": study_year,
                    "semester": semester,
                    "cgpa": cgpa.strip(),
                    "percentage": percentage.strip(),
                    "family_income": family_income.replace(",", "").strip(),
                    "category": category,
                    "father_occupation": father_occupation.strip(),
                    "mother_occupation": mother_occupation.strip(),
                    "disability_status": "" if disability_status == "Select" else disability_status,
                }

                success, message = save_profile(data)

                if success:
                    st.session_state.profile_edit_mode = False
                    st.session_state.finder_triggered = True
                    st.success(message)
                    st.rerun()

                else:
                    st.error(message)


# --------------------------------------------------
# 9. DOCUMENT UPLOAD & ANALYSIS PAGE
# --------------------------------------------------

elif menu == "Document Upload":

    st.markdown(
        '<div class="main-title">Document Upload & Analysis</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        '<div class="subtitle">Upload PDF, JPG, or PNG documents. ScholarConnect analyzes document type and extracts available details.</div>',
        unsafe_allow_html=True
    )
    st.caption("ScholarConnect recognizes document types and extracts readable information. Administrators can view uploaded documents, but no admin approval is required.")
    st.write("")

    if not st.session_state.get("student_id") or not st.session_state.get("profile_saved"):
        st.warning("Please complete and save your student profile before uploading documents. Your uploads will then be saved to your account.")
        st.button("Open My Profile", key="open_profile_from_documents", on_click=go_to_page, args=("My Profile",))
    else:
        doc_type = st.selectbox(
            "Select Document Type",
            SUPPORTED_DOCUMENT_TYPES,
            key="doc_upload_type_select",
        )

        uploaded_file = st.file_uploader(
            "Choose a document (PDF, PNG, JPG, JPEG)",
            type=["pdf", "png", "jpg", "jpeg"],
            key="main_doc_uploader",
        )

        if st.button("Analyze & Upload Document", key="upload_doc_btn", use_container_width=True):

            if uploaded_file is not None:
                with st.spinner("Recognizing and saving uploaded document..."):
                    analyzed = analyze_uploaded_document(
                        uploaded_file.getvalue(),
                        uploaded_file.name,
                        selected_type=doc_type,
                        student_id=st.session_state.get("student_id"),
                        student_profile=st.session_state.get("student_profile"),
                    )
                    saved_ok, save_message = _sync_session_document(analyzed, uploaded_file.getvalue())

                if saved_ok:
                    st.success(
                        f"{analyzed['name']} saved ({analyzed['verification_status']})."
                    )
                    if analyzed.get("mismatches") or "mismatch" in analyzed["verification_status"].lower() or "could not read" in analyzed["verification_status"].lower():
                        st.warning(analyzed.get("verification_notes") or "Please review this document.")
                else:
                    st.error(save_message)
            else:
                st.error("Please select a file first.")

        st.write("")
        st.markdown('<div class="section-heading">📄 My Uploaded Documents</div>', unsafe_allow_html=True)

        if st.session_state.documents:
            for idx, doc in enumerate(st.session_state.documents):
                comparison = compare_document_with_profile(doc, st.session_state.student_profile)
                v_status = doc.get("verification_status", "Recognized & Saved")
                with st.container(border=True):
                    c1, c2 = st.columns([3, 1.5])
                    with c1:
                        st.markdown(f"**Document Name:** {doc.get('name', 'Document')} — `{doc.get('filename', '')}`")
                        st.write(f"**Detected Document Type:** {doc.get('detected_type', doc.get('name', 'Unknown'))}")
                        st.write(f"**Recognition Status:** {comparison['recognition_status']}")
                        st.write(f"**Please Check Details:** {'No (Officially Verified)' if not comparison['needs_review'] else 'Yes'}")

                        if v_status.lower() == "verified":
                            st.success(f"**Document Status:** {v_status}")
                        elif comparison["mismatches"] or "mismatch" in v_status.lower() or "could not read" in v_status.lower() or "expired" in v_status.lower() or "needs review" in v_status.lower():
                            st.warning(f"**Document Status:** {v_status}")
                        else:
                            st.info(f"**Document Status:** {v_status}")

                        extracted = doc.get("extracted_data") or {}
                        if extracted:
                            summary_items = [f"`{k}`: {v}" for k, v in extracted.items()]
                            st.markdown("**Extracted Information:** " + " | ".join(summary_items))
                        else:
                            st.write("**Extracted Information:** No structured fields could be extracted automatically.")

                        if comparison["mismatches"]:
                            st.error("**Mismatches Detected:** " + " | ".join(comparison["mismatches"]))
                        if comparison["missing_info"]:
                            st.warning("**Missing Information:** " + "; ".join(comparison["missing_info"]))

                        if comparison["recognition_status"] == "Recognized" and not comparison["mismatches"]:
                            st.write("**Next Action:** Saved successfully. You can use this document for scholarship applications.")
                        else:
                            st.write("**Next Action:** Please check the extracted details and update the document if needed.")
                        if doc.get("verification_notes"):
                            st.caption(doc["verification_notes"])

                        if doc.get("extracted_text"):
                            with st.expander("View Extracted Text Preview"):
                                st.text(doc["extracted_text"][:1000])

                    with c2:
                        # Download the original file from TiDB. Older uploads may only have
                        # a local path, so try that path as a backward-compatible fallback.
                        download_data = _get_document_download_bytes(doc)
                        if not download_data:
                            old_path = doc.get("file_path")
                            if old_path and os.path.isfile(old_path):
                                try:
                                    with open(old_path, "rb") as saved_file:
                                        download_data = saved_file.read()
                                except OSError:
                                    download_data = None

                        if download_data:
                            filename = doc.get("filename") or "document"
                            extension = os.path.splitext(filename)[1].lower()
                            mime_type = {
                                ".pdf": "application/pdf",
                                ".png": "image/png",
                                ".jpg": "image/jpeg",
                                ".jpeg": "image/jpeg",
                            }.get(extension, "application/octet-stream")
                            st.download_button(
                                "⬇️ Download",
                                data=download_data,
                                file_name=filename,
                                mime=mime_type,
                                key=f"download_student_doc_{doc.get('document_id', idx)}",
                                use_container_width=True,
                            )
                        else:
                            st.caption("Download is unavailable for this older upload. Please upload it again once to save its file permanently.")

                        replacement_file = st.file_uploader(
                            "Replace / Re-upload",
                            type=["pdf", "png", "jpg", "jpeg"],
                            key=f"replace_doc_file_{idx}",
                        )
                        if st.button("🔄 Replace", key=f"replace_doc_btn_{idx}", use_container_width=True):
                            if replacement_file is not None:
                                analyzed_rep = analyze_uploaded_document(
                                    replacement_file.getvalue(),
                                    replacement_file.name,
                                    selected_type=doc.get("name", "Other"),
                                    student_id=st.session_state.get("student_id"),
                                    student_profile=st.session_state.get("student_profile"),
                                )
                                saved_ok, save_message = _sync_session_document(analyzed_rep, replacement_file.getvalue())
                                if saved_ok:
                                    st.success(f"Replaced {doc.get('name')} successfully.")
                                else:
                                    st.error(save_message)
                                st.rerun()
                            else:
                                st.error("Choose a replacement file first.")
        else:
            st.info("No documents uploaded yet. Upload your certificates above to unlock document gap analysis.")

        if st.session_state.documents:
            _, doc_confirmations, doc_discrepancies = combine_profile_with_documents(
                st.session_state.student_profile,
                st.session_state.documents,
            )
            if doc_discrepancies:
                for disc in doc_discrepancies:
                    st.warning(f"⚠️ {disc}")
            if doc_confirmations:
                st.write("")
                st.markdown('<div class="section-heading">🔎 Extracted Document Information (Confirm & Sync)</div>', unsafe_allow_html=True)
                for item in doc_confirmations:
                    st.write(
                        f"- **{item['label']}** (from `{item['source_document']}`): "
                        f"Extracted `{item['extracted_value']}` | Profile `{item['profile_value']}`"
                    )
                if st.button("✅ Confirm & Sync Extracted Info to Profile", key="confirm_sync_docs_to_profile"):
                    combined_prof, _, _ = combine_profile_with_documents(
                        st.session_state.student_profile,
                        st.session_state.documents,
                    )
                    st.session_state.student_profile = combined_prof
                    if st.session_state.get("student_id"):
                        save_profile(combined_prof)
                    st.success("Extracted document details confirmed and combined with your profile!")


# --------------------------------------------------
# 10. SCHOLARSHIP FINDER & GAP ANALYSIS DASHBOARD
# --------------------------------------------------

elif menu == "Scholarship Finder":

    st.markdown(
        '<div class="main-title">All-India Scholarship Discovery & Eligibility Matcher</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        '<div class="subtitle">Automatically discovered scholarships across NSP, Central Ministries, AICTE, UGC, State Portals, and Verified Foundations matched to your profile and documents.</div>',
        unsafe_allow_html=True
    )
    st.write("")

    student = st.session_state.student_profile

    if not student:
        st.warning("Please complete and save (or load) your student profile in **My Profile** first.")
    else:
        scholarships_df = _load_scholarships_cached()
        sch_docs_map = _load_scholarship_documents_map_cached()

        if scholarships_df is None:
            st.error("Could not connect to the scholarship database. Please check your database connection.")
        else:
            # Show extracted document confirmation summary if available
            combined_profile, doc_confirmations, doc_discrepancies = combine_profile_with_documents(
                student,
                st.session_state.documents,
            )
            if doc_discrepancies:
                for disc in doc_discrepancies:
                    st.warning(f"⚠️ {disc}")
            if doc_confirmations:
                with st.expander("📄 Extracted Document Information Combined for Matching (Click to review)"):
                    for c_item in doc_confirmations:
                        st.write(
                            f"- **{c_item['label']}**: Extracted `{c_item['extracted_value']}` "
                            f"(from `{c_item['source_document']}`) | Saved Profile: `{c_item['profile_value']}`"
                        )

            action_col1, action_col2 = st.columns([2, 1.5])
            with action_col1:
                if st.button("🔍 Re-evaluate Eligibility", key="find_scholarships_for_me_btn", type="primary", use_container_width=True):
                    st.session_state.finder_triggered = True
            with action_col2:
                if st.button("🔄 Refresh All-India Catalogue", key="refresh_catalogue_btn", use_container_width=True):
                    with st.spinner("Checking official portals and syncing verified All-India catalogue..."):
                        ok_sync, msg_sync, _ = sync_discovered_scholarships(check_live_portals=True)
                    if ok_sync:
                        _load_scholarships_cached.clear()
                        _load_scholarship_documents_map_cached.clear()
                        st.success(msg_sync)
                        st.session_state.finder_triggered = True
                        scholarships_df = _load_scholarships_cached()
                        sch_docs_map = _load_scholarship_documents_map_cached()
                    else:
                        st.error(msg_sync)

            if scholarships_df.empty:
                st.info("No scholarship records found yet. Click **Refresh All-India Catalogue** to discover official schemes.")
            else:
                st.info(
                    "**Eligibility Legend:** **Eligible** = potentially eligible based on your available profile data; "
                    "**Needs More Information** = cannot yet be determined because required profile details, confirmations, or valid documents are missing; "
                    "**Not Eligible** = fails a mandatory criterion. Official scholarship approval and document verification are separate processes."
                )
                selected_filters = st.multiselect(
                    "Filter Scholarships",
                    SCHOLARSHIP_FILTERS,
                    default=[],
                    placeholder="All categories & scopes shown (select filters to narrow down)",
                    key="finder_category_filters",
                )

                grouped_all = evaluate_scholarships_for_student(
                    combined_profile,
                    scholarships_df,
                    uploaded_documents=st.session_state.documents,
                    scholarship_docs_map=sch_docs_map,
                )

                if st.session_state.get("student_id"):
                    upsert_scholarship_matches(st.session_state.student_id, grouped_all["all"])

                # Not Interested affects My Applications only; every scholarship
                # remains visible here in Scholarship Finder.
                eligible_list = filter_evaluations(grouped_all["eligible"], selected_filters)
                needs_info_list = filter_evaluations(grouped_all["needs_more_information"], selected_filters)
                not_eligible_list = filter_evaluations(grouped_all["not_eligible"], selected_filters)
                st.session_state.matching_scholarships = [item["scholarship"] for item in eligible_list]

                # Summary metrics row
                m1, m2, m3, m4 = st.columns(4)
                summary_cards = [
                    ("📄", "My Uploaded Docs", str(len(st.session_state.documents))),
                    ("✅", "Eligible", str(len(eligible_list))),
                    ("🟡", "Needs More Info", str(len(needs_info_list))),
                    ("❌", "Not Eligible", str(len(not_eligible_list))),
                ]
                for col, (icon, label, val) in zip([m1, m2, m3, m4], summary_cards):
                    with col:
                        st.markdown(
                            f"""<div class="metric-card">
                                <div style="font-size:22px;">{icon}</div>
                                <div class="metric-value">{val}</div>
                                <div class="metric-label">{label}</div>
                            </div>""",
                            unsafe_allow_html=True,
                        )

                st.write("")

                def _render_scholarship_card(item, badge_class, badge_label, key_prefix):
                    sch = item["scholarship"]
                    details = format_scholarship_details(sch)
                    sid = sch.get("scholarship_id", key_prefix)
                    deadline_date = _parse_scholarship_deadline(sch.get("deadline"))
                    india_today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
                    is_expired = deadline_date is not None and deadline_date < india_today
                    deadline_display = (
                        deadline_date.strftime("%d %B %Y")
                        if deadline_date is not None
                        else details["deadline"]
                    )

                    with st.container(border=True):
                        status_badges = (
                            f'<span class="status-pill {badge_class}">{badge_label}</span>'
                            f'<span class="status-pill status-pending">Document Readiness: {item["readiness_percent"]:.0f}%</span>'
                            f'<span class="status-pill status-pending">{details["source_type"]}</span>'
                        )
                        if is_expired:
                            status_badges += '<span class="status-pill status-ineligible">Expired</span>'
                        st.markdown(status_badges, unsafe_allow_html=True)
                        st.subheader(f"🎓 {details['scholarship_name']}")
                        st.write(f"**Eligibility Result:** {item['category']} — {item['match_explanation']}")

                        d1, d2 = st.columns(2)
                        with d1:
                            st.write(f"**Provider:** {details['provider']}")
                            st.write(f"**Category & Other Criteria:** {details['eligibility_criteria']}")
                            st.write(f"**Income Criteria:** {details['income_limit']}")
                            st.write(f"**Required Academic Criteria:** {details['academic_requirements']}")
                        with d2:
                            st.write(f"**Scholarship Amount:** {_format_scholarship_amount(sch.get('scholarship_amount'))}")
                            st.write(f"**Scholarship Benefits:** {details['benefits']}")
                            st.write(f"**Last Date to Apply:** {deadline_display}")
                            if is_expired:
                                st.error("**Status: Expired** — The application deadline has passed.")
                            if details["official_link"] != "Needs verification":
                                st.markdown(f"**Official Application Link:** [{details['official_link']}]({details['official_link']})")
                            else:
                                st.write("**Official Application Link:** Needs verification")
                            st.write(f"**Required Documents:** {', '.join(item['required_documents']) or 'Needs verification'}")

                        if sch.get("description"):
                            st.caption(sch["description"])

                        if item["satisfied_conditions"]:
                            st.success("**Why You Match (Satisfied Conditions):**\n" + "\n".join(f"- {c}" for c in item["satisfied_conditions"]))

                        if item["reasons"]:
                            st.error("**Why Not Eligible:**\n" + "\n".join(f"- {r}" for r in item["reasons"]))

                        if item.get("missing_info"):
                            st.warning("**Missing Profile Information:**\n" + "\n".join(f"- {m}" for m in item["missing_info"]))

                        if item["verification_notes"]:
                            st.warning("**Items Needing Confirmation / Review:**\n" + "\n".join(f"- {n}" for n in item["verification_notes"]))

                        if item.get("next_steps"):
                            st.info("**Next Steps:**\n" + "\n".join(f"- {step}" for step in item["next_steps"]))

                        st.progress(int(item["readiness_percent"]))

                        # 4-status Document Checklist
                        avail_col, miss_col = st.columns(2)
                        with avail_col:
                            st.markdown("**Uploaded & Analyzed Documents:**")
                            if item["available_documents"]:
                                for av in item["available_documents"]:
                                    st.write(f"✅ {av['document']} (`{av['filename']}`) — *{av['verification_status']}*")
                            else:
                                st.write("None uploaded yet.")
                            if item["unreadable_or_expired_documents"]:
                                st.markdown("**Unreadable / Expired:**")
                                for ux in item["unreadable_or_expired_documents"]:
                                    st.write(f"⚠️ {ux['document']} — *{ux['verification_status']}*")

                        with miss_col:
                            st.markdown("**Missing Documents:**")
                            if item["missing_documents"]:
                                for ms in item["missing_documents"]:
                                    st.write(f"❌ {ms['document']}")
                            else:
                                st.write("🎉 All required documents uploaded!")

                        # Inline upload for missing or unreadable/expired documents
                        uploadable_gaps = [m["document"] for m in item["missing_documents"]] + [
                            u["document"] for u in item["unreadable_or_expired_documents"]
                        ]
                        uploadable_gaps = list(dict.fromkeys(uploadable_gaps))
                        if uploadable_gaps:
                            with st.expander("📤 Upload / Re-upload Missing or Unreadable Document"):
                                chosen_missing = st.selectbox(
                                    "Select Document",
                                    uploadable_gaps,
                                    key=f"{key_prefix}_missing_sel_{sid}",
                                )
                                inline_file = st.file_uploader(
                                    "Choose file (PDF, JPG, PNG)",
                                    type=["pdf", "png", "jpg", "jpeg"],
                                    key=f"{key_prefix}_missing_file_{sid}",
                                )
                                if st.button("Upload & Update Checklist", key=f"{key_prefix}_missing_btn_{sid}"):
                                    if inline_file is not None:
                                        analyzed_inline = analyze_uploaded_document(
                                            inline_file.getvalue(),
                                            inline_file.name,
                                            selected_type=chosen_missing,
                                            student_id=st.session_state.get("student_id"),
                                            student_profile=st.session_state.get("student_profile"),
                                        )
                                        saved_ok, save_message = _sync_session_document(analyzed_inline, inline_file.getvalue())
                                        if saved_ok:
                                            st.success(f"Uploaded {chosen_missing} — refreshing checklist...")
                                        else:
                                            st.error(save_message)
                                        st.rerun()
                                    else:
                                        st.error("Please choose a file first.")

                        # Track Application action
                        if item["category"] in {"Eligible", "Needs More Information", "Potentially Eligible"} and not is_expired:
                            if st.button("📌 Track in My Applications", key=f"{key_prefix}_track_{sid}"):
                                app_entry = {
                                    "scholarship_id": sch.get("scholarship_id"),
                                    "scholarship_name": details["scholarship_name"],
                                    "provider": details["provider"],
                                    "application_status": "Interested",
                                    "official_link": details["official_link"],
                                    "remarks": f"Document readiness: {item['readiness_percent']:.0f}%",
                                }
                                existing_names = {
                                    a.get("scholarship_name") if isinstance(a, dict) else str(a)
                                    for a in st.session_state.applications
                                }
                                if details["scholarship_name"] not in existing_names:
                                    st.session_state.applications.append(app_entry)
                                if st.session_state.get("student_id") and sch.get("scholarship_id"):
                                    clear_not_interested_scholarship(
                                        st.session_state.student_id,
                                        sch["scholarship_id"],
                                    )
                                    upsert_application(
                                        st.session_state.student_id,
                                        sch["scholarship_id"],
                                        status="Interested",
                                        remarks=app_entry["remarks"],
                                    )
                                st.success(f"Added '{details['scholarship_name']}' to My Applications!")

                        if st.session_state.get("student_id") and sch.get("scholarship_id"):
                            if st.button("Not Interested", key=f"{key_prefix}_not_interested_{sid}"):
                                saved, message = save_not_interested_scholarship(
                                    st.session_state.student_id,
                                    sch["scholarship_id"],
                                )
                                if saved:
                                    st.success("Removed from My Applications. The scholarship remains visible in Scholarship Finder.")
                                    st.rerun()
                                else:
                                    st.error(message)

                tab_eligible, tab_needs_info, tab_not_eligible, tab_missing, tab_docs = st.tabs([
                    f"✅ Eligible ({len(eligible_list)})",
                    f"🟡 Needs More Information ({len(needs_info_list)})",
                    f"❌ Not Eligible ({len(not_eligible_list)})",
                    "📋 Additional Document Checklist",
                    f"📄 My Uploaded Documents ({len(st.session_state.documents)})",
                ])

                with tab_eligible:
                    if eligible_list:
                        for item in eligible_list:
                            _render_scholarship_card(item, "status-eligible", "Eligible (Preliminary)", "elig")
                    else:
                        st.info(
                            "No scholarships fall into Eligible for the current filters/profile. "
                            "Check **Needs More Information** to see schemes awaiting additional details or verification."
                        )

                with tab_needs_info:
                    if needs_info_list:
                        for item in needs_info_list:
                            _render_scholarship_card(item, "status-potential", "Needs More Information", "pot")
                    else:
                        st.info("No scholarships in the Needs More Information category for the current filters.")

                with tab_not_eligible:
                    if not_eligible_list:
                        for item in not_eligible_list:
                            _render_scholarship_card(item, "status-ineligible", "Not Eligible", "notelig")
                    else:
                        st.success("You did not fail mandatory criteria on any listed scholarship.")

                with tab_missing:
                    st.markdown('<div class="section-heading">Additional Document Checklist Across Matching Scholarships</div>', unsafe_allow_html=True)
                    rec_items = eligible_list + needs_info_list
                    if not rec_items:
                        st.info("No Eligible or Needs More Information scholarships found to analyze document gaps.")
                    else:
                        for item in rec_items:
                            sch_name = item["scholarship"].get("scholarship_name", "Scholarship")
                            missing_docs = [m["document"] for m in item["missing_documents"]]
                            avail_docs = [a["document"] for a in item["available_documents"]]
                            ver_docs = [v["document"] for v in item["requires_verification_documents"]]
                            unr_docs = [u["document"] for u in item["unreadable_or_expired_documents"]]
                            with st.container(border=True):
                                st.markdown(f"**{sch_name}** — Readiness: **{item['readiness_percent']:.0f}%**")
                                st.progress(int(item["readiness_percent"]))
                                st.write("**Uploaded:** " + (", ".join(avail_docs) if avail_docs else "None"))
                                st.write("**Missing:** " + (", ".join(missing_docs) if missing_docs else "None"))
                                if ver_docs:
                                    st.write("**Requires Verification:** " + ", ".join(ver_docs))
                                if unr_docs:
                                    st.write("**Unreadable / Expired:** " + ", ".join(unr_docs))

                with tab_docs:
                    st.markdown('<div class="section-heading">My Uploaded Documents</div>', unsafe_allow_html=True)
                    if st.session_state.documents:
                        for doc_idx, doc in enumerate(st.session_state.documents):
                            with st.container(border=True):
                                doc_col, download_col = st.columns([3, 1])
                                with doc_col:
                                    st.write(
                                        f"**{doc.get('name')}** (`{doc.get('filename')}`) — "
                                        f"Detected: `{doc.get('detected_type', doc.get('name'))}` — "
                                        f"Status: **{doc.get('verification_status', 'Recognized & Saved')}**"
                                    )
                                with download_col:
                                    saved_bytes = _get_document_download_bytes(doc)
                                    if saved_bytes:
                                        saved_name = doc.get("filename") or "document"
                                        saved_ext = os.path.splitext(saved_name)[1].lower()
                                        saved_mime = {
                                            ".pdf": "application/pdf",
                                            ".png": "image/png",
                                            ".jpg": "image/jpeg",
                                            ".jpeg": "image/jpeg",
                                        }.get(saved_ext, "application/octet-stream")
                                        st.download_button(
                                            "⬇️ Download",
                                            data=saved_bytes,
                                            file_name=saved_name,
                                            mime=saved_mime,
                                            key=f"download_my_docs_{doc.get('document_id', doc_idx)}",
                                            use_container_width=True,
                                        )
                                    else:
                                        st.caption("Re-upload once to enable download for this older file.")
                    else:
                        st.info("No documents uploaded yet. Go to **Document Upload** to upload your documents.")


# --------------------------------------------------
# 11. APPLICATION TRACKING PAGE
# --------------------------------------------------

elif menu == "My Applications":

    st.markdown(
        '<div class="main-title">My Applications</div>',
        unsafe_allow_html=True
    )

    st.write(
        "Track your scholarship application progress and update submission status."
    )

    if st.session_state.get("student_id"):
        db_apps = get_student_applications(st.session_state.student_id)
        not_interested_ids = get_not_interested_scholarship_ids(st.session_state.student_id)

        def _is_marked_not_interested(application):
            if not isinstance(application, dict):
                return False
            scholarship_id = application.get("scholarship_id")
            try:
                return scholarship_id is not None and int(scholarship_id) in not_interested_ids
            except (TypeError, ValueError):
                return False

        st.session_state.applications = [
            application for application in (db_apps or [])
            if not _is_marked_not_interested(application)
        ]

    if st.session_state.applications:
        status_choices = ["Interested", "In Progress", "Submitted", "Under Review", "Approved", "Rejected"]
        for idx, application in enumerate(st.session_state.applications):
            if isinstance(application, dict):
                title = application.get("scholarship_name", f"Application {idx + 1}")
                cur_status = application.get("application_status", "Interested")
                with st.container(border=True):
                    st.subheader(f"📋 {title}")
                    st.write(f"**Provider:** {application.get('provider') or 'Needs verification'}")
                    st.write(f"**Current Status:** {cur_status}")
                    if application.get("applied_date"):
                        st.write(f"**Last Updated / Applied Date:** {application['applied_date']}")
                    c1, c2 = st.columns([1.5, 2.5])
                    with c1:
                        new_status = st.selectbox(
                            "Update Status",
                            status_choices,
                            index=status_choices.index(cur_status) if cur_status in status_choices else 0,
                            key=f"app_status_sel_{idx}",
                        )
                    with c2:
                        new_remarks = st.text_input(
                            "Remarks / Reference ID",
                            value=application.get("remarks") or "",
                            key=f"app_remarks_{idx}",
                        )
                    if st.button("Save Application Update", key=f"app_save_btn_{idx}"):
                        application["application_status"] = new_status
                        application["remarks"] = new_remarks
                        if st.session_state.get("student_id") and application.get("scholarship_id"):
                            upsert_application(
                                st.session_state.student_id,
                                application["scholarship_id"],
                                status=new_status,
                                remarks=new_remarks,
                            )
                        st.success("Application status updated!")
            else:
                st.write(application)
    else:
        st.info("No applications have been added yet. Track scholarships from **Scholarship Finder**.")


# --------------------------------------------------
# 12. ADMIN DASHBOARD
# --------------------------------------------------

elif menu == "Admin Dashboard":

    if st.session_state.get("user_role") != "admin":
        st.error("You are not authorized to access the Admin Dashboard.")
        st.stop()

    st.markdown(
        '<div class="main-title">Admin Monitoring Dashboard</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        '<div class="subtitle">Monitor registered students, uploaded document verification status, student scholarship recommendations, and application progress. Scholarships are discovered automatically.</div>',
        unsafe_allow_html=True
    )
    st.write("")

    connection = get_database()

    if connection is not None:

        cursor = None

        try:

            cursor = connection.cursor()

            cursor.execute("SELECT COUNT(*) FROM students")
            student_count = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM scholarships")
            scholarship_count = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM documents")
            document_count = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM applications")
            application_count = cursor.fetchone()[0]

            col1, col2, col3, col4 = st.columns(4)

            col1.metric("Registered Students", student_count)
            col2.metric("Discovered Scholarships", scholarship_count)
            col3.metric("Uploaded Documents", document_count)
            col4.metric("Tracked Applications", application_count)

        except Error as e:

            st.error(
                f"Unable to load dashboard information: {e}"
            )

        finally:

            if cursor is not None:
                cursor.close()

            connection.close()

    else:

        st.error(
            "Unable to connect to the database."
        )

    st.divider()

    students_df = get_all_students()
    selected_student_id = None
    if not students_df.empty:
        student_choices = {
            f"{row['full_name']} ({row['email'] or 'No email'}) [ID: {row['student_id']}]": int(row["student_id"])
            for _, row in students_df.iterrows()
        }
        filter_options = ["All Students"] + list(student_choices.keys())
        chosen_label = st.selectbox("Filter Monitoring View by Student", filter_options, key="admin_student_filter")
        if chosen_label != "All Students":
            selected_student_id = student_choices[chosen_label]

    admin_tabs = st.tabs([
        "👥 Registered Students & Profiles",
        "📄 Uploaded Documents",
        "🎯 Student Recommendations",
        "📋 Applications & Progress",
        "🌐 Discovery Sources",
    ])

    with admin_tabs[0]:
        if students_df.empty:
            st.info("No students have registered yet.")
        else:
            display_cols = [
                c for c in [
                    "student_id", "full_name", "email", "gender", "state",
                    "course", "branch", "study_year", "semester",
                    "cgpa", "percentage", "family_income", "category", "created_at",
                ]
                if c in students_df.columns
            ]
            filtered_students = (
                students_df[students_df["student_id"] == selected_student_id]
                if selected_student_id else students_df
            )
            st.dataframe(filtered_students[display_cols], use_container_width=True, hide_index=True)

            unlinked_accounts = get_unlinked_student_accounts_admin()
            if unlinked_accounts:
                with st.expander(f"🔗 Link Unlinked Login Accounts ({len(unlinked_accounts)})"):
                    acc_map = {
                        f"Account #{a['account_id']} ({a['email']})": int(a["account_id"])
                        for a in unlinked_accounts
                    }
                    stu_map = {
                        f"{row['full_name']} ({row['email']}) [ID: {row['student_id']}]": int(row["student_id"])
                        for _, row in students_df.iterrows()
                    }
                    chosen_acc = st.selectbox("Unlinked Account", list(acc_map.keys()), key="admin_link_acc_sel")
                    chosen_stu = st.selectbox("Target Student Profile", list(stu_map.keys()), key="admin_link_stu_sel")
                    if st.button("Link Account to Profile", key="admin_link_btn"):
                        ok_link, msg_link = admin_link_student_account(acc_map[chosen_acc], stu_map[chosen_stu])
                        if ok_link:
                            st.success(msg_link)
                            st.rerun()
                        else:
                            st.error(msg_link)

    with admin_tabs[1]:
        docs_df = get_all_student_documents_admin(selected_student_id)
        if docs_df.empty:
            st.info("No student documents uploaded yet.")
        else:
            st.dataframe(docs_df, use_container_width=True, hide_index=True)
            st.caption("Documents are view-only for administrators. No approval or verification action is required.")

    with admin_tabs[2]:
        matches_df = get_student_matches_admin(selected_student_id)
        if not matches_df.empty:
            st.dataframe(matches_df, use_container_width=True, hide_index=True)
        elif selected_student_id:
            # Compute live recommendations on demand if not yet persisted for this student
            student_row = students_df[students_df["student_id"] == selected_student_id].iloc[0].to_dict()
            live_eval = evaluate_scholarships_for_student(
                student_row,
                _load_scholarships_cached(),
                uploaded_documents=get_student_documents(selected_student_id) or [],
                scholarship_docs_map=_load_scholarship_documents_map_cached(),
            )
            preview_rows = [
                {
                    "scholarship_name": item["scholarship"].get("scholarship_name"),
                    "match_category": item["category"],
                    "readiness_percent": item["readiness_percent"],
                    "missing_documents": ", ".join(m["document"] for m in item["missing_documents"]) or "None",
                }
                for item in live_eval["all"]
            ]
            st.dataframe(preview_rows, use_container_width=True, hide_index=True)
        else:
            st.info("No scholarship recommendations recorded yet. Select a student or run Scholarship Finder.")

    with admin_tabs[3]:
        apps_df = get_all_applications_admin(selected_student_id)
        if apps_df.empty:
            st.info("No student applications tracked yet.")
        else:
            st.dataframe(apps_df, use_container_width=True, hide_index=True)

    with admin_tabs[4]:
        sources = get_discovery_sources()
        if sources:
            st.dataframe(sources, use_container_width=True, hide_index=True)
        else:
            st.info("No discovery source sync logs found yet.")


# --------------------------------------------------
# 13. FOOTER
# --------------------------------------------------

st.markdown("""
<div class="portal-footer">
    © 2026 ScholarConnect | Smart Scholarship Assistance Portal
    <br>
    Empowering Students Through Educational Opportunities
</div>
""", unsafe_allow_html=True)