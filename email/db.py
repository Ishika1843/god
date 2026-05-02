# import json
# import base64
# import psycopg2
# from config import *

# class Database:

#     def __init__(self):
#         self.conn = psycopg2.connect(
#             host=POSTGRES_HOST,
#             database=POSTGRES_DB,
#             user=POSTGRES_USER,
#             password=POSTGRES_PASSWORD,
#             port=POSTGRES_PORT
#         )
#         self.conn.autocommit = True
#         self.cursor = self.conn.cursor()

#     def init_table(self):
#         # Complaints table
#         self.cursor.execute("""
#             CREATE TABLE IF NOT EXISTS complaints (
#                 complaint_id TEXT PRIMARY KEY,
#                 customer_id TEXT,
#                 customer_email TEXT,
#                 subject TEXT,
#             text TEXT,
#             received_at TIMESTAMP,
#             message_id TEXT UNIQUE,
#             attachments JSONB DEFAULT '[]',
#             created_at TIMESTAMP DEFAULT NOW()
#         )
#         """)

#         # Customers table to track sequential IDs per email
#         self.cursor.execute("""
#         CREATE TABLE IF NOT EXISTS customers (
#             customer_id TEXT PRIMARY KEY,
#             customer_email TEXT UNIQUE,
#             created_at TIMESTAMP DEFAULT NOW()
#         )
#         """)

#         # Migration guards
#         self.cursor.execute("""
#         DO $$
#         BEGIN
#             IF NOT EXISTS (
#                 SELECT 1 FROM information_schema.columns
#                 WHERE table_name = 'complaints' AND column_name = 'customer_id'
#             ) THEN
#                 ALTER TABLE complaints ADD COLUMN customer_id TEXT;
#             END IF;
#             IF NOT EXISTS (
#                 SELECT 1 FROM information_schema.columns
#                 WHERE table_name = 'complaints' AND column_name = 'attachments'
#             ) THEN
#                 ALTER TABLE complaints ADD COLUMN attachments JSONB DEFAULT '[]';
#             END IF;
#         END $$;
#         """)
#     def is_duplicate(self, message_id):
#         self.cursor.execute(
#             "SELECT 1 FROM complaints WHERE message_id = %s",
#             (message_id,)
#         )
#         return self.cursor.fetchone() is not None

#     def count_by_email(self, email):
#         self.cursor.execute(
#             "SELECT COUNT(*) FROM complaints WHERE customer_email = %s",
#             (email,)
#         )
#         return self.cursor.fetchone()[0]

#     def insert_complaint(self, complaint, attachments=None):
#         att_json = []
#         if attachments:
#             att_json = [
#                 {
#                     "filename": att["filename"],
#                     "content_type": att["content_type"],
#                     "size": att["size"],
#                     "data": base64.b64encode(att["data"]).decode("utf-8"),
#                 }
#                 for att in attachments
#             ]
#         self.cursor.execute("""
#         INSERT INTO complaints
#         (complaint_id, customer_id, customer_email, subject, text, received_at, message_id, attachments)
#         VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
#         """, (
#             complaint["complaint_id"],
#             complaint["customer_id"],             # New field
#             complaint["customer_email"],
#             complaint["subject"],
#             complaint["text"],
#             complaint["metadata"]["received_at"],
#             complaint["metadata"]["message_id"],
#             json.dumps(att_json),
#         ))


#     def get_next_complaint_number(self):
#         self.cursor.execute("SELECT COUNT(*) FROM complaints")
#         count = self.cursor.fetchone()[0]
#         return count + 1

#     def get_or_create_customer_id(self, email):
#         email = email.lower()
#         # Check if customer already exists
#         self.cursor.execute(
#             "SELECT customer_id FROM customers WHERE customer_email = %s",
#             (email,)
#         )
#         row = self.cursor.fetchone()
#         if row:
#             return row[0]
#         # Create new sequential customer ID
#         self.cursor.execute("SELECT COUNT(*) FROM customers")
#         count = self.cursor.fetchone()[0]
#         customer_id = f"PMC{count + 1:03d}"
#         self.cursor.execute(
#             "INSERT INTO customers (customer_id, customer_email) VALUES (%s, %s)",
#             (customer_id, email)
#         )
#         return customer_id



import json
import uuid
import base64
import psycopg2
from config import *

