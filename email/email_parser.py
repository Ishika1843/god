from email_reply_parser import EmailReplyParser

def extract_clean_text(msg):
    body = ""

    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            if content_type == "text/plain":
                body = part.get_payload(decode=True).decode(errors="ignore")
                break
    else:
        body = msg.get_payload(decode=True).decode(errors="ignore")

    clean_text = EmailReplyParser.parse_reply(body)
    return clean_text.strip()