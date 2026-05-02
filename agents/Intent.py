import os
import re
import time
import json
import logging
import psycopg2
import psycopg2.pool
from typing import Optional
from langchain_groq import ChatGroq
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser
from langchain_ollama import ChatOllama
from langsmith import traceable
from config import (
    POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER,
    POSTGRES_PASSWORD, POSTGRES_PORT, GROQ_API_KEY
)

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("intent_agent.log", encoding="utf-8")
    ]
)
log = logging.getLogger(__name__)

# ── Intent mode selector ──────────────────────────────────────────────────────
# Set to True to use RAG-based classification instead of the 3-stage LLM pipeline.
# Can be flipped at runtime via set_intent_mode() before the agent starts.
USE_RAG: bool = False

def set_intent_mode(use_rag: bool):
    """Switch between standard 3-stage LLM mode and RAG mode."""
    global USE_RAG
    USE_RAG = use_rag
    mode_str = "RAG (document-augmented)" if use_rag else "Standard (3-stage LLM)"
    log.info(f"⚙️  Intent mode set to: {mode_str}")


# ── Constants ─────────────────────────────────────────────────────────────────
MODEL_PRIMARY  = "llama3.1:8b"
MODEL_FALLBACK = "llama3.1:8b"
MAX_RETRIES          = 3
RETRY_BACKOFF        = 2
MAX_TEXT_LENGTH      = 4000
BATCH_SIZE           = 20
CONFIDENCE_THRESHOLD = 0.5
VAGUE_BODY_THRESHOLD = 20    # words — below this, body is considered vague

# ── Domain Config Loader ──────────────────────────────────────────────────────
DOMAIN_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "domain_config.json")
domain_config = {}
if os.path.exists(DOMAIN_CONFIG_PATH):
    try:
        with open(DOMAIN_CONFIG_PATH, "r", encoding="utf-8") as f:
            domain_config = json.load(f)
            log.info(f"⚙️ Loaded domain config from {DOMAIN_CONFIG_PATH}")
    except Exception as e:
        log.warning(f"⚠️ Failed to load domain config: {e}")

TRUSTPILOT_SQL_SNIPPET = domain_config.get("trustpilot_sql_snippet", "")

if domain_config and "categories" in domain_config:
    VALID_COMPLAINT_TYPES = set(domain_config["categories"])
else:
    VALID_COMPLAINT_TYPES = {
        "fraud", "service_failure", "billing_error",
        "product_complaint", "account_issue", "general_inquiry", "unknown"
    }

VALID_PRIORITIES = {"low", "medium", "high", "critical"}
VALID_SENTIMENTS = {"neutral", "frustrated", "angry", "satisfied"}
PRIORITY_ORDER   = ["low", "medium", "high", "critical"]

# ── Rule-based keyword classifier ─────────────────────────────────────────────
KEYWORD_RULES = [
    ("fraud", [
        "fraud", "unauthorized transaction", "unauthorized charge",
        "stolen", "scam", "phishing", "identity theft", "hacked",
        "suspicious transaction", "not me", "i did not make"
    ]),
    ("billing_error", [
        "overcharged", "wrong charge", "extra fee", "unauthorized fee",
        "duplicate charge", "double charged", "refund", "wrong amount",
        "billed incorrectly", "invoice error", "charged twice"
    ]),
    ("service_failure", [
        "cannot access", "unable to access", "not working", "portal down",
        "website down", "app not working", "app crashed", "system error",
        "outage", "not loading", "login failed", "cannot log in",
        "unable to log in", "page error", "500 error", "404 error",
        "service unavailable", "transaction failed", "payment failed",
        "despite correct credentials", "correct password"
    ]),
    ("account_issue", [
        "forgot password", "reset password", "change password",
        "update details", "kyc", "account suspended", "account blocked",
        "close account", "account closure", "nominee", "update phone",
        "update email", "change address"
    ]),
    ("product_complaint", [
        "defective", "broken", "damaged", "card not working",
        "cheque", "chequebook", "debit card issue", "credit card issue",
        "card blocked", "card declined", "card expired"
    ]),
]

# Keywords that only count in BODY, never subject
LEGAL_ESCALATION_KEYWORDS = [
    "legal action", "rbi", "consumer court",
    "police", "lawsuit", "court notice"
]

# Subject words that indicate possible manipulation
SUBJECT_URGENCY_WORDS = [
    "critical", "urgent", "emergency", "asap",
    "immediate", "high priority", "important"
]

