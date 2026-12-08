
import os
import re
import streamlit as st
import mysql.connector
from mysql.connector import Error

# These two files must be in the same folder as app.py
from database import get_all_scholarships
from eligibility import check_eligibility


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

    connection = get_database()

    if connection is None:
        return False, "Database unavailable. Please check your connection."

    cursor = None

    try:
        cursor = connection.cursor()

        query = """
            INSERT INTO students (
                full_name, dob, email, mobile, gender, state, city,
                college, university, course, branch, study_year,
                semester, cgpa, percentage, family_income, category,
                father_occupation, mother_occupation
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
        """

        values = (
            data["full_name"],
            data["dob"],
            data["email"],
            data["mobile"],
            data["gender"],
            data["state"],
            data["city"],
            data["college"],
            data["university"],
            data["course"],
            data["branch"],
            data["study_year"],
            data["semester"],
            data["cgpa"],
            data["percentage"],
            data["family_income"],
            data["category"],
            data["father_occupation"],
            data["mother_occupation"]
        )

        cursor.execute(query, values)
        connection.commit()

        return True, "Student profile successfully saved to MySQL!"

    except Error as e:
        return False, f"Database error: {e}"

    finally:
        if cursor is not None:
            cursor.close()

        connection.close()


# --------------------------------------------------
# 5. SESSION STATE
# --------------------------------------------------

if "student_profile" not in st.session_state:
    st.session_state.student_profile = {}

if "profile_saved" not in st.session_state:
    st.session_state.profile_saved = False

if "documents" not in st.session_state:
    st.session_state.documents = []

