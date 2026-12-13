import json
import os
import hashlib
import hmac
import secrets
from datetime import datetime
import mysql.connector
from mysql.connector import Error
from mysql.connector.pooling import MySQLConnectionPool
import pandas as pd
import streamlit as st
from dotenv import load_dotenv
import os

load_dotenv()


# ---------------------------------------
# 1. DATABASE CONNECTION
# ---------------------------------------

@st.cache_resource(show_spinner=False)
def _get_connection_pool():
    """Create one small connection pool per Streamlit server process."""
    # Streamlit Cloud secrets take precedence; environment variables remain supported locally.
    db_host = os.getenv("DB_HOST", "")
    db_port = os.getenv("DB_PORT", "4000")
    db_user = os.getenv("DB_USER", "")
    db_password = os.getenv("DB_PASSWORD", "")
    db_name = os.getenv("DB_NAME", "scholarship_portal")
    try:
        # Support both flat Streamlit secrets and the common [mysql]/[tidb]
        # or [connections.mysql]/[connections.tidb] layouts.
        for key in ("mysql", "tidb"):
            section = st.secrets.get(key, {})
            if section:
                db_host = section.get("host", db_host)
                db_port = section.get("port", db_port)
                db_user = section.get("user", section.get("username", db_user))
                db_password = section.get("password", db_password)
                db_name = section.get("database", section.get("dbname", db_name))
        connections = st.secrets.get("connections", {})
        for key in ("tidb", "mysql"):
            section = connections.get(key, {}) if connections else {}
            if section:
                db_host = section.get("host", db_host)
                db_port = section.get("port", db_port)
                db_user = section.get("user", section.get("username", db_user))
                db_password = section.get("password", db_password)
                db_name = section.get("database", section.get("dbname", db_name))

        db_host = st.secrets.get("DB_HOST", db_host)
        db_port = st.secrets.get("DB_PORT", db_port)
        db_user = st.secrets.get("DB_USER", db_user)
        db_password = st.secrets.get("DB_PASSWORD", db_password)
        db_name = st.secrets.get("DB_NAME", db_name)
    except Exception:
        pass

    if not db_password:
        raise RuntimeError(
            "Database password is not configured. Set DB_PASSWORD as an environment variable "
            "or add [mysql] password to Streamlit secrets."
        )

    config = {
        "host": db_host,
        "port": int(db_port),
        "user": db_user,
        "password": db_password,
        "database": db_name,
        "ssl_disabled": False,
        "connection_timeout": 10,
        "pool_name": "scholarconnect_pool",
        "pool_size": 5,
        "pool_reset_session": True,
    }
    return MySQLConnectionPool(**config)


