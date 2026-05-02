import psycopg2
import re

sql = "SELECT -- Trustpilot source: https://www.trustpilot.com/review/amazon.com r.complaint_id, r.subject, r.review_text, r.timestamp, r.repeat_count, r.channel, NULL as file_name, r.rating, r.platform FROM trustpilot_reviews r LEFT JOIN intent i ON r.complaint_id = i.complaint_id WHERE i.complaint_id IS NULL ORDER BY r.timestamp ASC LIMIT 20"

cleaned_sql = re.sub(r'LIMIT\s+\d+', 'LIMIT %s', sql, flags=re.IGNORECASE)
print(cleaned_sql)

# Simulate what psycopg2 does with cursor.mogrify to see formatting errors
import psycopg2.extensions
try:
    conn = psycopg2.connect("dbname=postgres") # assuming a local postgres to test mogrify
except:
    pass

try:
    import builtins
    if "cursor" not in builtins.__dict__:
        pass
except:
    pass

