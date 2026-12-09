import json
import os
from datetime import datetime
import mysql.connector
from mysql.connector import Error
import pandas as pd
import streamlit as st


# ---------------------------------------
# 1. DATABASE CONNECTION
# ---------------------------------------

def get_database():
    try:
        connection = mysql.connector.connect(
            host=os.getenv("DB_HOST", "localhost"),
            user=os.getenv("DB_USER", "root"),
            password=os.getenv("DB_PASSWORD", "170308"),
            database=os.getenv("DB_NAME", "scholarship_portal"),
        )
        return connection
    except mysql.connector.Error as error:
        try:
            st.error(f"Database connection failed: {error}")
        except Exception:
            print(f"Database connection failed: {error}")
        return None


def _get_existing_columns(cursor, table_name):
    cursor.execute(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s
        """,
        (table_name,),
    )
    return {row[0] for row in cursor.fetchall()}


# ---------------------------------------
# 2. SCHEMA EXTENSION (ADDITIVE & SAFE)
# ---------------------------------------

def ensure_schema_extensions():
    """Safely add non-destructive analysis/recommendation columns and scholarship_matches table."""
    connection = get_database()
    if connection is None:
        return False, "Database unavailable."

    cursor = None
    try:
        cursor = connection.cursor()

        scholarship_cols = _get_existing_columns(cursor, "scholarships")
        scholarship_additions = [
            ("minimum_percentage", "DECIMAL(5,2) DEFAULT NULL"),
            ("eligible_branch", "VARCHAR(150) DEFAULT NULL"),
            ("eligible_study_year", "VARCHAR(50) DEFAULT NULL"),
            ("eligible_semester", "VARCHAR(50) DEFAULT NULL"),
            ("gender_requirement", "VARCHAR(30) DEFAULT NULL"),
            ("benefits", "TEXT DEFAULT NULL"),
            ("official_link", "VARCHAR(500) DEFAULT NULL"),
            ("other_conditions", "TEXT DEFAULT NULL"),
            ("is_verified", "TINYINT(1) DEFAULT 0"),
            ("source_type", "VARCHAR(100) DEFAULT NULL"),
            ("scholarship_scope", "VARCHAR(50) DEFAULT 'All India'"),
            ("tags", "VARCHAR(255) DEFAULT NULL"),
            ("education_level", "VARCHAR(100) DEFAULT NULL"),
            ("disability_requirement", "VARCHAR(20) DEFAULT 'No'"),
            ("last_synced_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP"),
        ]
        for col_name, col_def in scholarship_additions:
            if col_name not in scholarship_cols:
                cursor.execute(f"ALTER TABLE scholarships ADD COLUMN {col_name} {col_def}")

        document_cols = _get_existing_columns(cursor, "documents")
        document_additions = [
            ("detected_type", "VARCHAR(100) DEFAULT NULL"),
            ("extracted_text", "MEDIUMTEXT DEFAULT NULL"),
            ("extracted_data", "TEXT DEFAULT NULL"),
            ("verification_status", "VARCHAR(60) DEFAULT 'Pending Verification'"),
            ("verification_notes", "TEXT DEFAULT NULL"),
            ("updated_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
        ]
        for col_name, col_def in document_additions:
            if col_name not in document_cols:
                cursor.execute(f"ALTER TABLE documents ADD COLUMN {col_name} {col_def}")

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS scholarship_matches (
                match_id INT NOT NULL AUTO_INCREMENT,
                student_id INT NOT NULL,
                scholarship_id INT NOT NULL,
                match_category VARCHAR(40) NOT NULL,
                eligibility_reasons TEXT,
                available_documents TEXT,
                missing_documents TEXT,
                readiness_percent DECIMAL(5,2) DEFAULT 0.00,
                evaluated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                PRIMARY KEY (match_id),
                UNIQUE KEY uq_student_scholarship (student_id, scholarship_id),
                CONSTRAINT fk_matches_student FOREIGN KEY (student_id)
                    REFERENCES students (student_id) ON DELETE CASCADE,
                CONSTRAINT fk_matches_scholarship FOREIGN KEY (scholarship_id)
                    REFERENCES scholarships (scholarship_id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS scholarship_eligibility_rules (
                rule_id INT NOT NULL AUTO_INCREMENT,
                scholarship_id INT NOT NULL,
                rule_field VARCHAR(80) NOT NULL,
                rule_operator VARCHAR(20) NOT NULL,
                rule_value VARCHAR(255) NOT NULL,
                is_mandatory TINYINT(1) DEFAULT 1,
                description VARCHAR(255) DEFAULT NULL,
                PRIMARY KEY (rule_id),
                KEY idx_rules_scholarship (scholarship_id),
                CONSTRAINT fk_rules_scholarship FOREIGN KEY (scholarship_id)
                    REFERENCES scholarships (scholarship_id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS discovery_sources (
                source_id INT NOT NULL AUTO_INCREMENT,
                source_name VARCHAR(150) NOT NULL,
                source_type VARCHAR(100) NOT NULL,
                portal_url VARCHAR(300) NOT NULL,
                sync_mode VARCHAR(120) DEFAULT NULL,
                status_note TEXT DEFAULT NULL,
                records_count INT DEFAULT 0,
                last_synced_at VARCHAR(40) DEFAULT NULL,
                PRIMARY KEY (source_id),
                UNIQUE KEY uq_source_name (source_name)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
            """
        )

        connection.commit()
        return True, "Schema verified and updated."
    except Error as error:
        return False, f"Schema update failed: {error}"
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


