import psycopg2
from config import POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_PORT

try:
    conn = psycopg2.connect(
        host=POSTGRES_HOST, database=POSTGRES_DB,
        user=POSTGRES_USER, password=POSTGRES_PASSWORD, port=POSTGRES_PORT
    )
    cursor = conn.cursor()
    cursor.execute("SELECT -- everything else is a comment\n LIMIT 20")
    rows = cursor.fetchall()
    print("Rows:", rows)
    row = rows[0]
    print(row[2])
except Exception as e:
    import traceback
    traceback.print_exc()

