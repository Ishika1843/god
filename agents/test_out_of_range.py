import psycopg2
from config import POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_PORT

try:
    conn = psycopg2.connect(
        host=POSTGRES_HOST, database=POSTGRES_DB,
        user=POSTGRES_USER, password=POSTGRES_PASSWORD, port=POSTGRES_PORT
    )
    cursor = conn.cursor()
    
    # Try different scenarios
    # 1: Too many args
    try:
        cursor.execute("SELECT 1", (1, 2))
    except Exception as e:
        print("Test 1:", repr(e))
        
    # 2: Too few args
    try:
        cursor.execute("SELECT %s", ())
    except Exception as e:
        print("Test 2:", repr(e))
        
    # 3: Named parameters but passed as tuple
    try:
        cursor.execute("SELECT %(x)s", (1,))
    except Exception as e:
        print("Test 3:", repr(e))
        
except Exception as e:
    print(e)
