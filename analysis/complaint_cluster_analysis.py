"""
complaint_discovery_pipeline_v3.py
──────────────────────────────────
Clean + Stable Complaint Discovery System
"""

import os
import json
import logging
import re
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

# ── Logging ─────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

# ── ENV ─────────────────────────────────────────────────
_root = Path(__file__).resolve().parent.parent
for env_path in [_root / "agents" / ".env", Path(".env")]:
    if env_path.exists():
        load_dotenv(env_path)
        break

POSTGRES_HOST     = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_DB       = os.getenv("POSTGRES_DB", "ccms")
POSTGRES_USER     = os.getenv("POSTGRES_USER", "postgres")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "")
POSTGRES_PORT     = int(os.getenv("POSTGRES_PORT", "5432"))
GROQ_API_KEY      = os.getenv("GROQ_API_KEY", "")

# ════════════════════════════════════════════════════════
# 1. FETCH REVIEWS
# ════════════════════════════════════════════════════════

def fetch_reviews(min_chars=30):
    conn = psycopg2.connect(
        host=POSTGRES_HOST,
        database=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
        port=POSTGRES_PORT
    )
    cur = conn.cursor()

    cur.execute("""
        SELECT complaint_id, review_text, rating
        FROM trustpilot_reviews
        WHERE review_text IS NOT NULL
          AND LENGTH(TRIM(review_text)) >= %s
    """, (min_chars,))

    rows = cur.fetchall()
    cur.close()
    conn.close()

    return [{"id": r[0], "text": r[1].strip(), "rating": r[2]} for r in rows]

# ════════════════════════════════════════════════════════
# 2. FILTER COMPLAINTS (STRONG)
# ════════════════════════════════════════════════════════

NEGATIVE_WORDS = [
    "not", "never", "issue", "problem", "failed",
    "locked", "delay", "complaint", "error", "fraud"
]

POSITIVE_WORDS = [
    "thank", "great", "excellent", "helpful", "amazing", "good"
]

def is_complaint(review):
    text = review["text"].lower()

    # Remove strong positive reviews
    if review["rating"] and review["rating"] >= 4:
        if any(p in text for p in POSITIVE_WORDS):
            return False

    # Keep strong complaints
    if review["rating"] and review["rating"] <= 3:
        return True

    return any(word in text for word in NEGATIVE_WORDS)

# ════════════════════════════════════════════════════════
# 3. CLEAN TEXT
# ════════════════════════════════════════════════════════

def clean_text(text):
    text = text.lower()
    text = re.sub(r'\s+', ' ', text)
    return text.strip()

# ════════════════════════════════════════════════════════
# 4. EMBEDDINGS
# ════════════════════════════════════════════════════════

def embed_texts(texts):
    from sentence_transformers import SentenceTransformer

    log.info("🧠 Loading embedding model...")
    model = SentenceTransformer("sentence-transformers/all-mpnet-base-v2")

    log.info("⚡ Encoding texts...")
    embeddings = model.encode(
        texts,
        batch_size=64,
        show_progress_bar=True,
        normalize_embeddings=True
    )

    return embeddings

# ════════════════════════════════════════════════════════
# 5. CLUSTERING (HDBSCAN)
# ════════════════════════════════════════════════════════

def cluster_embeddings(embeddings):
    import hdbscan
    from sklearn.cluster import KMeans

    log.info("🔩 Running HDBSCAN clustering...")

    clusterer = hdbscan.HDBSCAN(
        min_cluster_size=5,
        min_samples=2,
        metric='euclidean'
    )

    labels = clusterer.fit_predict(embeddings)

    n_clusters = len(set(labels)) - (1 if -1 in labels else 0)

    if n_clusters == 0:
        log.warning("⚠️ No clusters found, fallback to KMeans")
        labels = KMeans(n_clusters=4, random_state=42).fit_predict(embeddings)
    else:
        log.info(f"✅ Found {n_clusters} clusters")

    return labels

# ════════════════════════════════════════════════════════
# 6. LLM LABELING (STRICT)
# ════════════════════════════════════════════════════════

def llm_label(texts):
    if not GROQ_API_KEY:
        return "unknown_issue"

    from groq import Groq
    client = Groq(api_key=GROQ_API_KEY)

    sample_block = "\n".join(f"- {t[:200]}" for t in texts[:8])

    prompt = f"""
You are a complaint classification system.

Return ONLY one category name.

STRICT RULES:
- snake_case
- 2 to 4 words
- NO explanation
- NO bullet points
- NO extra text

Examples:
account_access_issue
login_failure
fraud_issue
slow_customer_support

Reviews:
{sample_block}
"""

    response = client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
        max_tokens=10
    )

    return response.choices[0].message.content.strip()

# ════════════════════════════════════════════════════════
# 7. CLEAN LABEL
# ════════════════════════════════════════════════════════

def clean_label(label):
    label = label.lower().strip()
    label = label.split("\n")[0]
    label = re.sub(r'[^a-z_]', '', label)
    return label if label else "unknown_issue"

# ════════════════════════════════════════════════════════
# 8. BUILD REPORT
# ════════════════════════════════════════════════════════

def build_report(reviews, labels):
    clusters = {}

    for i, label in enumerate(labels):
        if label == -1:
            continue
        clusters.setdefault(label, []).append(reviews[i])

    report = []

    for cid, items in clusters.items():
        if len(items) < 5:  # 🔥 remove noise clusters
            continue

        texts = [i["text"] for i in items]

        log.info(f"🏷️ Labeling cluster {cid}...")
        raw_label = llm_label(texts)
        label = clean_label(raw_label)

        report.append({
            "cluster_id": int(cid),
            "label": label,
            "count": len(items),
            "samples": texts[:2]
        })

    report.sort(key=lambda x: x["count"], reverse=True)
    return report

# ════════════════════════════════════════════════════════
# 9. MAIN
# ════════════════════════════════════════════════════════

def main():
    reviews = fetch_reviews()
    log.info(f"📥 Total reviews: {len(reviews)}")

    # ✅ FILTER FIRST
    reviews = [r for r in reviews if is_complaint(r)]
    log.info(f"🚨 Complaint reviews: {len(reviews)}")

    if len(reviews) < 5:
        log.warning("⚠️ Not enough complaint data")
        return

    texts = [clean_text(r["text"]) for r in reviews]

    embeddings = embed_texts(texts)

    labels = cluster_embeddings(embeddings)

    report = build_report(reviews, labels)

    total = sum(c["count"] for c in report)

    print("\n🚨 TOP COMPLAINT TYPES:\n")

    for i, c in enumerate(report, 1):
        pct = round(c["count"] / total * 100, 1)
        print(f"{i}. {c['label']} ({pct}%)")
        print(f"   Count: {c['count']}")
        print(f"   Sample: {c['samples'][0][:150]}")
        print()

    Path("complaint_report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()