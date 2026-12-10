
import os
import mysql.connector
from dotenv import load_dotenv

load_dotenv()

def get_database():
    try:
        connection = mysql.connector.connect(
            host=os.getenv("DB_HOST"),
            port=int(os.getenv("DB_PORT", "4000")),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            database=os.getenv("DB_NAME", "scholarship_portal"),
            ssl_disabled=False,
            connection_timeout=15
        )

        print("TiDB Cloud Connected Successfully!")
        return connection

    except mysql.connector.Error as error:
        print("Database connection failed:", error)
        return None


if __name__ == "__main__":
    connection = get_database()

    if connection:
        cursor = connection.cursor()
        cursor.execute("SHOW TABLES")

        print("Tables in database:")
        for table in cursor.fetchall():
            print(table[0])

        cursor.close()
        connection.close()