def get_database():
    """Get a healthy pooled connection, rebuilding the pool once if a stale connection is returned."""
    last_error = None
    for attempt in range(2):
        connection = None
        try:
            connection = _get_connection_pool().get_connection()
            # TiDB/managed MySQL connections can go idle between Streamlit reruns.
            # Validate the checked-out connection before handing it to a query.
            connection.ping(reconnect=True, attempts=2, delay=1)
            return connection
        except (mysql.connector.Error, RuntimeError) as error:
            last_error = error
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
            if attempt == 0:
                try:
                    _get_connection_pool.clear()
                except Exception:
                    pass

    # Do not silently treat a connection outage as an empty student record.
    try:
        st.warning("The database is temporarily unavailable. Your saved information has not been deleted. Please retry in a moment.")
    except Exception:
        print(f"Database connection failed: {last_error}")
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
    return {row["COLUMN_NAME"] if isinstance(row, dict) else row[0] for row in cursor.fetchall()}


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

        student_cols = _get_existing_columns(cursor, "students")
        if "disability_status" not in student_cols:
            cursor.execute("ALTER TABLE students ADD COLUMN disability_status VARCHAR(20) DEFAULT NULL")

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
            ("verification_status", "VARCHAR(100) DEFAULT 'Recognized & Saved'"),
            ("verification_notes", "TEXT DEFAULT NULL"),
            ("document_data", "LONGBLOB DEFAULT NULL"),
            ("updated_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
        ]
        for col_name, col_def in document_additions:
            if col_name not in document_cols:
                cursor.execute(f"ALTER TABLE documents ADD COLUMN {col_name} {col_def}")

        # Ensure verification_status can store full honest status labels safely.
        cursor.execute(
            """
            SELECT CHARACTER_MAXIMUM_LENGTH
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'documents' AND COLUMN_NAME = 'verification_status'
            """
        )
        col_len_row = cursor.fetchone()
        if col_len_row and col_len_row[0] is not None and int(col_len_row[0]) < 100:
            cursor.execute(
                "ALTER TABLE documents MODIFY COLUMN verification_status VARCHAR(100) DEFAULT 'Recognized & Saved'"
            )

        # Remove obsolete admin-waiting labels. Recognition is automatic; no admin approval is required.
        cursor.execute(
            """
            UPDATE documents
            SET verification_status = CASE
                WHEN COALESCE(detected_type, '') <> ''
                     OR COALESCE(extracted_text, '') <> ''
                     OR COALESCE(extracted_data, '') <> ''
                THEN 'Recognized & Saved'
                ELSE 'Needs Review â€“ Could Not Read'
            END
            WHERE LOWER(TRIM(COALESCE(verification_status, ''))) IN
                ('verification needed', 'pending verification', 'needs verification', 'analyzed - pending verification')
            """
        )
        cursor.execute(
            """
            UPDATE documents
            SET verification_status = CASE
                WHEN COALESCE(detected_type, '') <> ''
                     OR COALESCE(extracted_text, '') <> ''
                     OR COALESCE(extracted_data, '') <> ''
                THEN 'Recognized & Saved'
                ELSE 'Needs Review â€“ Could Not Read'
            END
            WHERE LOWER(TRIM(COALESCE(verification_status, ''))) LIKE '%awaiting review%'
               OR LOWER(TRIM(COALESCE(verification_status, ''))) LIKE '%awaiting verification%'
               OR LOWER(TRIM(COALESCE(verification_status, ''))) = 'pending manual review (ocr unavailable)'
            """
        )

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

        # Student-specific hidden scholarship preferences. This does not modify applications.
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS student_not_interested_scholarships (
                preference_id INT NOT NULL AUTO_INCREMENT,
                student_id INT NOT NULL,
                scholarship_id INT NOT NULL,
                created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (preference_id),
                UNIQUE KEY uq_student_not_interested (student_id, scholarship_id),
                CONSTRAINT fk_not_interested_student FOREIGN KEY (student_id)
                    REFERENCES students (student_id) ON DELETE CASCADE,
                CONSTRAINT fk_not_interested_scholarship FOREIGN KEY (scholarship_id)
                    REFERENCES scholarships (scholarship_id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
            """
        )

        # Separate student login accounts; existing student/profile tables are preserved.
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS student_accounts (
                account_id INT NOT NULL AUTO_INCREMENT,
                student_id INT DEFAULT NULL,
                email VARCHAR(255) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (account_id),
                UNIQUE KEY uq_student_accounts_email (email),
                UNIQUE KEY uq_student_accounts_student (student_id),
                CONSTRAINT fk_student_accounts_student FOREIGN KEY (student_id)
                    REFERENCES students (student_id) ON DELETE SET NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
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
# 3. STUDENT ACCOUNT AUTHENTICATION
# ---------------------------------------

_PASSWORD_ITERATIONS = 310_000

def _hash_student_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PASSWORD_ITERATIONS
    )
    return f"pbkdf2_sha256${_PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_student_password(password, stored_hash):
    try:
        algorithm, iterations, salt_hex, digest_hex = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        calculated = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        ).hex()
        return hmac.compare_digest(calculated, digest_hex)
    except (ValueError, TypeError):
        return False


def _ensure_transaction(connection):
    if not getattr(connection, "in_transaction", False):
        connection.start_transaction()


def _find_safe_unlinked_student_id(cursor, email, account_id=None):
    """Find an existing student profile by email only if it is not linked to a different account."""
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return None

    cursor.execute(
        "SELECT student_id FROM students WHERE LOWER(TRIM(email)) = %s ORDER BY student_id DESC LIMIT 1",
        (clean_email,),
    )
    row = cursor.fetchone()
    if not row:
        return None

    candidate_id = row["student_id"] if isinstance(row, dict) else row[0]
    cursor.execute(
        "SELECT account_id FROM student_accounts WHERE student_id = %s LIMIT 1",
        (candidate_id,),
    )
    owner = cursor.fetchone()
    if owner:
        owner_account_id = owner["account_id"] if isinstance(owner, dict) else owner[0]
        if account_id is None or owner_account_id != account_id:
            return None
    return candidate_id


def create_student_account(email, password):
    """Create a student login securely with PBKDF2-SHA256 hashed password."""
    email = (email or "").strip().lower()
    if not email or len(password or "") < 10:
        return False, "Enter a valid email and a password of at least 10 characters.", None
    connection = get_database()
    if connection is None:
        return False, "Database unavailable.", None
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT account_id FROM student_accounts WHERE LOWER(TRIM(email)) = %s", (email,))
        if cursor.fetchone():
            return False, "An account already exists for this email. Please log in.", None
        # Keep student_id NULL until authenticated login so registration cannot
        # expose or modify an existing profile before password authentication.
        cursor.execute(
            "INSERT INTO student_accounts (student_id, email, password_hash) VALUES (NULL, %s, %s)",
            (email, _hash_student_password(password)),
        )
        connection.commit()
        return True, "Student account created. Please log in to continue.", None
    except Error as error:
        connection.rollback()
        return False, f"Unable to create account: {error}", None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def authenticate_student_account(email, password):
    """Authenticate student credentials and safely link an unlinked matching profile by email."""
    email = (email or "").strip().lower()
    connection = get_database()
    if connection is None:
        return None
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT account_id, student_id, email, password_hash FROM student_accounts WHERE LOWER(TRIM(email)) = %s LIMIT 1",
            (email,),
        )
        account = cursor.fetchone()
        if not account or not _verify_student_password(password or "", account["password_hash"]):
            return None

        resolved_student_id = account["student_id"]
        if resolved_student_id is not None:
            cursor.execute("SELECT student_id FROM students WHERE student_id = %s LIMIT 1", (resolved_student_id,))
            if not cursor.fetchone():
                resolved_student_id = None

        if resolved_student_id is None:
            _ensure_transaction(connection)
            matched_id = _find_safe_unlinked_student_id(cursor, account["email"], account_id=account["account_id"])
            if matched_id is not None:
                cursor.execute(
                    "UPDATE student_accounts SET student_id = %s WHERE account_id = %s AND (student_id IS NULL OR student_id = %s)",
                    (matched_id, account["account_id"], matched_id),
                )
                connection.commit()
                resolved_student_id = matched_id
            else:
                connection.rollback()

        return {
            "account_id": account["account_id"],
            "student_id": resolved_student_id,
            "email": account["email"],
        }
    except Error:
        try:
            connection.rollback()
        except Error:
            pass
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_student_account_by_id(account_id):
    """Fetch only the non-secret account fields needed to restore a signed login cookie."""
    if not account_id:
        return None
    connection = get_database()
    if connection is None:
        return None
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT account_id, student_id, email FROM student_accounts WHERE account_id = %s LIMIT 1",
            (int(account_id),),
        )
        return cursor.fetchone()
    except Error:
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def link_unlinked_account_by_email(account_id, email):
    """Safely link an unlinked authenticated account to a matching unlinked student profile."""
    clean_email = (email or "").strip().lower()
    if not account_id or not clean_email:
        return None
    connection = get_database()
    if connection is None:
        return None
    cursor = None
    try:
        _ensure_transaction(connection)
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT student_id FROM student_accounts WHERE account_id = %s LIMIT 1 FOR UPDATE",
            (account_id,),
        )
        acc = cursor.fetchone()
        if not acc:
            connection.rollback()
            return None
        if acc["student_id"] is not None:
            cursor.execute("SELECT student_id FROM students WHERE student_id = %s LIMIT 1", (acc["student_id"],))
            if cursor.fetchone():
                connection.commit()
                return acc["student_id"]

        matched_id = _find_safe_unlinked_student_id(cursor, clean_email, account_id=account_id)
        if matched_id is not None:
            cursor.execute(
                "UPDATE student_accounts SET student_id = %s WHERE account_id = %s",
                (matched_id, account_id),
            )
            connection.commit()
            return matched_id
        connection.rollback()
        return None
    except Error:
        try:
            connection.rollback()
        except Error:
            pass
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def link_student_account_to_profile(email, student_id):
    """Link the authenticated email account to its student profile if safe."""
    if not email or not student_id:
        return False
    clean_email = email.strip().lower()
    connection = get_database()
    if connection is None:
        return False
    cursor = None
    try:
        _ensure_transaction(connection)
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT account_id FROM student_accounts WHERE LOWER(TRIM(email)) = %s LIMIT 1 FOR UPDATE",
            (clean_email,),
        )
        acc = cursor.fetchone()
        if not acc:
            connection.rollback()
            return False

        cursor.execute(
            "SELECT account_id FROM student_accounts WHERE student_id = %s AND account_id <> %s LIMIT 1",
            (student_id, acc["account_id"]),
        )
        if cursor.fetchone():
            connection.rollback()
            return False

        cursor.execute(
            "UPDATE student_accounts SET student_id = %s WHERE account_id = %s",
            (student_id, acc["account_id"]),
        )
        connection.commit()
        return True
    except Error:
        try:
            connection.rollback()
        except Error:
            pass
        return False
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


# ---------------------------------------
# 4. FETCH ALL SCHOLARSHIPS & STUDENTS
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


def save_student_profile_record(data, student_id=None, account_id=None, auth_email=None):
    """Transactionally insert or update a student profile in MySQL and link the account safely."""
    connection = get_database()
    if connection is None:
        return False, "Database unavailable. Please check your connection.", None

    cursor = None
    try:
        _ensure_transaction(connection)
        cursor = connection.cursor(dictionary=True)

        dob_sql = _parse_dob_for_mysql(data.get("dob"))
        cgpa_val = _to_float_or_none(data.get("cgpa"))
        pct_val = _to_float_or_none(data.get("percentage"))
        raw_income = data.get("family_income")
        if raw_income in (None, ""):
            raw_income = data.get("annual_income")
        income_val = _to_float_or_none(raw_income)

        cols = _get_existing_columns(cursor, "students")
        has_annual = "annual_income" in cols
        has_family = "family_income" in cols
        has_disability = "disability_status" in cols

        profile_email = (auth_email or data.get("email") or "").strip().lower()

        # Resolve account ownership safely inside the transaction
        account_row = None
        if account_id is not None:
            cursor.execute(
                "SELECT account_id, student_id, email FROM student_accounts WHERE account_id = %s LIMIT 1 FOR UPDATE",
                (account_id,),
            )
            account_row = cursor.fetchone()
        elif profile_email:
            cursor.execute(
                "SELECT account_id, student_id, email FROM student_accounts WHERE LOWER(TRIM(email)) = %s LIMIT 1 FOR UPDATE",
                (profile_email,),
            )
            account_row = cursor.fetchone()

        if account_row:
            if student_id is None and account_row.get("student_id") is not None:
                student_id = account_row["student_id"]
            elif student_id is not None and account_row.get("student_id") not in (None, student_id):
                connection.rollback()
                return False, "Account linkage mismatch. Cannot overwrite another student's profile.", None

        # Prevent duplicate profiles and unauthorized claims when student_id is None
        if student_id is None and profile_email:
            cursor.execute(
                "SELECT student_id FROM students WHERE LOWER(TRIM(email)) = %s ORDER BY student_id DESC LIMIT 1 FOR UPDATE",
                (profile_email,),
            )
            existing_profile = cursor.fetchone()
            if existing_profile:
                candidate_id = existing_profile["student_id"]
                cursor.execute(
                    "SELECT account_id FROM student_accounts WHERE student_id = %s LIMIT 1",
                    (candidate_id,),
                )
                owner = cursor.fetchone()
                if owner and (not account_row or owner["account_id"] != account_row["account_id"]):
                    connection.rollback()
                    return False, "A profile for this email is already linked to another account.", None
                # Safe to link and update the unlinked profile matching this authenticated email
                student_id = candidate_id

        if student_id is not None:
            # Verify no other account owns this student_id
            cursor.execute(
                "SELECT account_id FROM student_accounts WHERE student_id = %s LIMIT 1",
                (student_id,),
            )
            owner = cursor.fetchone()
            if owner and account_row and owner["account_id"] != account_row["account_id"]:
                connection.rollback()
                return False, "Cannot modify another student's profile.", None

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
                data.get("full_name", ""),
                dob_sql,
                profile_email or data.get("email", ""),
                data.get("mobile", ""),
                data.get("gender", ""),
                data.get("state", ""),
                data.get("city", ""),
                data.get("college", ""),
                data.get("university", ""),
                data.get("course", ""),
                data.get("branch", ""),
                data.get("study_year", ""),
                data.get("semester", ""),
                cgpa_val,
                pct_val,
                data.get("category", ""),
                data.get("father_occupation", ""),
                data.get("mother_occupation", ""),
            ]
            if has_annual:
                set_clauses.append("annual_income = %s")
                values.append(income_val)
            if has_family:
                set_clauses.append("family_income = %s")
                values.append(income_val)
            if has_disability and "disability_status" in data:
                set_clauses.append("disability_status = %s")
                values.append(data.get("disability_status"))

            values.append(student_id)
            cursor.execute(f"UPDATE students SET {', '.join(set_clauses)} WHERE student_id = %s", tuple(values))

            if account_row and account_row.get("student_id") != student_id:
                cursor.execute(
                    "UPDATE student_accounts SET student_id = %s WHERE account_id = %s",
                    (student_id, account_row["account_id"]),
                )

            connection.commit()
            return True, "Student profile successfully updated in MySQL!", student_id

        insert_cols = [
            "full_name", "dob", "email", "mobile", "gender", "state", "city",
            "college", "university", "course", "branch", "study_year",
            "semester", "cgpa", "percentage", "category",
            "father_occupation", "mother_occupation",
        ]
        values = [
            data.get("full_name", ""),
            dob_sql,
            profile_email or data.get("email", ""),
            data.get("mobile", ""),
            data.get("gender", ""),
            data.get("state", ""),
            data.get("city", ""),
            data.get("college", ""),
            data.get("university", ""),
            data.get("course", ""),
            data.get("branch", ""),
            data.get("study_year", ""),
            data.get("semester", ""),
            cgpa_val,
            pct_val,
            data.get("category", ""),
            data.get("father_occupation", ""),
            data.get("mother_occupation", ""),
        ]
        if has_annual:
            insert_cols.append("annual_income")
            values.append(income_val)
        if has_family:
            insert_cols.append("family_income")
            values.append(income_val)
        if has_disability and "disability_status" in data:
            insert_cols.append("disability_status")
            values.append(data.get("disability_status"))

        placeholders = ", ".join(["%s"] * len(insert_cols))
        cursor.execute(
            f"INSERT INTO students ({', '.join(insert_cols)}) VALUES ({placeholders})",
            tuple(values),
        )
        saved_id = cursor.lastrowid

        if account_row:
            cursor.execute(
                "UPDATE student_accounts SET student_id = %s WHERE account_id = %s",
                (saved_id, account_row["account_id"]),
            )

        connection.commit()
        return True, "Student profile successfully saved to MySQL!", saved_id
    except Error as error:
        try:
            connection.rollback()
        except Error:
            pass
        return False, f"Database error: {error}", None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def _normalize_student_row(row):
    if not row:
        return {}
    profile = dict(row)
    text_fields = (
        "full_name", "email", "mobile", "gender", "state", "city",
        "college", "university", "course", "branch", "study_year",
        "semester", "category", "father_occupation", "mother_occupation",
        "disability_status",
    )
    for field in text_fields:
        if profile.get(field) is None:
            profile[field] = ""
        else:
            profile[field] = str(profile[field]).strip()

    profile["dob"] = str(profile["dob"]) if profile.get("dob") is not None else ""
    income = profile.get("family_income")
    if income in (None, 0, 0.0) and profile.get("annual_income") is not None:
        income = profile.get("annual_income")
    elif income is None:
        income = profile.get("annual_income")
    profile["family_income"] = str(int(float(income))) if income is not None else ""
    profile["cgpa"] = str(profile["cgpa"]) if profile.get("cgpa") is not None else ""
    profile["percentage"] = str(profile["percentage"]) if profile.get("percentage") is not None else ""
    return profile


def get_student_by_email(email):
    connection = get_database()
    if not (email or "").strip():
        return {}
    if connection is None:
        return None
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT * FROM students WHERE LOWER(TRIM(email)) = LOWER(TRIM(%s)) ORDER BY student_id DESC LIMIT 1",
            (email.strip(),),
        )
        return _normalize_student_row(cursor.fetchone())
    except Error as error:
        print(f"Error fetching student by email: {error}")
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_student_by_id(student_id):
    if not student_id:
        return {}
    connection = get_database()
    if connection is None:
        return None
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM students WHERE student_id = %s LIMIT 1", (student_id,))
        return _normalize_student_row(cursor.fetchone())
    except Error as error:
        print(f"Error fetching student by ID: {error}")
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


# ---------------------------------------
# 5. DOCUMENT PERSISTENCE HELPERS
# ---------------------------------------

def upsert_student_document(student_id, doc_info):
    """Save or replace document metadata, OCR results, and original file bytes in TiDB."""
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
        raw_document_data = doc_info.get("document_data")
        if not raw_document_data:
            return False, "The file contents were empty. Please upload the document again.", None
        document_data = bytes(raw_document_data)

        cursor.execute(
            "SELECT document_id FROM documents WHERE student_id = %s AND document_type = %s LIMIT 1",
            (student_id, doc_type),
        )
        existing = cursor.fetchone()

        if existing:
            cursor.execute(
                """
                UPDATE documents
                SET file_name = %s,
                    file_path = %s,
                    document_data = COALESCE(%s, document_data),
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
                    document_data,
                    doc_info.get("upload_status") or "Replaced",
                    doc_info.get("detected_type"),
                    doc_info.get("extracted_text"),
                    extracted_json,
                    doc_info.get("verification_status") or "Recognized & Saved",
                    doc_info.get("verification_notes"),
                    existing["document_id"],
                ),
            )
            saved_document_id = existing["document_id"]
            cursor.execute(
                "SELECT OCTET_LENGTH(document_data) AS file_size_bytes FROM documents WHERE document_id = %s",
                (saved_document_id,),
            )
            stored = cursor.fetchone()
            if not stored or not stored.get("file_size_bytes"):
                connection.rollback()
                return False, "The database saved the document details but did not store the file bytes. Please try again.", None
            connection.commit()
            return True, "Document and original file saved successfully.", saved_document_id

        cursor.execute(
            """
            INSERT INTO documents (
                student_id, document_type, file_name, file_path, document_data, upload_status,
                detected_type, extracted_text, extracted_data, verification_status, verification_notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                student_id,
                doc_type,
                doc_info.get("filename"),
                doc_info.get("file_path"),
                document_data,
                "Uploaded",
                doc_info.get("detected_type"),
                doc_info.get("extracted_text"),
                extracted_json,
                doc_info.get("verification_status") or "Recognized & Saved",
                doc_info.get("verification_notes"),
            ),
        )
        saved_document_id = cursor.lastrowid
        cursor.execute(
            "SELECT OCTET_LENGTH(document_data) AS file_size_bytes FROM documents WHERE document_id = %s",
            (saved_document_id,),
        )
        stored = cursor.fetchone()
        if not stored or not stored.get("file_size_bytes"):
            connection.rollback()
            return False, "The database saved the document details but did not store the file bytes. Please try again.", None
        connection.commit()
        return True, "Document and original file saved successfully.", saved_document_id
    except Error as error:
        try:
            connection.rollback()
        except Error:
            pass
        return False, f"Database error saving document: {error}", None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_student_documents(student_id):
    """Fetch document metadata only; do not transfer original file BLOBs on page reruns."""
    if not student_id:
        return []
    connection = get_database()
    if connection is None:
        return None

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT document_id, document_type, file_name, file_path, upload_status,
                   detected_type, extracted_text, extracted_data, verification_status,
                   verification_notes, uploaded_at
            FROM documents
            WHERE student_id = %s
            ORDER BY uploaded_at DESC, document_id DESC
            """,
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
                "verification_status": row.get("verification_status") or "Recognized & Saved",
                "verification_notes": row.get("verification_notes") or "",
                "uploaded_at": str(row.get("uploaded_at") or ""),
            })
        return results
    except Error as error:
        print(f"Error fetching student document metadata: {error}")
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_document_file(document_id, student_id):
    """Fetch one original document only for its owning student, when download is requested."""
    if not document_id or not student_id:
        return None
    connection = get_database()
    if connection is None:
        return None
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT document_data FROM documents WHERE document_id = %s AND student_id = %s LIMIT 1",
            (document_id, student_id),
        )
        row = cursor.fetchone()
        return bytes(row["document_data"]) if row and row.get("document_data") else None
    except Error as error:
        print(f"Error fetching document file: {error}")
        return None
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
        "benefits": "â‚¹12,000/year for first 3 years of graduation; â‚¹20,000/year at PG level & 4th/5th year of technical/integrated courses (via DBT).",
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
        "deadline": "2026-12-31",
        "description": (
            "Technical education scholarship supporting meritorious girl students admitted to 1st year "
            "(or 2nd year lateral entry) of Degree or Diploma programs in AICTE-approved institutions."
        ),
        "eligible_branch": "All",
        "eligible_study_year": "1st Year",
        "eligible_semester": "All",
        "gender_requirement": "Female",
        "benefits": "â‚¹50,000 per annum via DBT (up to 4 years for degree / 3 years for diploma) for tuition fees, books, equipment, and laptop/software.",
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
        "benefits": "â‚¹50,000 per annum via DBT towards tuition fees, books, stationery, and assistive learning support.",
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
                rules.append(("annual_income", "<=", str(item["maximum_family_income"]), 1, f"Max Annual Family Income â‚¹{item['maximum_family_income']}"))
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
                       d.file_name, d.upload_status, d.verification_status, d.verification_notes, d.uploaded_at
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
                       d.file_name, d.upload_status, d.verification_status, d.verification_notes, d.uploaded_at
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



