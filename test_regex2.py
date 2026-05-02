import re
TRUSTPILOT_SQL_SNIPPET = "SELECT -- Trustpilot source: https://www.trustpilot.com/review/amazon.com r.complaint_id, r.subject, r.review_text, r.timestamp, r.repeat_count, r.channel, NULL as file_name, r.rating, r.platform FROM trustpilot_reviews r LEFT JOIN intent i ON r.complaint_id = i.complaint_id WHERE i.complaint_id IS NULL ORDER BY r.timestamp ASC LIMIT 20"

clean_1 = re.sub(r'--\s*Trustpilot source:\s*\S+', '', TRUSTPILOT_SQL_SNIPPET, flags=re.IGNORECASE).strip()
print("Clean 1:", clean_1)
