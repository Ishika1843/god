def extract_attachments(msg):
    """
    Walk the MIME parts of an email and return a list of attachment dicts.

    Each dict contains:
        filename     - original filename (or "unnamed_attachment")
        content_type - MIME type (e.g. "application/pdf")
        size         - length of raw bytes
        data         - raw bytes (used for DB insert, stripped before Kafka)
    """
    attachments = []

    if not msg.is_multipart():
        return attachments

    for part in msg.walk():
        content_disposition = str(part.get("Content-Disposition", ""))

        # Skip parts without a file attachment
        if "attachment" not in content_disposition and "inline" not in content_disposition:
            continue

        filename = part.get_filename()
        if not filename:
            # Some inline images / attachments lack a filename
            content_type = part.get_content_type()
            if content_type and content_type.startswith(("image/", "application/", "audio/", "video/")):
                ext = content_type.split("/")[-1]
                filename = f"unnamed_attachment.{ext}"
            else:
                continue  # likely a text/plain part, not a real attachment

        data = part.get_payload(decode=True)
        if data is None:
            continue

        attachments.append({
            "filename": filename,
            "content_type": part.get_content_type(),
            "size": len(data),
            "data": data,
        })

    return attachments