class Database:
    def __init__(self):
        self.conn = psycopg2.connect(
            host=POSTGRES_HOST,
            database=POSTGRES_DB,
            user=POSTGRES_USER,
            password=POSTGRES_PASSWORD,
            port=POSTGRES_PORT
        )
        self.conn.autocommit = True
        self.cursor = self.conn.cursor()

    def init_table(self):
        # Complaints table
        self.cursor.execute("""
        CREATE TABLE IF NOT EXISTS complaints (
            complaint_id TEXT PRIMARY KEY,
            customer_name TEXT,
            customer_email TEXT,
            customer_phone TEXT,
            channel TEXT,
            subject TEXT,
            text TEXT,
            file_name TEXT,
            repeat_count INT DEFAULT 0,
            date_received TIMESTAMP,
            created_at TIMESTAMP DEFAULT NOW(),
            message_id TEXT UNIQUE
        )
        """)

        # Migration guards for existing tables
        self.cursor.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'complaints' AND column_name = 'customer_email'
            ) THEN
                ALTER TABLE complaints ADD COLUMN customer_email TEXT;
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'complaints' AND column_name = 'customer_name'
            ) THEN
                ALTER TABLE complaints ADD COLUMN customer_name TEXT;
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'complaints' AND column_name = 'customer_phone'
            ) THEN
                ALTER TABLE complaints ADD COLUMN customer_phone TEXT;
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'complaints' AND column_name = 'file_name'
            ) THEN
                ALTER TABLE complaints ADD COLUMN file_name TEXT;
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'complaints' AND column_name = 'repeat_count'
            ) THEN
                ALTER TABLE complaints ADD COLUMN repeat_count INT DEFAULT 0;
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'complaints' AND column_name = 'date_received'
            ) THEN
                ALTER TABLE complaints ADD COLUMN date_received TIMESTAMP;
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'complaints' AND column_name = 'message_id'
            ) THEN
                ALTER TABLE complaints ADD COLUMN message_id TEXT UNIQUE;
            END IF;
        END $$;
        """)

        # Attachments table
        self.cursor.execute("""
        CREATE TABLE IF NOT EXISTS attachments (
            id              SERIAL PRIMARY KEY,
            complaint_id    TEXT REFERENCES complaints(complaint_id) ON DELETE CASCADE,
            filename        TEXT,
            content_type    TEXT,
            size            INT,
            data            BYTEA,
            created_at      TIMESTAMP DEFAULT NOW()
        )
        """)
        self.cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_attachments_complaint_id ON attachments(complaint_id);
        """)

    def is_duplicate(self, message_id):
        self.cursor.execute(
            "SELECT 1 FROM complaints WHERE message_id = %s",
            (message_id,)
        )
        return self.cursor.fetchone() is not None

    def count_by_email(self, email):
        if not email:
            return 0
        self.cursor.execute(
            "SELECT COUNT(*) FROM complaints WHERE customer_email = %s",
            (email,)
        )
        return self.cursor.fetchone()[0]

    def get_next_complaint_number(self):
        self.cursor.execute("SELECT COUNT(*) FROM complaints")
        count = self.cursor.fetchone()[0]
        return count + 1

    def insert_complaint(self, complaint, attachments=None):
        self.cursor.execute("""
        INSERT INTO complaints (
            complaint_id, customer_name, customer_email,
            customer_phone, channel, subject, text, file_name,
            repeat_count, date_received, created_at, message_id
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            complaint["complaint_id"],
            complaint["customer_name"],
            complaint["customer_email"],
            complaint["customer_phone"],
            complaint["channel"],
            complaint["subject"],
            complaint["text"],
            complaint["file_name"],
            complaint["repeat_count"],
            complaint["date_received"],
            complaint["created_at"],
            complaint.get("message_id"),
        ))

        # Save each attachment's binary data to the attachments table
        if attachments:
            for att in attachments:
                self.cursor.execute("""
                INSERT INTO attachments (complaint_id, filename, content_type, size, data)
                VALUES (%s, %s, %s, %s, %s)
                """, (
                    complaint["complaint_id"],
                    att.get("filename"),
                    att.get("content_type"),
                    att.get("size"),
                    psycopg2.Binary(att["data"]) if att.get("data") else None,
                ))

    def close(self):
        self.cursor.close()
        self.conn.close()