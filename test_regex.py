import re

TRUSTPILOT_SQL_SNIPPET = "SELECT -- Trustpilot source: https://www.trustpilot.com/review/amazon.com r.complaint_id, r.subject, r.review_text, r.timestamp, r.repeat_count, r.channel, NULL as file_name, r.rating, r.platform FROM trustpilot_reviews r LEFT JOIN intent i ON r.complaint_id = i.complaint_id WHERE i.complaint_id IS NULL ORDER BY r.timestamp ASC LIMIT 20"

clean_snippet = re.sub(r'--\s*Trustpilot.*?(?=\s+r\.complaint_id|\s+SELECT|\s+FROM|\s+r\.|https?://\S+)', '', TRUSTPILOT_SQL_SNIPPET).strip()
print("1st attempt:", clean_snippet)

clean_snippet2 = re.sub(r'--[^\s]+.*?(https?://\S+)', '', TRUSTPILOT_SQL_SNIPPET)
print("2nd:", clean_snippet2)

clean_snippet3 = re.sub(r'-- .*? (https?://\S+|\S+\.\S+)', '', TRUSTPILOT_SQL_SNIPPET)
print("3rd:", clean_snippet3)
