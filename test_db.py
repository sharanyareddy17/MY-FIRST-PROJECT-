

import mysql.connector
import pandas as pd


# Database connection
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
        print("Database connection failed:", error)
        return None


# Fetch all scholarship records
def get_all_scholarships():
    connection = get_database()

    if connection is None:
        return pd.DataFrame()

    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM scholarships")

        records = cursor.fetchall()

        return pd.DataFrame(records)

    except mysql.connector.Error as error:
        print("Error fetching scholarships:", error)
        return pd.DataFrame()

    finally:
        if connection.is_connected():
            cursor.close()
            connection.close()