# ---------------------------------------
# 3. FETCH ALL SCHOLARSHIPS & STUDENTS
# ---------------------------------------

def get_all_scholarships():
    connection = get_database()
    if connection is None:
        return pd.DataFrame()

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM scholarships ORDER BY scholarship_id ASC")
        records = cursor.fetchall()
        return pd.DataFrame(records)
    except mysql.connector.Error as error:
        try:
            st.error(f"Error fetching scholarships: {error}")
        except Exception:
            print(f"Error fetching scholarships: {error}")
        return pd.DataFrame()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_all_students():
    connection = get_database()
    if connection is None:
        return pd.DataFrame()

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM students ORDER BY student_id DESC")
        records = cursor.fetchall()
        return pd.DataFrame(records)
    except mysql.connector.Error as error:
        try:
            st.error(f"Error fetching students: {error}")
        except Exception:
            print(f"Error fetching students: {error}")
        return pd.DataFrame()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


# ---------------------------------------
# 4. STUDENT PROFILE HELPERS
# ---------------------------------------

def _parse_dob_for_mysql(dob_text):
    text = (dob_text or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _to_float_or_none(value):
    text = str(value or "").replace(",", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def save_student_profile_record(data, student_id=None):
    """Insert or update a student profile in MySQL and return (success, message, student_id)."""
    connection = get_database()
    if connection is None:
        return False, "Database unavailable. Please check your connection.", None

    cursor = None
    try:
        cursor = connection.cursor()
        dob_sql = _parse_dob_for_mysql(data.get("dob"))
        cgpa_val = _to_float_or_none(data.get("cgpa"))
        pct_val = _to_float_or_none(data.get("percentage"))
        income_val = _to_float_or_none(data.get("family_income") or data.get("annual_income")) or 0.0

        cols = _get_existing_columns(cursor, "students")
        has_annual = "annual_income" in cols
        has_family = "family_income" in cols

        # Reuse existing record if email matches and no student_id provided
        if student_id is None and data.get("email"):
            cursor.execute("SELECT student_id FROM students WHERE email = %s LIMIT 1", (data["email"].strip(),))
            existing = cursor.fetchone()
            if existing:
                student_id = existing[0]

        if student_id is not None:
            set_clauses = [
                "full_name = %s",
                "dob = %s",
                "email = %s",
                "mobile = %s",
                "gender = %s",
                "state = %s",
                "city = %s",
                "college = %s",
                "university = %s",
                "course = %s",
                "branch = %s",
                "study_year = %s",
                "semester = %s",
                "cgpa = %s",
                "percentage = %s",
                "category = %s",
                "father_occupation = %s",
                "mother_occupation = %s",
            ]
            values = [
                data["full_name"],
                dob_sql,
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
                cgpa_val,
                pct_val,
                data["category"],
                data["father_occupation"],
                data["mother_occupation"],
            ]
            if has_annual:
                set_clauses.append("annual_income = %s")
                values.append(income_val)
            if has_family:
                set_clauses.append("family_income = %s")
                values.append(income_val)

            values.append(student_id)
            cursor.execute(f"UPDATE students SET {', '.join(set_clauses)} WHERE student_id = %s", tuple(values))
            connection.commit()
            return True, "Student profile successfully updated in MySQL!", student_id

        insert_cols = [
            "full_name", "dob", "email", "mobile", "gender", "state", "city",
            "college", "university", "course", "branch", "study_year",
            "semester", "cgpa", "percentage", "category",
            "father_occupation", "mother_occupation",
        ]
        values = [
            data["full_name"],
            dob_sql,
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
            cgpa_val,
            pct_val,
            data["category"],
            data["father_occupation"],
            data["mother_occupation"],
        ]
        if has_annual:
            insert_cols.append("annual_income")
            values.append(income_val)
        if has_family:
            insert_cols.append("family_income")
            values.append(income_val)

        placeholders = ", ".join(["%s"] * len(insert_cols))
        cursor.execute(
            f"INSERT INTO students ({', '.join(insert_cols)}) VALUES ({placeholders})",
            tuple(values),
        )
        connection.commit()
        return True, "Student profile successfully saved to MySQL!", cursor.lastrowid
    except Error as error:
        return False, f"Database error: {error}", None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def _normalize_student_row(row):
    if not row:
        return {}
    profile = dict(row)
    if profile.get("dob") is not None:
        profile["dob"] = str(profile["dob"])
    income = profile.get("family_income")
    if income in (None, 0, 0.0) and profile.get("annual_income") is not None:
        income = profile.get("annual_income")
    profile["family_income"] = str(int(float(income))) if income is not None else ""
    profile["cgpa"] = str(profile["cgpa"]) if profile.get("cgpa") is not None else ""
    profile["percentage"] = str(profile["percentage"]) if profile.get("percentage") is not None else ""
    return profile


def get_student_by_email(email):
    connection = get_database()
    if connection is None or not (email or "").strip():
        return {}
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM students WHERE email = %s LIMIT 1", (email.strip(),))
        return _normalize_student_row(cursor.fetchone())
    except Error:
        return {}
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_student_by_id(student_id):
    connection = get_database()
    if connection is None or not student_id:
        return {}
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM students WHERE student_id = %s LIMIT 1", (student_id,))
        return _normalize_student_row(cursor.fetchone())
    except Error:
        return {}
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


# ---------------------------------------
# 5. DOCUMENT PERSISTENCE HELPERS
# ---------------------------------------

def upsert_student_document(student_id, doc_info):
    """Save or replace an analyzed student document in MySQL `documents` table."""
    if not student_id:
        return False, "No student_id available.", None

    connection = get_database()
    if connection is None:
        return False, "Database unavailable.", None

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        doc_type = doc_info.get("name") or doc_info.get("document_type") or "Other"
        extracted_json = json.dumps(doc_info.get("extracted_data") or {}, ensure_ascii=False)

        cursor.execute(
            "SELECT document_id, file_path FROM documents WHERE student_id = %s AND document_type = %s LIMIT 1",
            (student_id, doc_type),
        )
        existing = cursor.fetchone()

        if existing:
            cursor.execute(
                """
                UPDATE documents
                SET file_name = %s,
                    file_path = %s,
                    upload_status = %s,
                    detected_type = %s,
                    extracted_text = %s,
                    extracted_data = %s,
                    verification_status = %s,
                    verification_notes = %s
                WHERE document_id = %s
                """,
                (
                    doc_info.get("filename"),
                    doc_info.get("file_path"),
                    "Replaced",
                    doc_info.get("detected_type"),
                    doc_info.get("extracted_text"),
                    extracted_json,
                    doc_info.get("verification_status"),
                    doc_info.get("verification_notes"),
                    existing["document_id"],
                ),
            )
            connection.commit()
            return True, "Document replaced and updated in database.", existing["document_id"]

        cursor.execute(
            """
            INSERT INTO documents (
                student_id, document_type, file_name, file_path, upload_status,
                detected_type, extracted_text, extracted_data, verification_status, verification_notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                student_id,
                doc_type,
                doc_info.get("filename"),
                doc_info.get("file_path"),
                "Uploaded",
                doc_info.get("detected_type"),
                doc_info.get("extracted_text"),
                extracted_json,
                doc_info.get("verification_status"),
                doc_info.get("verification_notes"),
            ),
        )
        connection.commit()
        return True, "Document saved to database.", cursor.lastrowid
    except Error as error:
        return False, f"Database error saving document: {error}", None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_student_documents(student_id):
    if not student_id:
        return []
    connection = get_database()
    if connection is None:
        return []

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT * FROM documents WHERE student_id = %s ORDER BY uploaded_at DESC, document_id DESC",
            (student_id,),
        )
        rows = cursor.fetchall()
        results = []
        for row in rows:
            parsed_data = {}
            if row.get("extracted_data"):
                try:
                    parsed_data = json.loads(row["extracted_data"])
                except (TypeError, json.JSONDecodeError):
                    parsed_data = {}
            results.append({
                "document_id": row.get("document_id"),
                "name": row.get("document_type"),
                "filename": row.get("file_name"),
                "file_path": row.get("file_path"),
                "upload_status": row.get("upload_status"),
                "detected_type": row.get("detected_type") or row.get("document_type"),
                "extracted_text": row.get("extracted_text") or "",
                "extracted_data": parsed_data,
                "verification_status": row.get("verification_status") or "Pending Verification",
                "verification_notes": row.get("verification_notes") or "",
                "uploaded_at": str(row.get("uploaded_at") or ""),
            })
        return results
    except Error:
        return []
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


# ---------------------------------------
# 6. SCHOLARSHIP & DOCUMENT RULES HELPERS
# ---------------------------------------

def get_scholarship_documents_map():
    """Return {scholarship_id: [ {document_name, is_mandatory}, ... ]}."""
    connection = get_database()
    if connection is None:
        return {}

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT scholarship_id, document_name, is_mandatory FROM scholarship_documents ORDER BY requirement_id ASC")
        mapping = {}
        for row in cursor.fetchall():
            sid = row["scholarship_id"]
            mapping.setdefault(sid, []).append({
                "document_name": row["document_name"],
                "is_mandatory": bool(row.get("is_mandatory", 1)),
            })
        return mapping
    except Error:
        return {}
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def save_verified_scholarship(scholarship_data, required_documents_list):
    """Save a verified scholarship and its required documents to MySQL."""
    connection = get_database()
    if connection is None:
        return False, "Database unavailable.", None

    cursor = None
    try:
        cursor = connection.cursor()
        req_text = ", ".join(doc.strip() for doc in required_documents_list if doc.strip())
        cursor.execute(
            """
            INSERT INTO scholarships (
                scholarship_name, provider, state, category, course_level,
                minimum_cgpa, minimum_percentage, maximum_family_income, scholarship_amount,
                deadline, description, required_documents, eligible_branch,
                eligible_study_year, eligible_semester, gender_requirement,
                benefits, official_link, other_conditions, is_verified
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                scholarship_data["scholarship_name"],
                scholarship_data.get("provider"),
                scholarship_data.get("state") or "All",
                scholarship_data.get("category") or "All",
                scholarship_data.get("course_level") or "All",
                _to_float_or_none(scholarship_data.get("minimum_cgpa")),
                _to_float_or_none(scholarship_data.get("minimum_percentage")),
                _to_float_or_none(scholarship_data.get("maximum_family_income")),
                _to_float_or_none(scholarship_data.get("scholarship_amount")),
                scholarship_data.get("deadline") or None,
                scholarship_data.get("description"),
                req_text,
                scholarship_data.get("eligible_branch") or "All",
                scholarship_data.get("eligible_study_year") or "All",
                scholarship_data.get("eligible_semester") or "All",
                scholarship_data.get("gender_requirement") or "All",
                scholarship_data.get("benefits"),
                scholarship_data.get("official_link"),
                scholarship_data.get("other_conditions"),
                1 if scholarship_data.get("is_verified", True) else 0,
            ),
        )
        scholarship_id = cursor.lastrowid

        for doc_name in required_documents_list:
            clean_doc = doc_name.strip()
            if clean_doc:
                cursor.execute(
                    "INSERT INTO scholarship_documents (scholarship_id, document_name, is_mandatory) VALUES (%s, %s, %s)",
                    (scholarship_id, clean_doc, 1),
                )

        connection.commit()
        return True, "Scholarship saved successfully.", scholarship_id
    except Error as error:
        return False, f"Error saving scholarship: {error}", None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


VERIFIED_PUBLIC_SCHOLARSHIPS = [
    {
        "scholarship_name": "PM-USP Central Sector Scheme of Scholarships for College and University Students",
        "provider": "Department of Higher Education, Ministry of Education, Govt. of India",
        "state": "All",
        "category": "All",
        "course_level": "All",
        "minimum_cgpa": None,
        "minimum_percentage": 80.0,
        "maximum_family_income": 450000.0,
        "scholarship_amount": 12000.0,
        "deadline": None,
        "description": (
            "Merit-cum-means central scholarship for students above the 80th percentile in Class XII "
            "pursuing regular undergraduate or postgraduate courses in recognized institutions."
        ),
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "benefits": "₹12,000/year for first 3 years of graduation; ₹20,000/year at PG level & 4th/5th year of technical/integrated courses (via DBT).",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Requires Class XII score above 80th percentile of respective board and regular (non-distance) course enrollment. Verify current academic cycle deadline on NSP.",
        "is_verified": 1,
        "required_docs": [
            "Aadhaar Card",
            "Income Certificate",
            "Previous Marksheet",
            "Bonafide Certificate",
            "Bank Passbook",
        ],
    },
    {
        "scholarship_name": "AICTE Pragati Scholarship Scheme for Girl Students",
        "provider": "All India Council for Technical Education (AICTE)",
        "state": "All",
        "category": "All",
        "course_level": "B.Tech",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 800000.0,
        "scholarship_amount": 50000.0,
        "deadline": None,
        "description": (
            "Technical education scholarship supporting meritorious girl students admitted to 1st year "
            "(or 2nd year lateral entry) of Degree or Diploma programs in AICTE-approved institutions."
        ),
        "eligible_branch": "All",
        "eligible_study_year": "1st Year",
        "eligible_semester": "All",
        "gender_requirement": "Female",
        "benefits": "₹50,000 per annum via DBT (up to 4 years for degree / 3 years for diploma) for tuition fees, books, equipment, and laptop/software.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Only female students admitted to 1st year (or 2nd year via lateral entry) in AICTE-approved institutions; maximum 2 girl children per family. Verify cycle deadline on NSP/AICTE.",
        "is_verified": 1,
        "required_docs": [
            "Aadhaar Card",
            "Income Certificate",
            "Previous Marksheet",
            "Bonafide Certificate",
            "Bank Passbook",
            "Admission Letter",
            "Tuition Fee Receipt",
        ],
    },
    {
        "scholarship_name": "AICTE Saksham Scholarship Scheme for Specially-Abled Students",
        "provider": "All India Council for Technical Education (AICTE)",
        "state": "All",
        "category": "All",
        "course_level": "B.Tech",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 800000.0,
        "scholarship_amount": 50000.0,
        "deadline": None,
        "description": (
            "Encouragement scheme for specially-abled students (minimum 40% disability) admitted to "
            "1st year or 2nd year lateral entry of Degree/Diploma technical courses in AICTE-approved institutions."
        ),
        "eligible_branch": "All",
        "eligible_study_year": "1st Year",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "benefits": "₹50,000 per annum via DBT towards tuition fees, books, stationery, and assistive learning support.",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Requires valid Disability Certificate (>= 40% disability) / UDID card and admission through Centralized Admission Process in an AICTE-approved institution.",
        "is_verified": 1,
        "required_docs": [
            "Aadhaar Card",
            "Income Certificate",
            "Previous Marksheet",
            "Bonafide Certificate",
            "Bank Passbook",
            "Disability Certificate",
            "Admission Letter",
            "Tuition Fee Receipt",
        ],
    },
    {
        "scholarship_name": "Post-Matric Scholarship for Scheduled Caste (SC) Students",
        "provider": "Ministry of Social Justice and Empowerment, Govt. of India",
        "state": "All",
        "category": "SC",
        "course_level": "All",
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": 250000.0,
        "scholarship_amount": None,
        "deadline": None,
        "description": (
            "Centrally sponsored post-matric financial assistance scheme for SC students pursuing recognized "
            "post-matriculation / post-secondary courses."
        ),
        "eligible_branch": "All",
        "eligible_study_year": "All",
        "eligible_semester": "All",
        "gender_requirement": "All",
        "benefits": "Compulsory non-refundable tuition/course fee reimbursement and academic maintenance allowance via DBT (exact amount varies by course group).",
        "official_link": "https://scholarships.gov.in",
        "other_conditions": "Must belong to Scheduled Caste (SC) category with valid Caste Certificate and OTR on National Scholarship Portal. Verify state/NSP cycle deadline.",
        "is_verified": 1,
        "required_docs": [
            "Aadhaar Card",
            "Income Certificate",
            "Caste Certificate",
            "Previous Marksheet",
            "Bonafide Certificate",
            "Bank Passbook",
        ],
    },
]


def sync_discovered_scholarships(check_live_portals=False):
    """Automatically discover and sync All-India verified scholarships into MySQL."""
    from discovery_service import discover_all_india_scholarships

    catalogue, source_statuses = discover_all_india_scholarships(check_live_portals=check_live_portals)
    connection = get_database()
    if connection is None:
        return False, "Database unavailable.", []

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        synced_count = 0

        for item in catalogue:
            name = item["scholarship_name"]
            req_docs = item.get("required_docs") or []
            req_text = ", ".join(d.strip() for d in req_docs if d.strip())
            tags_text = ", ".join(item.get("tags") or [])

            cursor.execute(
                "SELECT scholarship_id FROM scholarships WHERE scholarship_name = %s LIMIT 1",
                (name,),
            )
            existing = cursor.fetchone()

            fields_tuple = (
                item.get("provider"),
                item.get("state") or "All",
                item.get("category") or "All",
                item.get("course_level") or "All",
                _to_float_or_none(item.get("minimum_cgpa")),
                _to_float_or_none(item.get("minimum_percentage")),
                _to_float_or_none(item.get("maximum_family_income")),
                _to_float_or_none(item.get("scholarship_amount")),
                item.get("deadline") or None,
                item.get("description"),
                req_text,
                item.get("eligible_branch") or "All",
                item.get("eligible_study_year") or "All",
                item.get("eligible_semester") or "All",
                item.get("gender_requirement") or "All",
                item.get("benefits"),
                item.get("official_link"),
                item.get("other_conditions"),
                1 if item.get("is_verified", True) else 0,
                item.get("source_type"),
                item.get("scholarship_scope") or "All India",
                tags_text,
                item.get("education_level") or "All",
                item.get("disability_requirement") or "No",
                now_ts,
            )

            if existing:
                scholarship_id = existing["scholarship_id"]
                cursor.execute(
                    """
                    UPDATE scholarships
                    SET provider=%s, state=%s, category=%s, course_level=%s,
                        minimum_cgpa=%s, minimum_percentage=%s, maximum_family_income=%s,
                        scholarship_amount=%s, deadline=%s, description=%s, required_documents=%s,
                        eligible_branch=%s, eligible_study_year=%s, eligible_semester=%s,
                        gender_requirement=%s, benefits=%s, official_link=%s, other_conditions=%s,
                        is_verified=%s, source_type=%s, scholarship_scope=%s, tags=%s,
                        education_level=%s, disability_requirement=%s, last_synced_at=%s
                    WHERE scholarship_id=%s
                    """,
                    fields_tuple + (scholarship_id,),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO scholarships (
                        scholarship_name, provider, state, category, course_level,
                        minimum_cgpa, minimum_percentage, maximum_family_income, scholarship_amount,
                        deadline, description, required_documents, eligible_branch,
                        eligible_study_year, eligible_semester, gender_requirement,
                        benefits, official_link, other_conditions, is_verified,
                        source_type, scholarship_scope, tags, education_level,
                        disability_requirement, last_synced_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (name,) + fields_tuple,
                )
                scholarship_id = cursor.lastrowid

            # Sync required documents for this scholarship
            cursor.execute("DELETE FROM scholarship_documents WHERE scholarship_id = %s", (scholarship_id,))
            for doc_name in req_docs:
                clean_doc = doc_name.strip()
                if clean_doc:
                    cursor.execute(
                        "INSERT INTO scholarship_documents (scholarship_id, document_name, is_mandatory) VALUES (%s, %s, 1)",
                        (scholarship_id, clean_doc),
                    )

            # Sync structured eligibility rules for this scholarship
            cursor.execute("DELETE FROM scholarship_eligibility_rules WHERE scholarship_id = %s", (scholarship_id,))
            rules = []
            if item.get("minimum_cgpa") is not None:
                rules.append(("cgpa", ">=", str(item["minimum_cgpa"]), 1, f"Minimum CGPA {item['minimum_cgpa']}"))
            if item.get("minimum_percentage") is not None:
                rules.append(("percentage", ">=", str(item["minimum_percentage"]), 1, f"Minimum Percentage {item['minimum_percentage']}%"))
            if item.get("maximum_family_income") is not None:
                rules.append(("annual_income", "<=", str(item["maximum_family_income"]), 1, f"Max Annual Family Income ₹{item['maximum_family_income']}"))
            if item.get("state") and str(item["state"]).lower() != "all":
                rules.append(("state", "in", str(item["state"]), 1, f"State/Domicile: {item['state']}"))
            if item.get("category") and str(item["category"]).lower() != "all":
                rules.append(("category", "in", str(item["category"]), 1, f"Category: {item['category']}"))
            if item.get("course_level") and str(item["course_level"]).lower() != "all":
                rules.append(("course", "in", str(item["course_level"]), 1, f"Course: {item['course_level']}"))
            if item.get("education_level") and str(item["education_level"]).lower() != "all":
                rules.append(("education_level", "in", str(item["education_level"]), 1, f"Education Level: {item['education_level']}"))
            if item.get("gender_requirement") and str(item["gender_requirement"]).lower() != "all":
                rules.append(("gender", "==", str(item["gender_requirement"]), 1, f"Gender: {item['gender_requirement']}"))
            if item.get("disability_requirement") == "Yes":
                rules.append(("disability_status", "==", "Yes", 1, "Minimum 40% Disability / UDID required"))
            for r_field, r_op, r_val, r_mand, r_desc in rules:
                cursor.execute(
                    """
                    INSERT INTO scholarship_eligibility_rules
                        (scholarship_id, rule_field, rule_operator, rule_value, is_mandatory, description)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (scholarship_id, r_field, r_op, r_val, r_mand, r_desc),
                )
            synced_count += 1

        for src in source_statuses:
            cursor.execute(
                """
                INSERT INTO discovery_sources
                    (source_name, source_type, portal_url, sync_mode, status_note, records_count, last_synced_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    source_type = VALUES(source_type),
                    portal_url = VALUES(portal_url),
                    sync_mode = VALUES(sync_mode),
                    status_note = VALUES(status_note),
                    records_count = VALUES(records_count),
                    last_synced_at = VALUES(last_synced_at)
                """,
                (
                    src["source_name"],
                    src["source_type"],
                    src["portal_url"],
                    src["sync_mode"],
                    src["status_note"],
                    src["records_count"],
                    src["last_synced_at"],
                ),
            )

        connection.commit()
        return True, f"Discovered and synced {synced_count} verified All-India scholarships.", source_statuses
    except Error as error:
        return False, f"Discovery sync failed: {error}", source_statuses
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_discovery_sources():
    connection = get_database()
    if connection is None:
        return []
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM discovery_sources ORDER BY source_id ASC")
        return cursor.fetchall()
    except Error:
        return []
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_all_student_documents_admin(student_id=None):
    """Return non-sensitive document metadata & verification status for Admin monitoring."""
    connection = get_database()
    if connection is None:
        return pd.DataFrame()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        if student_id:
            cursor.execute(
                """
                SELECT d.document_id, d.student_id, s.full_name, d.document_type, d.detected_type,
                       d.file_name, d.upload_status, d.verification_status, d.uploaded_at
                FROM documents d
                JOIN students s ON d.student_id = s.student_id
                WHERE d.student_id = %s
                ORDER BY d.uploaded_at DESC
                """,
                (student_id,),
            )
        else:
            cursor.execute(
                """
                SELECT d.document_id, d.student_id, s.full_name, d.document_type, d.detected_type,
                       d.file_name, d.upload_status, d.verification_status, d.uploaded_at
                FROM documents d
                JOIN students s ON d.student_id = s.student_id
                ORDER BY d.uploaded_at DESC
                """
            )
        return pd.DataFrame(cursor.fetchall())
    except Error:
        return pd.DataFrame()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_all_applications_admin(student_id=None):
    """Return student application statuses for Admin monitoring."""
    connection = get_database()
    if connection is None:
        return pd.DataFrame()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        query = """
            SELECT a.application_id, a.student_id, s.full_name, sc.scholarship_name,
                   sc.provider, a.application_status, a.applied_date, a.remarks
            FROM applications a
            JOIN students s ON a.student_id = s.student_id
            JOIN scholarships sc ON a.scholarship_id = sc.scholarship_id
        """
        if student_id:
            cursor.execute(query + " WHERE a.student_id = %s ORDER BY a.created_at DESC", (student_id,))
        else:
            cursor.execute(query + " ORDER BY a.created_at DESC")
        return pd.DataFrame(cursor.fetchall())
    except Error:
        return pd.DataFrame()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_student_matches_admin(student_id=None):
    """Return persisted scholarship recommendations for Admin monitoring."""
    connection = get_database()
    if connection is None:
        return pd.DataFrame()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        query = """
            SELECT m.match_id, m.student_id, s.full_name, sc.scholarship_name,
                   m.match_category, m.readiness_percent, m.missing_documents, m.evaluated_at
            FROM scholarship_matches m
            JOIN students s ON m.student_id = s.student_id
            JOIN scholarships sc ON m.scholarship_id = sc.scholarship_id
        """
        if student_id:
            cursor.execute(query + " WHERE m.student_id = %s ORDER BY m.readiness_percent DESC", (student_id,))
        else:
            cursor.execute(query + " ORDER BY m.student_id DESC, m.readiness_percent DESC")
        return pd.DataFrame(cursor.fetchall())
    except Error:
        return pd.DataFrame()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def seed_verified_scholarships_if_empty():
    """Populate verified official public scholarships only when the scholarships table is empty."""
    connection = get_database()
    if connection is None:
        return False, "Database unavailable."

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM scholarships")
        count = cursor.fetchone()[0]
        cursor.close()
        cursor = None
        connection.close()

        if count > 0:
            return True, f"Scholarships table already has {count} record(s)."

        inserted = 0
        for item in VERIFIED_PUBLIC_SCHOLARSHIPS:
            ok, _, _ = save_verified_scholarship(item, item["required_docs"])
            if ok:
                inserted += 1
        return True, f"Loaded {inserted} verified public scholarship records."
    except Error as error:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()
        return False, f"Error seeding scholarships: {error}"


# ---------------------------------------
# 7. MATCH & APPLICATION PERSISTENCE
# ---------------------------------------

def upsert_scholarship_matches(student_id, evaluations):
    """Persist smart recommendation results into `scholarship_matches`."""
    if not student_id or not evaluations:
        return False
    connection = get_database()
    if connection is None:
        return False

    cursor = None
    try:
        cursor = connection.cursor()
        for item in evaluations:
            scholarship = item["scholarship"]
            scholarship_id = scholarship.get("scholarship_id")
            if not scholarship_id:
                continue
            cursor.execute(
                """
                INSERT INTO scholarship_matches (
                    student_id, scholarship_id, match_category,
                    eligibility_reasons, available_documents, missing_documents, readiness_percent
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    match_category = VALUES(match_category),
                    eligibility_reasons = VALUES(eligibility_reasons),
                    available_documents = VALUES(available_documents),
                    missing_documents = VALUES(missing_documents),
                    readiness_percent = VALUES(readiness_percent)
                """,
                (
                    student_id,
                    scholarship_id,
                    item["category"],
                    json.dumps(item.get("reasons") or [], ensure_ascii=False),
                    json.dumps([d["document"] for d in item.get("available_documents") or []], ensure_ascii=False),
                    json.dumps([d["document"] for d in item.get("missing_documents") or []], ensure_ascii=False),
                    float(item.get("readiness_percent") or 0.0),
                ),
            )
        connection.commit()
        return True
    except Error:
        return False
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def upsert_application(student_id, scholarship_id, status="Interested", remarks=""):
    """Create or update an application record in MySQL `applications`."""
    if not student_id or not scholarship_id:
        return False, "Missing student or scholarship ID."

    connection = get_database()
    if connection is None:
        return False, "Database unavailable."

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT application_id FROM applications WHERE student_id = %s AND scholarship_id = %s LIMIT 1",
            (student_id, scholarship_id),
        )
        existing = cursor.fetchone()
        today_str = datetime.now().strftime("%Y-%m-%d")

        if existing:
            cursor.execute(
                """
                UPDATE applications
                SET application_status = %s,
                    applied_date = COALESCE(applied_date, %s),
                    remarks = %s
                WHERE application_id = %s
                """,
                (status, today_str, remarks, existing["application_id"]),
            )
            connection.commit()
            return True, "Application status updated in database."

        cursor.execute(
            """
            INSERT INTO applications (student_id, scholarship_id, application_status, applied_date, remarks)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (student_id, scholarship_id, status, today_str, remarks),
        )
        connection.commit()
        return True, "Application added to database."
    except Error as error:
        return False, f"Database error: {error}"
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_student_applications(student_id):
    if not student_id:
        return []
    connection = get_database()
    if connection is None:
        return []

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT a.application_id, a.student_id, a.scholarship_id,
                   a.application_status, a.applied_date, a.remarks, a.created_at,
                   s.scholarship_name, s.provider, s.official_link
            FROM applications a
            JOIN scholarships s ON a.scholarship_id = s.scholarship_id
            WHERE a.student_id = %s
            ORDER BY a.created_at DESC, a.application_id DESC
            """,
            (student_id,),
        )
        rows = cursor.fetchall()
        for row in rows:
            if row.get("applied_date") is not None:
                row["applied_date"] = str(row["applied_date"])
        return rows
    except Error:
        return []
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()