def rule_based_classify(text: str, subject: str) -> Optional[str]:
    """Keyword pre-classifier — only scans body text, not subject."""
    body_lower = text.lower()
    for complaint_type, keywords in KEYWORD_RULES:
        for keyword in keywords:
            if keyword in body_lower:
                log.info(f"   📌 Rule match: '{keyword}' → {complaint_type}")
                return complaint_type
    return None

# ── LLM setup ─────────────────────────────────────────────────────────────────
_primary_llm = ChatOllama(
    model="llama3.1:8b",
    temperature=0.1,
    num_predict=512,       # equivalent to max_tokens
)

_fallback_llm = ChatOllama(
    model="llama3.1:8b",   # same model as fallback since we only have one locally
    temperature=0.2,       # slightly higher temp as fallback
    num_predict=512,
)

llm_with_fallback = _primary_llm.with_fallbacks([_fallback_llm])

# ── Prompts ───────────────────────────────────────────────────────────────────
_cls_tmpl = domain_config.get("classification_prompt") or """
You are an expert complaint classification agent for a banking and financial services company.
Your classification will be used to route complaints to the correct team — mistakes cause real delays for customers.

Analyze the complaint below and return a JSON object with EXACTLY these fields:
- "complaint_type": one of [fraud, service_failure, billing_error, product_complaint, account_issue, general_inquiry, unknown]
- "confidence": float between 0 and 1
- "priority": one of [low, medium, high, critical]
- "sentiment": one of [neutral, frustrated, angry, satisfied]
- "summary": a single sentence summary of the complaint (max 100 words)
- "reasoning": one sentence explaining your classification decision (max 100 words)

Complaint details:
- ID: {complaint_id}
- Channel: {channel}
- Subject: {subject}
- Text: {text}
- Repeat Count: {repeat_count}
- Has Attachment: {has_attachment}
- Received At: {timestamp}
{rule_hint}

⚠️  ANTI-MANIPULATION RULES (apply these first, before anything else):
- DO NOT trust the subject line for priority determination
- A subject saying "critical", "urgent", or "emergency" does NOT make priority=critical
- Priority must be based ONLY on the actual content and severity in the BODY text
- If body text is vague, short (under 20 words), or lacks real detail → priority=low, confidence < 0.5
- If subject claims urgency but body says "hello" or is near-empty → complaint_type=unknown, priority=low, confidence=0.1

Classification rules (apply in strict priority order):
1. FRAUD (priority=critical):
   Body keywords: fraud, unauthorized, stolen, scam, phishing, hacked, suspicious transaction, identity theft
   → Any complaint involving money leaving without the customer's consent

2. BILLING_ERROR (priority=high):
   Body keywords: overcharged, wrong charge, extra fee, duplicate charge, refund, billed incorrectly, charged twice
   → Incorrect charges or wrong amounts on statement

3. SERVICE_FAILURE (priority=high):
   Body keywords: cannot access, unable to access, portal down, not working, login failed,
                  app crashed, system error, outage, despite correct credentials
   ⚠️  KEY RULE: "Unable to log in despite correct credentials" = service_failure
   The SYSTEM is broken — this is NOT an account_issue

4. ACCOUNT_ISSUE (priority=medium):
   Body keywords: forgot password, reset password, KYC, account suspended, close account, update details
   ⚠️  KEY RULE: Only use if the USER needs to take action, NOT if the system is broken

5. PRODUCT_COMPLAINT (priority=medium):
   Body keywords: defective, broken, card not working, card declined, cheque issue

6. GENERAL_INQUIRY (priority=low):
   → Information requests, no actual complaint

Priority rules:
- repeat_count > 2: bump priority one level up
- repeat_count > 5: set critical ONLY if body has real complaint content (20+ words)
- "legal action", "RBI", "consumer court" in BODY only: bump to critical
- Vague body under 20 words with urgency in subject: DO NOT escalate, flag as unknown

Return ONLY a valid JSON object. No markdown. No explanation. No extra text.
"""
CLASSIFICATION_PROMPT = ChatPromptTemplate.from_template(_cls_tmpl)

