# import json
# import time
# from imap_client import IMAPIdleClient
# from email_parser import extract_clean_text
# from attachment_extractor import extract_attachments
# from complaint_builder import build_complaint_object
# from producer import send_to_kafka
# from db import Database

# # ─── Toggle ───────────────────────────────────────────────────────────────────
# # True  → uses your real PostgreSQL (credentials from .env)
# # False → uses MockDB (no Postgres needed, good for offline testing)
# USE_REAL_DB = True
# # ──────────────────────────────────────────────────────────────────────────────

# RECONNECT_DELAY = 5  # seconds to wait before reconnecting after a failure


# class MockDB:
#     """Offline stub — no Postgres needed."""

#     def count_by_email(self, email):
#         return 0

#     def is_duplicate(self, message_id):
#         return False

#     def get_next_complaint_number(self):
#         return 1

#     def insert_complaint(self, complaint, attachments=None):
#         pass


# def process_email(msg, raw_email, db):
#     """Process a single email through the full pipeline."""
#     message_id = msg.get("Message-ID", "")

#     if db.is_duplicate(message_id):
#         print(f"⏭️  Skipping duplicate: {message_id}")
#         return

#     clean_text = extract_clean_text(msg)

#     # ── Attachments ──────────────────────────────────────────────────────
#     attachments = extract_attachments(msg)
#     if attachments:
#         print(f"📎 Found {len(attachments)} attachment(s): "
#               + ", ".join(a['filename'] for a in attachments))
#     else:
#         print("📎 No attachments")

#     complaint = build_complaint_object(msg, clean_text, db, attachments)

#     print("\n===== PARSED COMPLAINT =====")
#     print(json.dumps(complaint, indent=2, default=str))
#     print("============================\n")

#     if USE_REAL_DB:
#         db.insert_complaint(complaint, attachments)
#         if attachments:
#             print(f"📎 Saved {len(attachments)} attachment(s) to PostgreSQL")
#         print(f"✅ Saved complaint {complaint['complaint_id']} to PostgreSQL")

#     send_to_kafka(complaint)


# def process_batch(emails, db):
#     """Process a batch of emails."""
#     for msg, raw_email in emails:
#         try:
#             process_email(msg, raw_email, db)
#         except Exception as e:
#             print(f"❌ Error processing email: {e}")


# def run_idle_listener():
#     """Main loop — connects to IMAP, catches up on unseen mail, then IDLEs forever."""

#     # ── Database ──────────────────────────────────────────────────────────
#     if USE_REAL_DB:
#         try:
#             db = Database()
#             db.init_table()
#             # Verify tables exist
#             db.cursor.execute("SELECT 1 FROM complaints LIMIT 1")
#             print("✅ Connected to PostgreSQL — tables verified")
#         except Exception as e:
#             print(f"❌ Database setup failed: {e}")
#             raise
#     else:
#         db = MockDB()
#         print("⚠️  Using MockDB (PostgreSQL not connected)")

#     # ── IMAP ──────────────────────────────────────────────────────────────
#     client = IMAPIdleClient()

#     # ── Catch-up: process any emails that arrived while we were offline ──
#     print("\n📥 Checking for unseen emails (catch-up)...")
#     unseen = client.fetch_unseen_emails()
#     if unseen:
#         print(f"📨 Found {len(unseen)} unseen email(s) — processing...")
#         process_batch(unseen, db)
#     else:
#         print("📭 No unseen emails — all caught up")

#     # ── IDLE loop ─────────────────────────────────────────────────────────
#     print("\n🔄 Entering IDLE mode — waiting for new emails...\n")

#     while True:
#         try:
#             new_emails = client.wait_for_new_emails()

#             if new_emails:
#                 print(f"\n📨 {len(new_emails)} new email(s) received!")
#                 process_batch(new_emails, db)
#                 print("🔄 Resuming IDLE mode...\n")
#             # else: timeout, re-enter IDLE silently

#         except KeyboardInterrupt:
#             print("\n\n🛑 Shutting down gracefully...")
#             client.close()
#             if USE_REAL_DB:
#                 db.close()
#             print("👋 Bye!")
#             return

#         except Exception as e:
#             print(f"\n⚠️  Connection error: {e}")
#             print(f"⏳ Reconnecting in {RECONNECT_DELAY}s...")
#             time.sleep(RECONNECT_DELAY)
#             try:
#                 client.reconnect()
#                 print("🔄 Reconnected — resuming IDLE mode...\n")
#             except Exception as re_err:
#                 print(f"❌ Reconnection failed: {re_err}")
#                 print(f"⏳ Retrying in {RECONNECT_DELAY}s...")
#                 time.sleep(RECONNECT_DELAY)


