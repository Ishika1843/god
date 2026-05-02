import psycopg2
from config import POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_PORT
import json, re

DOMAIN_CONFIG_PATH = "domain_config.json"
domain_config = json.load(open(DOMAIN_CONFIG_PATH))
TRUSTPILOT_SQL_SNIPPET = domain_config.get("trustpilot_sql_snippet", "")

conn = psycopg2.connect(
    host=POSTGRES_HOST, database=POSTGRES_DB,
    user=POSTGRES_USER, password=POSTGRES_PASSWORD, port=POSTGRES_PORT
)
cursor = conn.cursor()
BATCH_SIZE = 20

print("SQL:", TRUSTPILOT_SQL_SNIPPET)

try:
    if TRUSTPILOT_SQL_SNIPPET:
        if '%s' in TRUSTPILOT_SQL_SNIPPET:
            print("Path 1. Sql:", TRUSTPILOT_SQL_SNIPPET)
            cursor.execute(TRUSTPILOT_SQL_SNIPPET, (BATCH_SIZE,))
        else:
            cleaned_sql = re.sub(r'LIMIT\s+\d+', 'LIMIT %s', TRUSTPILOT_SQL_SNIPPET, flags=re.IGNORECASE)
            print("Path 2. Cleaned:", cleaned_sql)
            if '%s' in cleaned_sql:
                cursor.execute(cleaned_sql, (BATCH_SIZE,))
            else:
                cursor.execute(TRUSTPILOT_SQL_SNIPPET + " LIMIT %s", (BATCH_SIZE,))
except Exception as e:
    import traceback
    traceback.print_exc()