_ver_tmpl = domain_config.get("verification_prompt") or """
You are a senior complaint auditor at a banking company.
A junior agent classified the complaint below as: "{predicted_type}"

Your job is to INDEPENDENTLY verify if this classification is correct.
Re-read the complaint carefully and return your OWN classification.

Return a JSON object with EXACTLY these fields:
- "complaint_type": one of [fraud, service_failure, billing_error, product_complaint, account_issue, general_inquiry, unknown]
- "confidence": float between 0 and 1
- "agree": true if you agree with "{predicted_type}", false if you disagree
- "priority": one of [low, medium, high, critical]
- "sentiment": one of [neutral, frustrated, angry, satisfied]
- "reasoning": one sentence explaining your decision

Complaint:
Subject: {subject}
Text: {text}
Repeat Count: {repeat_count}

⚠️  Anti-manipulation: Do NOT use subject line words like "critical" or "urgent" to set priority.
Priority must come from body content only.

Key distinctions:
- "Cannot access portal despite correct credentials" = service_failure (system broken)
- "Forgot password / need to reset" = account_issue (user action needed)
- "Unauthorized charge / money missing" = fraud or billing_error
- Vague body (under 20 words) = unknown, priority=low regardless of subject

Return ONLY a valid JSON object. No markdown. No extra text.
"""
VERIFICATION_PROMPT = ChatPromptTemplate.from_template(_ver_tmpl)

_tie_tmpl = domain_config.get("tiebreaker_prompt") or """
You are the chief complaint analyst at a major bank.
Two agents disagreed on how to classify this complaint:

Agent 1 said: "{type_1}" (confidence: {conf_1})
Agent 2 said: "{type_2}" (confidence: {conf_2})

Read the complaint carefully and make the FINAL decision.

Complaint:
Subject: {subject}
Text: {text}

⚠️  Anti-manipulation: Subject line words like "critical" or "urgent" must NOT influence priority.
Base your decision entirely on body content.

Return a JSON object with EXACTLY:
- "complaint_type": your final decision
- "confidence": float between 0 and 1
- "priority": one of [low, medium, high, critical]
- "sentiment": one of [neutral, frustrated, angry, satisfied]
- "reasoning": one sentence explaining your final decision

Return ONLY valid JSON. No markdown. No extra text.
"""
TIEBREAKER_PROMPT = ChatPromptTemplate.from_template(_tie_tmpl)

# ── Chains ────────────────────────────────────────────────────────────────────
classification_chain = CLASSIFICATION_PROMPT | llm_with_fallback | JsonOutputParser()
verification_chain   = VERIFICATION_PROMPT   | llm_with_fallback | JsonOutputParser()
tiebreaker_chain     = TIEBREAKER_PROMPT     | llm_with_fallback | JsonOutputParser()

# ── Connection pool ───────────────────────────────────────────────────────────
_pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None

def get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    global _pool
    if _pool is None or _pool.closed:
        log.info("🔌 Initializing DB connection pool...")
        _pool = psycopg2.pool.ThreadedConnectionPool(
            minconn=1, maxconn=5,
            host=POSTGRES_HOST, database=POSTGRES_DB,
            user=POSTGRES_USER, password=POSTGRES_PASSWORD,
            port=POSTGRES_PORT, connect_timeout=10,
        )
    return _pool

def get_conn():
    return get_pool().getconn()

def release_conn(conn):
    try:
        get_pool().putconn(conn)
    except Exception:
        pass

# ── Init intent table ─────────────────────────────────────────────────────────
def init_intent_table():
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS intent (
            complaint_id        TEXT PRIMARY KEY,
            subject             TEXT,
            text                TEXT,
            timestamp           TIMESTAMP,
            repeat_count        INT,
            channel             TEXT,
            attachment          TEXT,
            complaint_type      TEXT,
            confidence          FLOAT,
            priority            TEXT,
            sentiment           TEXT,
            summary             TEXT,
            reasoning           TEXT,
            needs_review        BOOLEAN DEFAULT FALSE,
            processed_at        TIMESTAMP DEFAULT NOW(),
            model_used          TEXT,
            processing_ms       INT,
            retry_count         INT DEFAULT 0,
            error_message       TEXT,
            rule_hint           TEXT,
            verified            BOOLEAN DEFAULT FALSE,
            verifier_agreed     BOOLEAN,
            tiebreaker_used     BOOLEAN DEFAULT FALSE,
            classification_path TEXT,
            subject_manipulation BOOLEAN DEFAULT FALSE
        )
        """)

        new_columns = [
            ("needs_review",         "BOOLEAN DEFAULT FALSE"),
            ("model_used",           "TEXT"),
            ("processing_ms",        "INT"),
            ("retry_count",          "INT DEFAULT 0"),
            ("error_message",        "TEXT"),
            ("rule_hint",            "TEXT"),
            ("verified",             "BOOLEAN DEFAULT FALSE"),
            ("verifier_agreed",      "BOOLEAN"),
            ("tiebreaker_used",      "BOOLEAN DEFAULT FALSE"),
            ("classification_path",  "TEXT"),
            ("subject_manipulation", "BOOLEAN DEFAULT FALSE"),
        ]
        for col, col_type in new_columns:
            cursor.execute(f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'intent' AND column_name = '{col}'
                ) THEN
                    ALTER TABLE intent ADD COLUMN {col} {col_type};
                END IF;
            END $$;
            """)

        for idx, col in [
            ("idx_intent_complaint_type",      "complaint_type"),
            ("idx_intent_priority",            "priority"),
            ("idx_intent_needs_review",        "needs_review"),
            ("idx_intent_processed_at",        "processed_at"),
            ("idx_intent_verified",            "verified"),
            ("idx_intent_subject_manipulation","subject_manipulation"),
        ]:
            cursor.execute(f"CREATE INDEX IF NOT EXISTS {idx} ON intent({col});")

        conn.commit()
        cursor.close()
        log.info("✅ Intent table ready")
    except Exception as e:
        conn.rollback()
        log.error(f"❌ Failed to init intent table: {e}")
        raise
    finally:
        release_conn(conn)

