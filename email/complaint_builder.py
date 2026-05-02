import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


def build_complaint_object(msg, clean_text, db, attachments=None):

    from_header = msg.get("From", "")
    subject = msg.get("Subject", "(No Subject)")
    message_id = msg.get("Message-ID", "")
    date_header = msg.get("Date")

    try:
        received_at = parsedate_to_datetime(date_header).strftime("%Y-%m-%d %H:%M:%S") if date_header else datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        received_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    # Extract email and name from "Name <email>" format
    if "<" in from_header:
        customer_name = from_header.split("<")[0].strip().strip('"') or None
        customer_email = from_header.split("<")[1].replace(">", "").strip()
    else:
        customer_name = None
        customer_email = from_header.strip() or None

    # Sequential IDs
    complaint_number = db.get_next_complaint_number()
    complaint_id = f"EM{complaint_number:03d}"

    repeat_count = db.count_by_email(customer_email)

    # Extract attachment filename (first attachment, or None)
    file_name = None
    if attachments:
        file_name = attachments[0].get("filename")

    complaint = {
        "complaint_id": complaint_id,
        "customer_name": customer_name,
        "customer_email": customer_email,
        "customer_phone": None,          # Not available via email headers
        "channel": "email",
        "subject": subject,
        "text": clean_text or None,
        "file_name": file_name,
        "repeat_count": repeat_count,
        "date_received": received_at,
        "created_at": created_at,
        "message_id": message_id or None,  # Used for deduplication
    }

    return complaint