# if __name__ == "__main__":
#     run_idle_listener()







import json
import time
import logging
from imap_client import IMAPIdleClient
from email_parser import extract_clean_text
from attachment_extractor import extract_attachments
from complaint_builder import build_complaint_object
from producer import send_to_kafka
from db import Database

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("pipeline.log", encoding="utf-8")
    ]
)
log = logging.getLogger(__name__)

USE_REAL_DB     = True
RECONNECT_DELAY = 5


class MockDB:
    def count_by_email(self, email):           return 0
    def is_duplicate(self, message_id):        return False
    def get_next_complaint_number(self):        return 1
    def insert_complaint(self, complaint, attachments=None): pass
    def close(self):                            pass


def process_email(msg, raw_email, db, intent_queue=None):
    """Process a single email — saves to DB then immediately triggers intent agent."""
    message_id = msg.get("Message-ID", "")

    if db.is_duplicate(message_id):
        log.info(f"⏭️  Skipping duplicate: {message_id}")
        return

    clean_text  = extract_clean_text(msg)
    attachments = extract_attachments(msg)

    if attachments:
        log.info(f"📎 Found {len(attachments)} attachment(s): "
                 + ", ".join(a['filename'] for a in attachments))
    else:
        log.info("📎 No attachments")

    complaint = build_complaint_object(msg, clean_text, db, attachments)

    log.info("\n===== PARSED COMPLAINT =====")
    log.info(json.dumps(complaint, indent=2, default=str))
    log.info("============================\n")

    if USE_REAL_DB:
        db.insert_complaint(complaint, attachments)
        if attachments:
            log.info(f"📎 Saved {len(attachments)} attachment(s) to PostgreSQL")
        log.info(f"✅ Saved complaint {complaint['complaint_id']} to PostgreSQL")

        # ── Immediately push to intent queue ──────────────────────────────────
        if intent_queue is not None:
            intent_queue.put(complaint["complaint_id"])
            log.info(f"⚡ Pushed {complaint['complaint_id']} to intent queue")

    send_to_kafka(complaint)


def process_batch(emails, db, intent_queue=None):
    for msg, raw_email in emails:
        try:
            process_email(msg, raw_email, db, intent_queue=intent_queue)
        except Exception as e:
            log.error(f"❌ Error processing email: {e}")


def run_idle_listener(intent_queue=None):
    """Main IMAP loop."""

    if USE_REAL_DB:
        try:
            db = Database()
            db.init_table()
            db.cursor.execute("SELECT 1 FROM complaints LIMIT 1")
            log.info("✅ Connected to PostgreSQL — tables verified")
        except Exception as e:
            log.error(f"❌ Database setup failed: {e}")
            raise
    else:
        db = MockDB()
        log.warning("⚠️  Using MockDB (PostgreSQL not connected)")

    client = IMAPIdleClient()

    log.info("\n📥 Checking for unseen emails (catch-up)...")
    unseen = client.fetch_unseen_emails()
    if unseen:
        log.info(f"📨 Found {len(unseen)} unseen email(s) — processing...")
        process_batch(unseen, db, intent_queue=intent_queue)
    else:
        log.info("📭 No unseen emails — all caught up")

    log.info("\n🔄 Entering IDLE mode — waiting for new emails...\n")

    while True:
        try:
            new_emails = client.wait_for_new_emails()

            if new_emails:
                log.info(f"\n📨 {len(new_emails)} new email(s) received!")
                process_batch(new_emails, db, intent_queue=intent_queue)
                log.info("🔄 Resuming IDLE mode...\n")

        except KeyboardInterrupt:
            log.info("\n\n🛑 Shutting down gracefully...")
            client.close()
            if USE_REAL_DB:
                db.close()
            log.info("👋 Bye!")
            return

        except Exception as e:
            log.error(f"\n⚠️  Connection error: {e}")
            log.info(f"⏳ Reconnecting in {RECONNECT_DELAY}s...")
            time.sleep(RECONNECT_DELAY)
            try:
                client.reconnect()
                log.info("🔄 Reconnected — resuming IDLE mode...\n")
            except Exception as re_err:
                log.error(f"❌ Reconnection failed: {re_err}")
                time.sleep(RECONNECT_DELAY)


if __name__ == "__main__":
    run_idle_listener()