# ── Fetch complaints ──────────────────────────────────────────────────────────
def _row_to_complaint(row) -> dict:
    text = (row[2] or "").strip()
    if len(text) > MAX_TEXT_LENGTH:
        text = text[:MAX_TEXT_LENGTH] + "... [truncated]"
    return {
        "complaint_id": row[0],
        "subject":      (row[1] or "").strip(),
        "text":         text,
        "timestamp":    str(row[3]),
        "repeat_count": row[4] or 0,
        "channel":      row[5] or "unknown",
        "attachment":   row[6],
    }

def fetch_unprocessed_complaints() -> list[dict]:
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT c.complaint_id, c.subject, c.text, c.date_received,
                   c.repeat_count, c.channel, c.file_name
            FROM complaints c
            LEFT JOIN intent i ON c.complaint_id = i.complaint_id
            WHERE i.complaint_id IS NULL
            ORDER BY c.date_received ASC
            LIMIT %s
        """, (BATCH_SIZE,))
        rows = cursor.fetchall()
        cursor.close()
        return [_row_to_complaint(row) for row in rows]
    except Exception as e:
        log.error(f"❌ Failed to fetch complaints: {e}")
        raise
    finally:
        release_conn(conn)

def fetch_complaint_by_id(complaint_id: str) -> Optional[dict]:
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT complaint_id, subject, text, date_received,
                   repeat_count, channel, file_name
            FROM complaints WHERE complaint_id = %s
        """, (complaint_id,))
        row = cursor.fetchone()
        cursor.close()
        return _row_to_complaint(row) if row else None
    except Exception as e:
        log.error(f"❌ Failed to fetch complaint {complaint_id}: {e}")
        raise
    finally:
        release_conn(conn)

# Add this to Intent.py

def fetch_unprocessed_reviews() -> list[dict]:
    """Fetch unprocessed Trustpilot reviews not yet in intent table."""
    conn = get_conn()
    try:
        cursor = conn.cursor()
        
        if TRUSTPILOT_SQL_SNIPPET:
            # The LLM may generate everything on one line with a '-- comment'.
            # We MUST selectively strip ONLY the comment phrase, not the rest of the string
            clean_snippet = re.sub(r'--\s*Trustpilot source:\s*\S+', '', TRUSTPILOT_SQL_SNIPPET, flags=re.IGNORECASE).strip()
            
            # The LLM may generate 'LIMIT 20' hardcoded
            if '%s' in clean_snippet:
                cursor.execute(clean_snippet, (BATCH_SIZE,))
            else:
                # If there's no placeholder, replace any hardcoded LIMIT with LIMIT %s safely
                cleaned_sql = re.sub(r'LIMIT\s+\d+', 'LIMIT %s', clean_snippet, flags=re.IGNORECASE)
                if '%s' in cleaned_sql:
                    cursor.execute(cleaned_sql, (BATCH_SIZE,))
                else:
                    # Fallback if no LIMIT clause existed
                    cursor.execute(clean_snippet + " LIMIT %s", (BATCH_SIZE,))
        else:
            cursor.execute("""
                SELECT
                    r.complaint_id,
                    r.subject,
                    r.review_text,
                    r.timestamp,
                    r.repeat_count,
                    r.channel,
                    NULL as file_name,
                    r.rating,
                    r.platform
                FROM trustpilot_reviews r
                LEFT JOIN intent i ON r.complaint_id = i.complaint_id
                WHERE i.complaint_id IS NULL
                ORDER BY r.timestamp ASC
                LIMIT %s
            """, (BATCH_SIZE,))
            
        rows = cursor.fetchall()
        cursor.close()

        complaints = []
        for row in rows:
            text = (row[2] or "").strip()
            if len(text) > MAX_TEXT_LENGTH:
                text = text[:MAX_TEXT_LENGTH] + "... [truncated]"
            complaints.append({
                "complaint_id": row[0],
                "subject":      (row[1] or "").strip(),
                "text":         text,
                "timestamp":    str(row[3]),
                "repeat_count": row[4] or 0,
                "channel":      row[5] or "WEB",
                "attachment":   None,
                "rating":       float(row[7]) if row[7] else None,
                "platform":     row[8] or "Trustpilot",
            })
        return complaints
    except Exception as e:
        log.error(f"❌ Failed to fetch trustpilot reviews: {e}")
        raise
    finally:
        release_conn(conn)