if "applications" not in st.session_state:
    st.session_state.applications = []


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
    col1, col2, col3, col4 = st.columns(4)
    metrics = [
        ("🎓", "Scholarships", "—"),
        ("✅", "Potential Matches", "—"),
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

    st.markdown('<div class="main-title">🤖 Scholarship Help Desk</div>', unsafe_allow_html=True)
    st.markdown('<div class="subtitle">Guidance for scholarship applications, eligibility and required documents.</div>', unsafe_allow_html=True)
    st.write("")
    st.info("This is a guided help section. A live generative AI assistant can be connected later using an AI provider API key.")

    help_topics = {
        "How do I apply for a scholarship?": "1. Open Scholarship Finder and review the available schemes.\n2. Check the eligibility conditions carefully.\n3. Prepare the documents requested by the scholarship provider.\n4. Complete the official application form on the provider's website.\n5. Save your application reference number and monitor updates.",
        "What documents may be required?": "Commonly requested documents may include an Aadhaar or other identity proof, income certificate, caste/category certificate where applicable, previous examination marksheets, bonafide/student certificate, bank details and a photograph. Requirements differ by scheme, so verify the official checklist.",
        "How can I check my eligibility?": "Complete your student profile first. Then open Scholarship Finder and compare your academic, income, course, state and category details with each scholarship's published criteria.",
        "How do I track my application?": "Open My Applications to view any application records currently saved in ScholarConnect. For applications submitted on an external government portal, use that portal's application ID to check the latest official status.",
        "What if I do not meet a condition?": "Do not submit incorrect information. Review other scholarships with different eligibility conditions, and contact the scheme coordinator if any published criterion is unclear."
    }
    topic = st.selectbox("Choose a question", list(help_topics.keys()))
    if st.button("Get guidance", type="primary"):
        st.markdown("#### Guidance")
        st.write(help_topics[topic])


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
                "Karnataka", "Tamil Nadu", "Maharashtra",
                "Kerala", "Other"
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

                st.success(message)

            else:
                st.error(message)


# --------------------------------------------------
# 9. DOCUMENT UPLOAD PAGE
# --------------------------------------------------

elif menu == "Document Upload":

    st.markdown(
        '<div class="main-title">Document Management</div>',
        unsafe_allow_html=True
    )

    st.write(
        "Upload the documents required for scholarship applications."
    )

    document_types = [
        "Income Certificate",
        "Caste Certificate",
        "Previous Marksheet",
        "Bonafide Certificate",
        "Bank Account Proof",
        "Other"
    ]

    doc_type = st.selectbox(
        "Select Document Type",
        document_types
    )

    uploaded_file = st.file_uploader(
        "Choose a document",
        type=["pdf", "png", "jpg", "jpeg"]
    )

    if st.button("Upload Document"):

        if uploaded_file is not None:

            st.session_state.documents.append({
                "name": doc_type,
                "filename": uploaded_file.name
            })

            st.success(
                f"{doc_type} uploaded for this session."
            )

        else:
            st.error("Please select a file first.")

    st.subheader("Uploaded Documents")

    if st.session_state.documents:

        for doc in st.session_state.documents:
            st.write(
                f"✅ {doc['name']} — {doc['filename']}"
            )

    else:
        st.info("No documents uploaded yet.")


# --------------------------------------------------
# 10. SCHOLARSHIP FINDER PAGE
# --------------------------------------------------

elif menu == "Scholarship Finder":

    st.markdown(
        '<div class="main-title">Smart Scholarship Finder</div>',
        unsafe_allow_html=True
    )

    st.write(
        "Discover scholarships based on your academic, "
        "financial and personal profile."
    )

    student = st.session_state.student_profile

    if not student:

        st.warning(
            "Please complete and save your student profile first."
        )

    elif (
        not student.get("cgpa")
        or not student.get("family_income")
        or student.get("state") == "Select"
        or student.get("category") == "Select"
        or student.get("course") == "Select"
    ):

        st.warning(
            "Please complete your CGPA, family income, state, "
            "category and course details in My Profile."
        )

    else:

        st.subheader("Your Eligibility Results")

        if st.button("🔍 Find Matching Scholarships"):

            with st.spinner("Checking scholarship eligibility..."):

                scholarships_df = get_all_scholarships()

                if scholarships_df is None:

                    st.error(
                        "Could not connect to the scholarship database. "
                        "Please check your database connection."
                    )

                elif scholarships_df.empty:

                    st.info(
                        "No scholarship records are available yet. "
                        "Scholarship information will appear here "
                        "after records are added to the database."
                    )

                else:

                    scholarship_records = scholarships_df.to_dict(
                        orient="records"
                    )

                    eligible_scholarships = []
                    ineligible_scholarships = []

                    for scholarship in scholarship_records:

                        result = check_eligibility(
                            student,
                            scholarship
                        )

                        if result["eligible"]:

                            eligible_scholarships.append(
                                scholarship
                            )

                        else:

                            ineligible_scholarships.append(
                                (scholarship, result["reasons"])
                            )

                    st.session_state.matching_scholarships = (
                        eligible_scholarships
                    )

                    if eligible_scholarships:

                        st.success(
                            f"{len(eligible_scholarships)} "
                            "potential scholarship match(es) found!"
                        )

                        for index, scholarship in enumerate(
                            eligible_scholarships, start=1
                        ):

                            with st.container(border=True):

                                st.subheader(
                                    f"🎓 {scholarship.get('scholarship_name', 'Scholarship')}"
                                )

                                st.write(
                                    "**Provider:**",
                                    scholarship.get("provider") or "Not specified"
                                )

                                st.write(
                                    "**Maximum Family Income:** ₹",
                                    scholarship.get("max_family_income") or "Not specified"
                                )

                                st.write(
                                    "**Minimum CGPA:**",
                                    scholarship.get("min_cgpa") or "Not specified"
                                )

                                st.write(
                                    "**Deadline:**",
                                    scholarship.get("deadline") or "Not specified"
                                )

                                st.write(
                                    "**Description:**",
                                    scholarship.get("description") or "No description available."
                                )

                                st.info(
                                    "You appear to meet the listed eligibility "
                                    "conditions. This is a preliminary match, "
                                    "not official scholarship approval."
                                )

                    else:

                        st.warning(
                            "No scholarships currently match all "
                            "the listed eligibility conditions."
                        )

                    if ineligible_scholarships:

                        with st.expander(
                            "View scholarships and unmatched conditions"
                        ):

                            for scholarship, reasons in ineligible_scholarships:

                                st.markdown(
                                    f"**{scholarship.get('scholarship_name', 'Scholarship')}**"
                                )

                                for reason in reasons:
                                    st.write(f"• {reason}")

                                st.divider()


# --------------------------------------------------
# 11. APPLICATION TRACKING PAGE
# --------------------------------------------------

elif menu == "My Applications":

    st.markdown(
        '<div class="main-title">My Applications</div>',
        unsafe_allow_html=True
    )

    st.write(
        "Track your scholarship application progress."
    )

    if st.session_state.applications:

        for application in st.session_state.applications:
            st.write(application)

    else:

        st.info(
            "No applications have been added yet."
        )


# --------------------------------------------------
# 12. ADMIN DASHBOARD
# --------------------------------------------------

elif menu == "Admin Dashboard":

    st.markdown(
        '<div class="main-title">Admin Dashboard</div>',
        unsafe_allow_html=True
    )

    st.write(
        "Scholarship coordinator management panel."
    )

    connection = get_database()

    if connection is not None:

        cursor = None

        try:

            cursor = connection.cursor()

            cursor.execute(
                "SELECT COUNT(*) FROM students"
            )

            student_count = cursor.fetchone()[0]

            cursor.execute(
                "SELECT COUNT(*) FROM scholarships"
            )

            scholarship_count = cursor.fetchone()[0]

            col1, col2 = st.columns(2)

            col1.metric(
                "Student Profiles",
                student_count
            )

            col2.metric(
                "Scholarship Records",
                scholarship_count
            )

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