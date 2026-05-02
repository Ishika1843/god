import psycopg2
from config import POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_PORT

try:
    conn = psycopg2.connect(
        host=POSTGRES_HOST, database=POSTGRES_DB,
        user=POSTGRES_USER, password=POSTGRES_PASSWORD, port=POSTGRES_PORT
    )
    cursor = conn.cursor()
    # Test 1: comment out the whole thing
    sql = "SELECT -- Trustpilot source: https://www.trustpilot.com/review/amazon.com r.complaint_id LIMIT %s"
    try:
        cursor.execute(sql, (20,))
    except Exception as e:
        print(f"Error 1: {type(e).__name__}: {e}")

    # Test 2: no placeholders
    sql = "SELECT 1"
    try:
        cursor.execute(sql, (20,))
    except Exception as e:
        print(f"Error 2: {type(e).__name__}: {e}")

except Exception as e:
    print(e)