# ── Validate LLM output ───────────────────────────────────────────────────────
def validate_classification(data: dict) -> dict:
    complaint_type = str(data.get("complaint_type", "unknown")).lower().strip()
    if complaint_type not in VALID_COMPLAINT_TYPES:
        log.warning(f"⚠️  Invalid complaint_type '{complaint_type}' → 'unknown'")
        complaint_type = "unknown"

    priority = str(data.get("priority", "medium")).lower().strip()
    if priority not in VALID_PRIORITIES:
        priority = "medium"

    sentiment = str(data.get("sentiment", "neutral")).lower().strip()
    if sentiment not in VALID_SENTIMENTS:
        sentiment = "neutral"

    try:
        confidence = float(data.get("confidence", 0.0))
        confidence = max(0.0, min(1.0, confidence))
    except (TypeError, ValueError):
        confidence = 0.0

    return {
        "complaint_type": complaint_type,
        "confidence":     round(confidence, 4),
        "priority":       priority,
        "sentiment":      sentiment,
        "summary":        str(data.get("summary",   "")).strip()[:500],
        "reasoning":      str(data.get("reasoning", "")).strip()[:500],
        "needs_review":   confidence < CONFIDENCE_THRESHOLD or complaint_type == "unknown",
    }

# ── Subject manipulation detector ────────────────────────────────────────────
def detect_subject_manipulation(subject: str, text: str) -> bool:
    """Returns True if subject claims urgency but body is vague."""
    subject_lower    = subject.lower()
    body_word_count  = len(text.strip().split())
    urgency_in_subject = any(k in subject_lower for k in SUBJECT_URGENCY_WORDS)
    return urgency_in_subject and body_word_count < VAGUE_BODY_THRESHOLD

# ── Priority escalation ───────────────────────────────────────────────────────
def escalate_priority(
    priority: str,
    repeat_count: int,
    text: str,
    subject: str,
    subject_manipulation: bool
) -> str:
    body_lower      = text.lower()
    body_word_count = len(text.strip().split())

    # Never escalate if body is vague — regardless of subject
    if subject_manipulation:
        log.warning(
            f"   ⚠️  Subject manipulation detected ({body_word_count} words in body) "
            f"— skipping priority escalation"
        )
        return priority

    # Immediate critical for legal keywords in BODY only
    has_legal = any(k in body_lower for k in LEGAL_ESCALATION_KEYWORDS)
    if has_legal:
        log.warning("   🚨 Escalated to CRITICAL — legal escalation keywords found in body")
        return "critical"

    # High repeat count — only escalate if body has real content
    if repeat_count > 5 and body_word_count >= VAGUE_BODY_THRESHOLD:
        log.warning("   🚨 Escalated to CRITICAL — repeat_count > 5 with substantive body")
        return "critical"

    # Bump one level for repeat > 2
    if repeat_count > 2 and priority in PRIORITY_ORDER:
        idx          = PRIORITY_ORDER.index(priority)
        new_priority = PRIORITY_ORDER[min(idx + 1, len(PRIORITY_ORDER) - 1)]
        if new_priority != priority:
            log.info(f"   📈 Priority bumped {priority} → {new_priority} (repeat_count={repeat_count})")
        return new_priority

    return priority