def get_unlinked_student_accounts_admin():
    """List student_accounts that do not currently have a linked student_id."""
    connection = get_database()
    if connection is None:
        return []
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT account_id, email, created_at FROM student_accounts WHERE student_id IS NULL ORDER BY account_id ASC"
        )
        return cursor.fetchall()
    except Error:
        return []
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def admin_link_student_account(account_id, student_id):
    """Allow an administrator to safely link an unlinked account to an unlinked student profile."""
    if not account_id or not student_id:
        return False, "Select both an account and a student profile."
    connection = get_database()
    if connection is None:
        return False, "Database unavailable."
    cursor = None
    try:
        _ensure_transaction(connection)
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT account_id FROM student_accounts WHERE student_id = %s AND account_id <> %s LIMIT 1",
            (int(student_id), int(account_id)),
        )
        if cursor.fetchone():
            connection.rollback()
            return False, "That student profile is already linked to another login account."
        cursor.execute(
            "UPDATE student_accounts SET student_id = %s WHERE account_id = %s",
            (int(student_id), int(account_id)),
        )
        connection.commit()
        return True, "Account linked to student profile successfully."
    except Error as error:
        try:
            connection.rollback()
        except Error:
            pass
        return False, f"Failed to link account: {error}"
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



def backfill_known_scholarship_deadlines():
    """Fill confirmed 2026-27 deadlines only where the database currently has no date."""
    connection = get_database()
    if connection is None:
        return False, "Database unavailable."

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            UPDATE scholarships
            SET deadline = %s
            WHERE scholarship_name LIKE %s
              AND (deadline IS NULL OR TRIM(CAST(deadline AS CHAR)) = '')
            """,
            ("2026-12-31", "%AICTE Pragati Scholarship Scheme for Girl Students%"),
        )
        updated = cursor.rowcount
        connection.commit()
        return True, f"Filled the verified AICTE Pragati deadline for {updated} record(s)."
    except Error as error:
        connection.rollback()
        return False, f"Could not update scholarship deadline: {error}"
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


def get_not_interested_scholarship_ids(student_id):
    """Return scholarship IDs the student marked Not Interested for My Applications."""
    if not student_id:
        return set()
    connection = get_database()
    if connection is None:
        return set()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT scholarship_id FROM student_not_interested_scholarships WHERE student_id = %s",
            (student_id,),
        )
        return {int(row["scholarship_id"]) for row in cursor.fetchall()}
    except Error:
        return set()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def save_not_interested_scholarship(student_id, scholarship_id):
    """Mark a scholarship Not Interested for this student's application tracking list."""
    if not student_id or not scholarship_id:
        return False, "Missing student or scholarship ID."
    connection = get_database()
    if connection is None:
        return False, "Database unavailable."
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO student_not_interested_scholarships (student_id, scholarship_id)
            VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE created_at = CURRENT_TIMESTAMP
            """,
            (student_id, scholarship_id),
        )
        connection.commit()
        return True, "Scholarship hidden from your Scholarship Finder."
    except Error as error:
        connection.rollback()
        return False, f"Could not update preference: {error}"
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def clear_not_interested_scholarship(student_id, scholarship_id):
    """Clear a student's Not Interested choice when they track the scholarship again."""
    if not student_id or not scholarship_id:
        return False
    connection = get_database()
    if connection is None:
        return False
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            "DELETE FROM student_not_interested_scholarships WHERE student_id = %s AND scholarship_id = %s",
            (student_id, scholarship_id),
        )
        connection.commit()
        return True
    except Error:
        connection.rollback()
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