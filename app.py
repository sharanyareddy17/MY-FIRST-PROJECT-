
import os
import re
import streamlit as st
import mysql.connector
from mysql.connector import Error
import pytesseract

pytesseract.pytesseract.tesseract_cmd = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe"
)

# These modules must be in the same folder as app.py
from database import (
    ensure_schema_extensions,
    get_all_applications_admin,
    get_all_scholarships,
    get_all_student_documents_admin,
    get_all_students,
    get_discovery_sources,
    get_scholarship_documents_map,
    get_student_applications,
    get_student_by_email,
    get_student_documents,
    get_student_matches_admin,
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
    initial_sidebar_state="expanded"
)


# --------------------------------------------------
# 2. PROFESSIONAL PORTAL DESIGN
# --------------------------------------------------

st.markdown("""
<style>

.stApp {
    background-color: #F7F8FA;
    color: #263746;
}

#MainMenu, footer {
    visibility: hidden;
}

header[data-testid="stHeader"] {
    background: transparent;
}

section[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #123B63, #0B2D4D);
    border-right: 1px solid #D9E1E8;
}

section[data-testid="stSidebar"] * {
    color: white !important;
}

.main-title {
    color: #153B68;
    font-size: 30px;
    font-weight: 750;
}

.portal-banner {
    background: linear-gradient(105deg, #123B63, #245B88);
    color: white; padding: 24px 26px; border-radius: 13px;
    border-left: 6px solid #E6A23C; margin: 12px 0 22px 0;
}
.portal-banner h2 { color: white; margin: 0 0 7px 0; font-size: 27px; }
.portal-banner p { color: #E8F0F7; margin: 0; font-size: 14px; }
.service-card {
    background: #FFFFFF; border: 1px solid #DCE4EC; border-radius: 12px;
    padding: 17px 16px; min-height: 125px; margin-bottom: 10px;
}
.service-icon { font-size: 27px; margin-bottom: 5px; }
.service-title { color: #173F70; font-weight: 700; font-size: 16px; }
.service-caption { color: #64748B; font-size: 12px; margin-top: 5px; }
.announcement { background: #FFF9ED; border: 1px solid #F1D8A8;
    border-left: 5px solid #D99A32; border-radius: 9px; padding: 13px 16px; }

.subtitle {
    color: #64748B;
    font-size: 14px;
}

.section-heading {
    color: #173F70;
    font-size: 19px;
    font-weight: 700;
    padding-bottom: 8px;
    border-bottom: 2px solid #E3EBF5;
    margin-bottom: 15px;
}

.metric-card {
    background: white;
    padding: 20px;
    border-radius: 12px;
    border: 1px solid #E1E8F0;
    box-shadow: 0 2px 8px rgba(20,50,90,0.05);
}

.metric-label {
    color: #64748B;
    font-size: 13px;
}

.metric-value {
    color: #173F70;
    font-size: 27px;
    font-weight: 750;
}

.profile-card {
    background: white;
    padding: 22px;
    border-radius: 13px;
    border: 1px solid #E1E8F0;
    margin-bottom: 15px;
}

.stTextInput label,
.stSelectbox label,
.stDateInput label,
.stTextArea label {
    color: #263F60 !important;
    font-weight: 600 !important;
}

.stTextInput input,
.stTextArea textarea {
    background-color: white !important;
    color: #172B4D !important;
    border: 1px solid #CCD8E6 !important;
    border-radius: 7px !important;
}

.stSelectbox div[data-baseweb="select"] {
    background-color: white;
    border-radius: 7px;
}

.stButton button,
.stFormSubmitButton button {
    background: #174A82;
    color: white !important;
    border-radius: 7px;
    border: none;
    font-weight: 650;
    padding: 9px 22px;
}

.stButton button:hover,
.stFormSubmitButton button:hover {
    background: #0D315D;
    color: white !important;
}

div[data-testid="stProgressBar"] > div > div {
    background-color: #2475C7;
}

div[data-testid="stAlert"] {
    border-radius: 9px;
}

.portal-footer {
    color: #718096;
    text-align: center;
    font-size: 12px;
    padding: 25px;
}

.helpdesk-context-card {
    background: #FFFFFF;
    border: 1px solid #DCE4EC;
    border-left: 5px solid #174A82;
    border-radius: 10px;
    padding: 12px 16px;
    margin-bottom: 14px;
    font-size: 13px;
    color: #263746;
}

div[data-testid="stChatMessage"] {
    background-color: #FFFFFF;
    border: 1px solid #E1E8F0;
    border-radius: 12px;
    padding: 12px 16px;
    margin-bottom: 10px;
    box-shadow: 0 1px 4px rgba(20, 50, 90, 0.04);
}

.status-pill {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 14px;
    font-size: 12px;
    font-weight: 600;
    margin-right: 6px;
}
.status-eligible { background: #E6F4EA; color: #137333; border: 1px solid #CEEAD6; }
.status-potential { background: #FEF7E0; color: #B06000; border: 1px solid #FDE293; }
.status-ineligible { background: #FCE8E6; color: #C5221F; border: 1px solid #FAD2CF; }
.status-pending { background: #E8F0FE; color: #1967D2; border: 1px solid #D2E3FC; }

</style>
""", unsafe_allow_html=True)