# ── Core 3-stage classification ───────────────────────────────────────────────
@traceable(name="IntentClassification", run_type="chain")
def classify_complaint(complaint: dict) -> tuple[dict, str, str, bool]:
    """
    Routes to either:
     - RAG mode  (USE_RAG=True): retrieve similar historical examples → LLM classify
     - LLM mode  (USE_RAG=False): 3-stage rule → LLM classify → verify → tiebreaker

    Returns (classification, model_used, classification_path, subject_manipulation)
    """
    # ── RAG mode branch ───────────────────────────────────────────────────────
    if USE_RAG:
        from rag_intent import rag_classify_complaint
        return rag_classify_complaint(complaint)

    # ── Standard 3-stage LLM pipeline ────────────────────────────────────────
    subject              = complaint["subject"]
    text                 = complaint["text"]
    repeat_count         = complaint["repeat_count"]
    subject_manipulation = detect_subject_manipulation(subject, text)

    if subject_manipulation:
        log.warning(
            f"   🚩 Subject manipulation detected: subject='{subject}' "
            f"but body only has {len(text.strip().split())} words"
        )

    # ── Stage 1: Rule-based pre-classifier (body only) ────────────────────────
    rule_hint_type = rule_based_classify(text, subject)
    rule_hint_str  = (
        f"\n⚠️  RULE-BASED PRE-CLASSIFIER HINT: Body text was flagged as "
        f"'{rule_hint_type}' based on keyword matching. Consider this carefully.\n"
        if rule_hint_type else ""
    )

    # ── Stage 2: Primary LLM classification ──────────────────────────────────
    last_error     = None
    primary_result = None
    model_used     = MODEL_PRIMARY

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            raw = classification_chain.invoke({
                "complaint_id":   complaint["complaint_id"],
                "channel":        complaint["channel"],
                "subject":        subject,
                "text":           text,
                "repeat_count":   repeat_count,
                "has_attachment": "Yes" if complaint["attachment"] else "No",
                "timestamp":      complaint["timestamp"],
                "rule_hint":      rule_hint_str,
            })
            primary_result = validate_classification(raw)
            if attempt > 1:
                model_used = MODEL_FALLBACK
            break
        except Exception as e:
            last_error = e
            wait = RETRY_BACKOFF ** attempt
            log.warning(f"⚠️  Stage 2 attempt {attempt}/{MAX_RETRIES} failed: {e}. Retry in {wait}s...")
            time.sleep(wait)

    if primary_result is None:
        raise RuntimeError(f"Stage 2 failed after {MAX_RETRIES} attempts: {last_error}")

    log.info(f"   🔵 Stage 2 (LLM)   : {primary_result['complaint_type']} ({primary_result['confidence']})")

    # ── Fraud rule override ───────────────────────────────────────────────────
    if rule_hint_type == "fraud" and primary_result["complaint_type"] != "fraud":
        log.warning(
            f"   🚨 Fraud rule override: forcing fraud "
            f"(LLM said {primary_result['complaint_type']})"
        )
        primary_result["complaint_type"] = "fraud"
        primary_result["priority"]       = "critical"
        primary_result["needs_review"]   = True

    # ── Override priority if subject manipulation detected ────────────────────
    if subject_manipulation:
        body_word_count = len(text.strip().split())
        log.warning(
            f"   🚩 Overriding LLM priority '{primary_result['priority']}' → 'low' "
            f"(subject manipulation, body only {body_word_count} words)"
        )
        primary_result["priority"]       = "low"
        primary_result["complaint_type"] = "unknown"
        primary_result["confidence"]     = 0.1
        primary_result["needs_review"]   = True

    # ── Stage 3: Independent verification ────────────────────────────────────
    verifier_agreed     = None
    tiebreaker_used     = False
    final_result        = primary_result
    classification_path = "llm_only"

    try:
        raw_verify = verification_chain.invoke({
            "predicted_type": primary_result["complaint_type"],
            "subject":        subject,
            "text":           text,
            "repeat_count":   repeat_count,
        })

        verifier_data   = validate_classification(raw_verify)
        verifier_agreed = raw_verify.get("agree", True)
        verifier_type   = verifier_data["complaint_type"]

        log.info(f"   🟡 Stage 3 (verify): {verifier_type} | agree={verifier_agreed}")

        if verifier_agreed and verifier_type == primary_result["complaint_type"]:
            classification_path      = "llm_verified"
            final_result             = primary_result
            final_result["confidence"] = min(
                1.0,
                round((primary_result["confidence"] + verifier_data["confidence"]) / 2 + 0.05, 4)
            )
            # Only clear needs_review if not manipulation-flagged
            if not subject_manipulation:
                final_result["needs_review"] = False
            log.info(f"   ✅ Verifier AGREED → {final_result['complaint_type']}")

        else:
            log.warning(
                f"   ⚔️  Disagreement: LLM={primary_result['complaint_type']} "
                f"vs Verifier={verifier_type} — calling tiebreaker..."
            )
            try:
                raw_tie = tiebreaker_chain.invoke({
                    "type_1":  primary_result["complaint_type"],
                    "conf_1":  primary_result["confidence"],
                    "type_2":  verifier_type,
                    "conf_2":  verifier_data["confidence"],
                    "subject": subject,
                    "text":    text,
                })
                tiebreaker_result            = validate_classification(raw_tie)
                tiebreaker_used              = True
                classification_path          = "tiebreaker"
                final_result                 = tiebreaker_result
                final_result["needs_review"] = True
                log.info(f"   🔴 Tiebreaker decided: {final_result['complaint_type']}")
            except Exception as e:
                log.error(f"   ❌ Tiebreaker failed: {e} — using primary, flagging for review")
                final_result                 = primary_result
                final_result["needs_review"] = True
                classification_path          = "tiebreaker_failed"

    except Exception as e:
        log.warning(f"   ⚠️  Verification step failed: {e} — using primary result")
        classification_path          = "unverified"
        final_result["needs_review"] = True

    # ── Priority escalation (post-classification) ─────────────────────────────
    final_result["priority"] = escalate_priority(
        priority             = final_result["priority"],
        repeat_count         = repeat_count,
        text                 = text,
        subject              = subject,
        subject_manipulation = subject_manipulation,
    )

    # ── Rule hint mismatch check ──────────────────────────────────────────────
    if rule_hint_type and final_result["complaint_type"] != rule_hint_type:
        log.warning(
            f"   ⚠️  Final type '{final_result['complaint_type']}' differs from "
            f"rule hint '{rule_hint_type}' — flagging for review"
        )
        final_result["needs_review"] = True

    log.info(
        f"   🏁 Final: {final_result['complaint_type']} | "
        f"path={classification_path} | priority={final_result['priority']} | "
        f"manipulation={subject_manipulation}"
    )

    return final_result, model_used, classification_path, subject_manipulation

