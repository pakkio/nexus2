from db_manager import DbManager


def main() -> None:
    db = DbManager()
    conn = db.connect()
    try:
        cursor = conn.cursor()
        cursor.execute("SHOW TABLES")
        tables = [row[0] for row in cursor.fetchall()]

        print("Tables:")
        for table in tables:
            print(f"- {table}")

        print("\nRow counts:")
        for table in tables:
            cursor.execute(f"SELECT COUNT(*) FROM `{table}`")
            count = cursor.fetchone()[0]
            print(f"- {table}: {count}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