# --------------------------------------------------
# 3. DATABASE CONNECTION
# --------------------------------------------------


def get_database():
    try:
        connection = mysql.connector.connect(
            host=os.getenv("DB_HOST", "localhost"),
            user=os.getenv("DB_USER", "root"),
            password=os.getenv("DB_PASSWORD", "170308"),
            database=os.getenv(
                "DB_NAME",
                "scholarship_portal"
            )
        )

        if connection.is_connected():
            return connection

    except Error as e:
        print("Database connection error:", e)

    return None



# --------------------------------------------------
# 4. SAVE STUDENT PROFILE
# --------------------------------------------------

def save_profile(data):
    student_id = st.session_state.get("student_id")
    success, message, saved_id = save_student_profile_record(data, student_id=student_id)
    if success and saved_id:
        st.session_state.student_id = saved_id
    return success, message


# --------------------------------------------------
# 5. SESSION STATE & INITIALIZATION
# --------------------------------------------------

if "db_initialized" not in st.session_state:
    ensure_schema_extensions()
    sync_discovered_scholarships(check_live_portals=False)
    st.session_state.db_initialized = True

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

if "applications" not in st.session_state:
    st.session_state.applications = []

if "helpdesk_messages" not in st.session_state:
    st.session_state.helpdesk_messages = [
        {"role": "assistant", "content": DEFAULT_WELCOME_MESSAGE}
    ]


def _sync_session_document(doc_record):
    """Add or replace a document in session state and persist to MySQL if student_id exists."""
    target_type = normalize_document_name(doc_record.get("name"))
    doc_record["name"] = target_type

    replaced = False
    updated_list = []
    for existing in st.session_state.documents:
        if normalize_document_name(existing.get("name")) == target_type:
            doc_record["upload_status"] = "Replaced"
            updated_list.append(doc_record)
            replaced = True
        else:
            updated_list.append(existing)

    if not replaced:
        updated_list.append(doc_record)

    st.session_state.documents = updated_list

    if st.session_state.get("student_id"):
        upsert_student_document(st.session_state.student_id, doc_record)


# --------------------------------------------------
# 6. SIDEBAR NAVIGATION
# --------------------------------------------------

menu_options = [
    "Home",
    "My Profile",
    "Document Upload",
    "Scholarship Finder",
    "My Applications",
    "AI Help Desk",
    "Admin Dashboard"
]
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
    st.session_state["main_menu"] = page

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

    menu = st.radio(
        "MAIN MENU",
        menu_options,
        format_func=lambda item: f"{menu_icons[item]}   {item}",
        key="main_menu",
        label_visibility="collapsed"
    )

    st.divider()
    st.markdown("""
    <div style="font-size:12px; text-align:center; color:#DCE8F5; line-height:1.7;">
        Need assistance?<br><b style="color:#F4D7A0;">ScholarConnect Help Desk</b><br>
        Helping students access opportunities.
    </div>
    """, unsafe_allow_html=True)


# 7. HOME DASHBOARD
# --------------------------------------------------