# ── Save to DB ────────────────────────────────────────────────────────────────
def save_intent_to_db(
    complaint: dict,
    classification: dict,
    processing_ms: int,
    model_used: str,
    retry_count: int,
    classification_path: str,
    rule_hint: str = None,
    verifier_agreed: bool = None,
    tiebreaker_used: bool = False,
    subject_manipulation: bool = False,
    error_message: str = None,
):
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO intent (
            complaint_id, subject, text, timestamp, repeat_count,
            channel, attachment, complaint_type, confidence,
            priority, sentiment, summary, reasoning,
            needs_review, model_used, processing_ms, retry_count,
            error_message, rule_hint, verified, verifier_agreed,
            tiebreaker_used, classification_path, subject_manipulation
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (complaint_id) DO UPDATE SET
            complaint_type       = EXCLUDED.complaint_type,
            confidence           = EXCLUDED.confidence,
            priority             = EXCLUDED.priority,
            sentiment            = EXCLUDED.sentiment,
            summary              = EXCLUDED.summary,
            reasoning            = EXCLUDED.reasoning,
            needs_review         = EXCLUDED.needs_review,
            model_used           = EXCLUDED.model_used,
            processing_ms        = EXCLUDED.processing_ms,
            retry_count          = EXCLUDED.retry_count,
            error_message        = EXCLUDED.error_message,
            rule_hint            = EXCLUDED.rule_hint,
            verified             = EXCLUDED.verified,
            verifier_agreed      = EXCLUDED.verifier_agreed,
            tiebreaker_used      = EXCLUDED.tiebreaker_used,
            classification_path  = EXCLUDED.classification_path,
            subject_manipulation = EXCLUDED.subject_manipulation,
            processed_at         = NOW()
        """, (
            complaint["complaint_id"], complaint["subject"],
            complaint["text"],         complaint["timestamp"],
            complaint["repeat_count"], complaint["channel"],
            complaint["attachment"],
            classification.get("complaint_type"),
            classification.get("confidence"),
            classification.get("priority"),
            classification.get("sentiment"),
            classification.get("summary"),
            classification.get("reasoning"),
            classification.get("needs_review", False),
            model_used, processing_ms, retry_count, error_message,
            rule_hint,
            classification_path in ("llm_verified", "llm_only"),
            verifier_agreed, tiebreaker_used,
            classification_path, subject_manipulation,
        ))
        conn.commit()
        cursor.close()
    except Exception as e:
        conn.rollback()
        log.error(f"❌ Failed to save intent for {complaint['complaint_id']}: {e}")
        raise
    finally:
        release_conn(conn)

def save_failed_intent(complaint: dict, error_message: str, processing_ms: int):
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO intent (
            complaint_id, subject, text, timestamp, repeat_count,
            channel, attachment, complaint_type, confidence, priority,
            needs_review, model_used, processing_ms, retry_count,
            error_message, classification_path
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (complaint_id) DO NOTHING
        """, (
            complaint["complaint_id"], complaint["subject"],
            complaint["text"],         complaint["timestamp"],
            complaint["repeat_count"], complaint["channel"],
            complaint["attachment"],   "unknown", 0.0, "medium",
            True, "failed", processing_ms,
            MAX_RETRIES, error_message[:500], "failed",
        ))
        conn.commit()
        cursor.close()
        log.info(f"💾 Saved failed intent record for {complaint['complaint_id']}")
    except Exception as e:
        conn.rollback()
        log.error(f"❌ Could not save failed intent: {e}")
    finally:
        release_conn(conn)

