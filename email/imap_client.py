import email
import time
from imapclient import IMAPClient
from config import IMAP_SERVER, IMAP_EMAIL, IMAP_PASSWORD

IDLE_TIMEOUT = 300  # seconds (5 minutes) before re-entering IDLE


class IMAPIdleClient:
    """Persistent IMAP connection with IDLE support for real-time email notifications."""

    def __init__(self):
        self.server = None
        self._connect()

    def _connect(self):
        """Connect, login, and select INBOX."""
        print(f"📡 Connecting to {IMAP_SERVER}...")
        self.server = IMAPClient(IMAP_SERVER, ssl=True)
        self.server.login(IMAP_EMAIL, IMAP_PASSWORD)
        self.server.select_folder("INBOX")
        print("📬 INBOX selected — ready")

    def reconnect(self):
        """Re-establish the connection after a drop."""
        print("🔄 Reconnecting to IMAP server...")
        try:
            self.close()
        except Exception:
            pass
        self._connect()

    def fetch_unseen_emails(self):
        """Fetch all current unseen emails (used for initial catch-up)."""
        messages = self.server.search(["UNSEEN"])
        if not messages:
            return []
        return self._fetch_messages(messages)

    def wait_for_new_emails(self, timeout=IDLE_TIMEOUT):
        """
        Enter IDLE mode and block until the server notifies of new mail
        or the timeout expires.

        Returns a list of (email.message.Message, raw_bytes) tuples,
        or an empty list on timeout / no new mail.
        """
        self.server.idle()

        try:
            responses = self.server.idle_check(timeout=timeout)
        except Exception:
            # Connection may have been lost during IDLE
            raise
        finally:
            try:
                self.server.idle_done()
            except Exception:
                pass

        # Check if any response indicates new mail (EXISTS)
        has_new_mail = any(
            resp[1] == b"EXISTS" for resp in responses if len(resp) >= 2
        )

        if has_new_mail:
            return self.fetch_unseen_emails()

        return []

    def _fetch_messages(self, message_ids):
        """Fetch and parse a list of message UIDs."""
        email_data = self.server.fetch(message_ids, ["RFC822"])
        parsed = []
        for msg_id, data in email_data.items():
            raw_email = data[b"RFC822"]
            msg = email.message_from_bytes(raw_email)
            parsed.append((msg, raw_email))
        return parsed

    def close(self):
        """Logout and disconnect cleanly."""
        if self.server:
            try:
                self.server.logout()
            except Exception:
                pass
            self.server = None