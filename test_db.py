from config.database import get_db_connection


def main():
    connection = get_db_connection()
    if connection is None:
        print("Could not connect to the database. See the application log for details.")
        return 1

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT DATABASE()")
        database_row = cursor.fetchone()
        database_name = database_row[0] if database_row else None
        print(f"Database: {database_name}")

        cursor.execute("SHOW TABLES")
        tables = cursor.fetchall()
        print("Tables:")
        if tables:
            for table_row in tables:
                print(f"- {table_row[0]}")
        else:
            print("- (none)")
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