# ── Main runner ───────────────────────────────────────────────────────────────
@traceable(name="IntentAgentRun", run_type="chain")
def run_intent_agent(complaint_id: str = None):
    start_time = time.time()
    log.info("🤖 Intent Detection Agent Starting...")

    if complaint_id:
        complaint = fetch_complaint_by_id(complaint_id)
        if not complaint:
            log.error(f"❌ Complaint {complaint_id} not found")
            return []
        complaints = [complaint]
    else:
        # Fetch from BOTH tables and merge
        email_complaints = fetch_unprocessed_complaints()
        tp_reviews       = fetch_unprocessed_reviews()
        complaints       = email_complaints + tp_reviews

        if email_complaints:
            log.info(f"📧 Email complaints  : {len(email_complaints)}")
        if tp_reviews:
            log.info(f"🌐 Trustpilot reviews: {len(tp_reviews)}")

    if not complaints:
        log.info("✅ No unprocessed complaints — all caught up!")
        return []

    log.info(f"📋 Total to process: {len(complaints)} (batch: {BATCH_SIZE})")
    log.info("─" * 60)

    results      = []
    failed       = []
    needs_review = []

    for complaint in complaints:
        source = "🌐 TP" if complaint["complaint_id"].startswith("TP-") else "📧 EM"
        log.info(f"{source} Processing : {complaint['complaint_id']}")
        log.info(f"   Subject    : {complaint['subject']}")
        log.info(f"   Channel    : {complaint['channel']}")
        log.info(f"   Repeat     : {complaint['repeat_count']}")
        log.info(f"   Attachment : {complaint.get('attachment') or 'None'}")
        if complaint.get("rating"):
            log.info(f"   Rating     : {complaint['rating']}★")

        t0             = time.time()
        rule_hint_type = rule_based_classify(complaint["text"], complaint["subject"])

        try:
            classification, model_used, classification_path, subject_manipulation = \
                classify_complaint(complaint)
            processing_ms = int((time.time() - t0) * 1000)

            save_intent_to_db(
                complaint            = complaint,
                classification       = classification,
                processing_ms        = processing_ms,
                model_used           = model_used,
                retry_count          = 0,
                classification_path  = classification_path,
                rule_hint            = rule_hint_type,
                tiebreaker_used      = classification_path == "tiebreaker",
                subject_manipulation = subject_manipulation,
            )

            results.append({**complaint, "intent": classification})

            if classification["needs_review"]:
                needs_review.append(complaint["complaint_id"])
                log.warning(f"   ⚠️  Flagged for human review")

            log.info(f"   ✅ Type         : {classification['complaint_type']}")
            log.info(f"   ✅ Priority     : {classification['priority']}")
            log.info(f"   ✅ Sentiment    : {classification['sentiment']}")
            log.info(f"   ✅ Confidence   : {classification['confidence']}")
            log.info(f"   ✅ Path         : {classification_path}")
            log.info(f"   ✅ Model        : {model_used}")
            log.info(f"   ✅ Manipulation : {subject_manipulation}")
            log.info(f"   ⏱️  Time         : {processing_ms}ms")

        except Exception as e:
            processing_ms = int((time.time() - t0) * 1000)
            failed.append(complaint["complaint_id"])
            log.error(f"   ❌ Failed: {e}")
            save_failed_intent(complaint, str(e), processing_ms)

        log.info("─" * 60)

    total_ms = int((time.time() - start_time) * 1000)
    log.info(f"\n📊 Intent Detection Summary")
    log.info(f"   Total          : {len(complaints)}")
    log.info(f"   Processed      : {len(results)}")
    log.info(f"   Failed         : {len(failed)}")
    log.info(f"   Need Review    : {len(needs_review)}")
    log.info(f"   Total Time     : {total_ms}ms")

    if failed:
        log.error(f"   ❌ Failed IDs  : {', '.join(failed)}")
    if needs_review:
        log.warning(f"   ⚠️  Review IDs : {', '.join(needs_review)}")

    return results
    
if __name__ == "__main__":
    init_intent_table()
    run_intent_agent()