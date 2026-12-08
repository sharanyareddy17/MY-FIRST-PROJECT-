
import mysql.connector
import pandas as pd
import streamlit as st


# ---------------------------------------
# 1. DATABASE CONNECTION
# ---------------------------------------

def get_database():
    try:
        connection = mysql.connector.connect(
            host="localhost",
            user="root",
            password="170308",
            database="scholarship_portal"
        )

        return connection

    except mysql.connector.Error as error:
        st.error(f"Database connection failed: {error}")
        return None


# ---------------------------------------
# 2. FETCH ALL SCHOLARSHIPS
# ---------------------------------------

def get_all_scholarships():

    connection = get_database()

    if connection is None:
        return pd.DataFrame()

    cursor = None

    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute("SELECT * FROM scholarships")

        records = cursor.fetchall()

        return pd.DataFrame(records)

    except mysql.connector.Error as error:
        st.error(f"Error fetching scholarships: {error}")
        return pd.DataFrame()

    finally:
        if cursor is not None:
            cursor.close()

        connection.close()


# ---------------------------------------
# 3. FETCH ALL STUDENTS
# ---------------------------------------

def get_all_students():

    connection = get_database()

    if connection is None:
        return pd.DataFrame()

    cursor = None

    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute("SELECT * FROM students")

        records = cursor.fetchall()

        return pd.DataFrame(records)

    except mysql.connector.Error as error:
        st.error(f"Error fetching students: {error}")
        return pd.DataFrame()

    finally:
        if cursor is not None:
            cursor.close()

        connection.close()