if menu == "Home":

    st.markdown("""
    <div class="portal-banner">
        <h2>Welcome to ScholarConnect</h2>
        <p>Your one-stop portal to discover scholarships, check eligibility and manage applications.</p>
    </div>
    """, unsafe_allow_html=True)

    st.markdown('<div class="section-heading">Portal Services</div>', unsafe_allow_html=True)

    # These service cards lead to the existing pages in the application.
    service_cols = st.columns(3)
    services = [
        ("👤", "Student Profile", "Create or update your academic and personal profile.", "My Profile"),
        ("📁", "Document Upload", "Upload the documents needed for scholarship applications.", "Document Upload"),
        ("🔎", "Find Scholarships", "Explore scholarships and check your eligibility.", "Scholarship Finder"),
        ("📋", "Track Applications", "View the progress of your scholarship applications.", "My Applications"),
        ("🏛️", "Coordinator Dashboard", "Access scholarship and student administration.", "Admin Dashboard"),
        ("🤖", "AI Help Desk", "Get guidance about applying and preparing documents.", "AI Help Desk")
    ]

    for index, (symbol, title, caption, target) in enumerate(services):
        with service_cols[index % 3]:
            st.markdown(f"""<div class="service-card">
                <div class="service-icon">{symbol}</div>
                <div class="service-title">{title}</div>
                <div class="service-caption">{caption}</div>
            </div>""", unsafe_allow_html=True)
            if target:
                st.button("Open " + title, key="home_" + str(index), use_container_width=True, on_click=go_to_page, args=(target,))
            else:
                st.button("Open Help Desk", key="home_help", use_container_width=True, on_click=go_to_page, args=("AI Help Desk",))

    st.write("")
    profile = st.session_state.student_profile
    filled = sum(1 for value in profile.values() if str(value).strip())
    completion = min(int((filled / 19) * 100), 100) if profile else 0

    left, right = st.columns([1.25, 1])
    with left:
        st.markdown('<div class="section-heading">Your Profile Progress</div>', unsafe_allow_html=True)
        st.progress(completion)
        st.write(f"Profile completed: **{completion}%**")
        if completion < 100:
            st.info("Complete your student profile to improve scholarship matching.")
    with right:
        st.markdown('<div class="section-heading">Important Information</div>', unsafe_allow_html=True)
        st.markdown("""<div class="announcement">
            <b>📢 Scholarship application support</b><br>
            Keep your academic details and supporting documents ready before applying. Always verify deadlines and requirements with the scholarship provider.
        </div>""", unsafe_allow_html=True)

    st.markdown('<div class="section-heading">Your Overview</div>', unsafe_allow_html=True)
    home_scholarships_df = get_all_scholarships()
    total_sch_count = len(home_scholarships_df) if home_scholarships_df is not None else 0
    if profile and total_sch_count > 0:
        home_grouped = evaluate_scholarships_for_student(
            profile,
            home_scholarships_df,
            uploaded_documents=st.session_state.documents,
            scholarship_docs_map=get_scholarship_documents_map(),
        )
        potential_match_count = len(home_grouped["eligible"]) + len(home_grouped["potentially_eligible"])
    else:
        potential_match_count = "—"

    col1, col2, col3, col4 = st.columns(4)
    metrics = [
        ("🎓", "Scholarships", str(total_sch_count)),
        ("✅", "Potential Matches", str(potential_match_count)),
        ("📄", "Documents Uploaded", str(len(st.session_state.documents))),
        ("📋", "Applications", str(len(st.session_state.applications)))
    ]
    for col, (icon, label, value) in zip([col1, col2, col3, col4], metrics):
        with col:
            st.markdown(f"""<div class="metric-card">
                <div style="font-size:23px;">{icon}</div>
                <div class="metric-value">{value}</div>
                <div class="metric-label">{label}</div>
            </div>""", unsafe_allow_html=True)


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

    scholarships_df = get_all_scholarships()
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
        avatar = "🎓" if role == "assistant" else "👤"
        with st.chat_message(role, avatar=avatar):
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
        '<div class="subtitle">Manage your personal, academic and financial information.</div>',
        unsafe_allow_html=True
    )

    st.write("")

    with st.expander("🔑 Returning Student? Load Saved Profile by Email"):
        lookup_email = st.text_input(
            "Registered Email Address",
            placeholder="Enter the email used during registration",
            key="lookup_student_email",
        )
        if st.button("Load My Saved Profile", key="load_profile_btn"):
            found_student = get_student_by_email(lookup_email)
            if found_student:
                st.session_state.student_id = found_student.get("student_id")
                st.session_state.student_profile = found_student
                st.session_state.profile_saved = True
                db_docs = get_student_documents(st.session_state.student_id)
                if db_docs:
                    st.session_state.documents = db_docs
                db_apps = get_student_applications(st.session_state.student_id)
                if db_apps:
                    st.session_state.applications = db_apps
                st.success("Loaded your saved profile, uploaded documents, and applications!")
                st.rerun()
            else:
                st.warning("No student profile found for that email address.")

    saved = st.session_state.student_profile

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
                placeholder="DD/MM/YYYY"
            )

            email = st.text_input(
                "Email Address *",
                value=saved.get("email", ""),
                placeholder="example@gmail.com"
            )

        with c2:

            mobile = st.text_input(
                "Mobile Number *",
                value=saved.get("mobile", ""),
                placeholder="Enter 10-digit mobile number"
            )

            gender_options = ["Select", "Female", "Male", "Other"]

            gender = st.selectbox(
                "Gender",
                gender_options,
                index=gender_options.index(
                    saved.get("gender", "Select")
                ) if saved.get("gender", "Select") in gender_options else 0
            )

            state_options = [
                "Select", "Andhra Pradesh", "Telangana",
                "Karnataka", "Tamil Nadu", "Maharashtra", "Kerala",
                "Assam", "Arunachal Pradesh", "Manipur", "Meghalaya",
                "Mizoram", "Nagaland", "Sikkim", "Tripura",
                "Delhi", "Gujarat", "Rajasthan", "Uttar Pradesh", "West Bengal",
                "Other"
            ]

            state = st.selectbox(
                "State",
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
                "College Name",
                value=saved.get("college", ""),
                placeholder="Enter your college name"
            )

            university = st.text_input(
                "University",
                value=saved.get("university", ""),
                placeholder="Enter university name"
            )

            course_options = [
                "Select", "B.Tech", "B.Sc", "B.Com",
                "B.A", "BCA", "M.Tech", "M.Sc", "MBA", "Other"
            ]

            course = st.selectbox(
                "Course",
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

            year_options = [
                "Select", "1st Year", "2nd Year",
                "3rd Year", "4th Year", "Other"
            ]

            study_year = st.selectbox(
                "Current Year",
                year_options,
                index=year_options.index(
                    saved.get("study_year", "Select")
                ) if saved.get("study_year", "Select") in year_options else 0
            )

            semester_options = [
                "Select", "1", "2", "3", "4",
                "5", "6", "7", "8"
            ]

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

        with c2:

            category_options = [
                "Select", "General", "OBC",
                "SC", "ST", "EWS", "Other"
            ]

            category = st.selectbox(
                "Category",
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

        submitted = st.form_submit_button(
            "💾 Save Student Profile",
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
                "mother_occupation": mother_occupation.strip()
            }

            success, message = save_profile(data)

            if success:

                st.session_state.student_profile = data
                st.session_state.profile_saved = True
                if st.session_state.get("student_id") and st.session_state.documents:
                    for session_doc in st.session_state.documents:
                        upsert_student_document(st.session_state.student_id, session_doc)

                st.success(message)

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
        '<div class="subtitle">Upload PDF, JPG, or PNG documents. ScholarConnect analyzes document type, extracts available details, and tracks verification status.</div>',
        unsafe_allow_html=True
    )
    st.write("")

    if not st.session_state.get("student_id"):
        st.info(
            "Tip: Save or load your profile on **My Profile** to link uploaded documents permanently to your student account in MySQL."
        )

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
            with st.spinner("Analyzing uploaded document..."):
                analyzed = analyze_uploaded_document(
                    uploaded_file.getvalue(),
                    uploaded_file.name,
                    selected_type=doc_type,
                    student_id=st.session_state.get("student_id"),
                )
                _sync_session_document(analyzed)

            st.success(
                f"{analyzed['name']} analyzed and saved ({analyzed['verification_status']})."
            )
            if "mismatch" in analyzed["verification_status"].lower():
                st.warning(analyzed["verification_notes"])
        else:
            st.error("Please select a file first.")

    st.write("")
    st.markdown('<div class="section-heading">📄 My Uploaded Documents</div>', unsafe_allow_html=True)

    if st.session_state.documents:
        for idx, doc in enumerate(st.session_state.documents):
            with st.container(border=True):
                c1, c2 = st.columns([3, 1.5])
                with c1:
                    st.markdown(f"**{doc.get('name', 'Document')}** — `{doc.get('filename', '')}`")
                    st.write(f"**Detected Type:** {doc.get('detected_type', doc.get('name', 'Unknown'))}")
                    v_status = doc.get("verification_status", "Pending Verification")
                    if "mismatch" in v_status.lower():
                        st.warning(f"**Verification Status:** {v_status}")
                    else:
                        st.info(f"**Verification Status:** {v_status}")
                    if doc.get("verification_notes"):
                        st.caption(doc["verification_notes"])

                    extracted = doc.get("extracted_data") or {}
                    if extracted:
                        summary_items = [f"`{k}`: {v}" for k, v in extracted.items()]
                        st.markdown("**Extracted Information:** " + " | ".join(summary_items))

                with c2:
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
                            )
                            _sync_session_document(analyzed_rep)
                            st.success(f"Replaced {doc.get('name')} successfully.")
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
        scholarships_df = get_all_scholarships()
        sch_docs_map = get_scholarship_documents_map()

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
                if st.button("🔍 Find Scholarships for Me", key="find_scholarships_for_me_btn", type="primary", use_container_width=True):
                    st.session_state.finder_triggered = True
            with action_col2:
                if st.button("🔄 Refresh All-India Catalogue", key="refresh_catalogue_btn", use_container_width=True):
                    with st.spinner("Checking official portals and syncing verified All-India catalogue..."):
                        ok_sync, msg_sync, _ = sync_discovered_scholarships(check_live_portals=True)
                    if ok_sync:
                        st.success(msg_sync)
                        st.session_state.finder_triggered = True
                        scholarships_df = get_all_scholarships()
                        sch_docs_map = get_scholarship_documents_map()
                    else:
                        st.error(msg_sync)

            if scholarships_df.empty:
                st.info("No scholarship records found yet. Click **Refresh All-India Catalogue** to discover official schemes.")
            elif not st.session_state.finder_triggered:
                st.info(
                    f"**{len(scholarships_df)}** verified All-India scholarships are ready in the catalogue. "
                    "Click **Find Scholarships for Me** above to analyze your profile and uploaded documents."
                )
            else:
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

                eligible_list = filter_evaluations(grouped_all["eligible"], selected_filters)
                potential_list = filter_evaluations(grouped_all["potentially_eligible"], selected_filters)
                not_eligible_list = filter_evaluations(grouped_all["not_eligible"], selected_filters)
                st.session_state.matching_scholarships = [item["scholarship"] for item in eligible_list]

                # Summary metrics row
                m1, m2, m3, m4 = st.columns(4)
                summary_cards = [
                    ("📄", "My Uploaded Docs", str(len(st.session_state.documents))),
                    ("✅", "Eligible", str(len(eligible_list))),
                    ("🟡", "Potentially Eligible", str(len(potential_list))),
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

                    with st.container(border=True):
                        st.markdown(
                            f'<span class="status-pill {badge_class}">{badge_label}</span>'
                            f'<span class="status-pill status-pending">Document Readiness: {item["readiness_percent"]:.0f}%</span>'
                            f'<span class="status-pill status-pending">{details["source_type"]}</span>',
                            unsafe_allow_html=True,
                        )
                        st.subheader(f"🎓 {details['scholarship_name']}")
                        st.write(f"**Match Summary:** {item['match_explanation']}")

                        d1, d2 = st.columns(2)
                        with d1:
                            st.write(f"**Provider:** {details['provider']}")
                            st.write(f"**Eligibility Criteria:** {details['eligibility_criteria']}")
                            st.write(f"**Annual Income Limit:** {details['income_limit']}")
                            st.write(f"**Academic Requirements:** {details['academic_requirements']}")
                        with d2:
                            st.write(f"**Scholarship Benefits:** {details['benefits']}")
                            st.write(f"**Application Deadline:** {details['deadline']}")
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

                        if item["verification_notes"]:
                            st.warning("**Conditions Needing Verification:**\n" + "\n".join(f"- {n}" for n in item["verification_notes"]))

                        st.progress(int(item["readiness_percent"]))

                        # 4-status Document Checklist (Requirement 5)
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
                            if item["requires_verification_documents"]:
                                st.markdown("**Requires Verification:**")
                                for rv in item["requires_verification_documents"]:
                                    st.write(f"🔍 {rv['document']} — *{rv['verification_status']}*")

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
                                        )
                                        _sync_session_document(analyzed_inline)
                                        st.success(f"Uploaded {chosen_missing} — refreshing checklist...")
                                        st.rerun()
                                    else:
                                        st.error("Please choose a file first.")

                        # Track Application action
                        if item["category"] in {"Eligible", "Potentially Eligible"}:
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
                                    upsert_application(
                                        st.session_state.student_id,
                                        sch["scholarship_id"],
                                        status="Interested",
                                        remarks=app_entry["remarks"],
                                    )
                                st.success(f"Added '{details['scholarship_name']}' to My Applications!")

                tab_eligible, tab_potential, tab_not_eligible, tab_missing, tab_docs = st.tabs([
                    f"✅ Eligible ({len(eligible_list)})",
                    f"🟡 Potentially Eligible ({len(potential_list)})",
                    f"❌ Not Eligible ({len(not_eligible_list)})",
                    "📋 Additional Document Checklist",
                    f"📄 My Uploaded Documents ({len(st.session_state.documents)})",
                ])

                with tab_eligible:
                    if eligible_list:
                        for item in eligible_list:
                            _render_scholarship_card(item, "status-eligible", "Eligible", "elig")
                    else:
                        st.info(
                            "No scholarships fall into Eligible for the current filters/profile. "
                            "Check **Potentially Eligible** to see schemes awaiting additional details or verification."
                        )

                with tab_potential:
                    if potential_list:
                        for item in potential_list:
                            _render_scholarship_card(item, "status-potential", "Potentially Eligible", "pot")
                    else:
                        st.info("No scholarships in the Potentially Eligible category for the current filters.")

                with tab_not_eligible:
                    if not_eligible_list:
                        for item in not_eligible_list:
                            _render_scholarship_card(item, "status-ineligible", "Not Eligible", "notelig")
                    else:
                        st.success("You did not fail mandatory criteria on any listed scholarship.")

                with tab_missing:
                    st.markdown('<div class="section-heading">Additional Document Checklist Across Matching Scholarships</div>', unsafe_allow_html=True)
                    rec_items = eligible_list + potential_list
                    if not rec_items:
                        st.info("No Eligible or Potentially Eligible scholarships found to analyze document gaps.")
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
                        for doc in st.session_state.documents:
                            with st.container(border=True):
                                st.write(
                                    f"**{doc.get('name')}** (`{doc.get('filename')}`) — "
                                    f"Detected: `{doc.get('detected_type', doc.get('name'))}` — "
                                    f"Status: **{doc.get('verification_status', 'Pending Verification')}**"
                                )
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
        if db_apps:
            st.session_state.applications = db_apps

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

    with admin_tabs[1]:
        docs_df = get_all_student_documents_admin(selected_student_id)
        if docs_df.empty:
            st.info("No student documents uploaded yet.")
        else:
            st.dataframe(docs_df, use_container_width=True, hide_index=True)

    with admin_tabs[2]:
        matches_df = get_student_matches_admin(selected_student_id)
        if not matches_df.empty:
            st.dataframe(matches_df, use_container_width=True, hide_index=True)
        elif selected_student_id:
            # Compute live recommendations on demand if not yet persisted for this student
            student_row = students_df[students_df["student_id"] == selected_student_id].iloc[0].to_dict()
            live_eval = evaluate_scholarships_for_student(
                student_row,
                get_all_scholarships(),
                uploaded_documents=get_student_documents(selected_student_id),
                scholarship_docs_map=get_scholarship_documents_map(),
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