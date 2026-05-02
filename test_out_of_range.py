import psycopg2

try:
    conn = psycopg2.connect("dbname=ccms host=localhost port=5432 user=postgres")
    cursor = conn.cursor()
    # What throws tuple index out of range?
    query = "SELECT 1 WHERE a = %(x)s"
    cursor.execute(query, ())
except Exception as e:
    import traceback
    traceback.print_exc()

