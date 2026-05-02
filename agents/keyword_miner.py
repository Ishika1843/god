# import sys
# import os
# import json
# import logging
# import psycopg2
# import psycopg2.pool
# from collections import Counter
# from typing import Optional

# # ── Path setup ────────────────────────────────────────────────────────────────
# _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# sys.path.insert(0, _root)
# sys.path.insert(0, os.path.join(_root, "agents"))
# from config import (
#     POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER,
#     POSTGRES_PASSWORD, POSTGRES_PORT
# )

# # ── Logging ───────────────────────────────────────────────────────────────────
# logging.basicConfig(
#     level=logging.INFO,
#     format="%(asctime)s [%(levelname)s] %(message)s",
#     handlers=[
#         logging.StreamHandler(),
#         logging.FileHandler("keyword_miner.log", encoding="utf-8")
#     ]
# )
# log = logging.getLogger(__name__)

# # ── Constants ─────────────────────────────────────────────────────────────────
# N_CLUSTERS      = 6     # number of clusters to discover
# TOP_N_KEYWORDS  = 20    # top keywords per cluster
# MIN_WORD_LENGTH = 4
# OUTPUT_FILE     = "mined_keywords.json"

# # ── Stop words ────────────────────────────────────────────────────────────────
# STOP_WORDS = {
#     "the", "and", "for", "that", "this", "with", "have", "from",
#     "they", "been", "their", "said", "each", "which", "them",
#     "will", "would", "could", "should", "your", "very", "just",
#     "also", "more", "when", "what", "were", "there", "about",
#     "into", "than", "then", "some", "only", "over", "after",
#     "back", "other", "many", "time", "year", "good", "days",
#     "like", "well", "even", "know", "such", "most", "made",
#     "bank", "hsbc", "barclays", "lloyds", "natwest", "santander",
#     "customer", "service", "complaint", "review", "experience",
#     "still", "always", "never", "every", "again", "since",
#     "went", "call", "told", "says", "saying", "called", "make",
#     "going", "tried", "trying", "want", "wanted", "need", "needed",
#     "much", "long", "week", "month", "year", "really", "quite",
#     "email", "phone", "online", "staff", "team", "manager",
#     "help", "issue", "problem", "matter", "case", "situation",
#     "asked", "asking", "reply", "response", "contact", "spoke",
#     "wait", "waiting", "hour", "minute", "hold", "transfer",
#     "please", "thank", "sorry", "awful", "terrible", "awful",
#     "great", "best", "worst", "poor", "good", "fine", "okay",
#     "dear", "sincerely", "regards", "hello", "hope", "doing",
#     "writing", "would", "like", "kindly", "request", "please",
# }

# # ── DB ────────────────────────────────────────────────────────────────────────
# _pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None

# def get_pool():
#     global _pool
#     if _pool is None:
#         _pool = psycopg2.pool.ThreadedConnectionPool(
#             minconn=1, maxconn=3,
#             host=POSTGRES_HOST, database=POSTGRES_DB,
#             user=POSTGRES_USER, password=POSTGRES_PASSWORD,
#             port=POSTGRES_PORT, connect_timeout=10,
#         )
#     return _pool

# def get_conn():
#     return get_pool().getconn()

# def release_conn(conn):
#     try:
#         get_pool().putconn(conn)
#     except Exception:
#         pass

# # ── Fetch ALL complaints text — no predefined labels ─────────────────────────
# def fetch_all_texts() -> list[dict]:
#     conn = get_conn()
#     try:
#         cursor = conn.cursor()

#         # Pull from both complaints and trustpilot_reviews
#         cursor.execute("""
#             SELECT complaint_id, subject, text
#             FROM complaints
#             WHERE text IS NOT NULL AND LENGTH(text) > 30

#             UNION ALL

#             SELECT complaint_id, subject, review_text as text
#             FROM trustpilot_reviews
#             WHERE review_text IS NOT NULL AND LENGTH(review_text) > 30
#         """)

#         rows = cursor.fetchall()
#         cursor.close()

#         data = [
#             {
#                 "complaint_id": row[0],
#                 "subject":      row[1] or "",
#                 "text":         row[2] or "",
#             }
#             for row in rows
#         ]

#         log.info(f"✅ Fetched {len(data)} total complaints/reviews")
#         return data

#     except Exception as e:
#         log.error(f"❌ Failed to fetch data: {e}")
#         raise
#     finally:
#         release_conn(conn)

# # ── Tokenize ──────────────────────────────────────────────────────────────────
# def tokenize(text: str) -> list[str]:
#     import re
#     text = text.lower()
#     text = re.sub(r'http\S+|www\S+', '', text)
#     text = re.sub(r'\S+@\S+',        '', text)
#     text = re.sub(r'[^a-z\s]',       ' ', text)
#     text = re.sub(r'\s+',            ' ', text)
#     return [
#         t for t in text.strip().split()
#         if len(t) >= MIN_WORD_LENGTH
#         and t not in STOP_WORDS
#         and not t.isdigit()
#     ]

# def extract_bigrams(tokens: list[str]) -> list[str]:
#     return [
#         f"{tokens[i]} {tokens[i+1]}"
#         for i in range(len(tokens) - 1)
#         if tokens[i] not in STOP_WORDS and tokens[i+1] not in STOP_WORDS
#     ]

# # ── Vectorize using TF-IDF ────────────────────────────────────────────────────
# def vectorize(data: list[dict]):
#     try:
#         from sklearn.feature_extraction.text import TfidfVectorizer
#     except ImportError:
#         raise ImportError("pip install scikit-learn")

#     # Combine subject + text for richer signal
#     corpus = [
#         (item["subject"] + " " + item["text"])
#         for item in data
#     ]

#     vectorizer = TfidfVectorizer(
#         tokenizer=tokenize,
#         token_pattern=None,
#         ngram_range=(1, 2),     # unigrams + bigrams
#         max_features=5000,
#         min_df=2,               # must appear in at least 2 documents
#         sublinear_tf=True,      # log normalization
#     )

#     matrix = vectorizer.fit_transform(corpus)
#     log.info(f"✅ Vectorized {matrix.shape[0]} documents × {matrix.shape[1]} features")
#     return matrix, vectorizer

# # ── Cluster ───────────────────────────────────────────────────────────────────
# def cluster(matrix, n_clusters: int):
#     try:
#         from sklearn.cluster import KMeans
#         from sklearn.decomposition import TruncatedSVD
#         from sklearn.preprocessing import Normalizer
#         from sklearn.pipeline import make_pipeline
#     except ImportError:
#         raise ImportError("pip install scikit-learn")

#     # Dimensionality reduction before clustering for better results
#     log.info(f"🔄 Reducing dimensions...")
#     svd        = TruncatedSVD(n_components=100, random_state=42)
#     normalizer = Normalizer(copy=False)
#     lsa        = make_pipeline(svd, normalizer)
#     matrix_lsa = lsa.fit_transform(matrix)

#     log.info(f"🔄 Clustering into {n_clusters} groups...")
#     km = KMeans(
#         n_clusters=n_clusters,
#         init="k-means++",
#         max_iter=300,
#         n_init=20,
#         random_state=42,
#     )
#     km.fit(matrix_lsa)

#     log.info(f"✅ Clustering complete — inertia: {km.inertia_:.2f}")
#     return km.labels_, km, svd, matrix_lsa

# # ── Extract top keywords per cluster ─────────────────────────────────────────
# def extract_cluster_keywords(
#     data: list[dict],
#     labels,
#     vectorizer,
#     n_clusters: int
# ) -> dict:
#     from sklearn.feature_extraction.text import TfidfVectorizer

#     feature_names = vectorizer.get_feature_names_out()
#     results       = {}

#     for cluster_id in range(n_clusters):
#         # Get indices of docs in this cluster
#         indices = [i for i, l in enumerate(labels) if l == cluster_id]

#         if not indices:
#             continue

#         cluster_docs = [
#             data[i]["subject"] + " " + data[i]["text"]
#             for i in indices
#         ]

#         # Re-vectorize just this cluster to get term importance within it
#         cluster_vectorizer = TfidfVectorizer(
#             tokenizer=tokenize,
#             token_pattern=None,
#             ngram_range=(1, 2),
#             max_features=2000,
#             min_df=1,
#             sublinear_tf=True,
#         )

#         try:
#             cluster_matrix = cluster_vectorizer.fit_transform(cluster_docs)
#         except Exception:
#             continue

#         # Mean TF-IDF score per term
#         mean_scores   = cluster_matrix.mean(axis=0).A1
#         cluster_terms = cluster_vectorizer.get_feature_names_out()
#         term_scores   = list(zip(cluster_terms, mean_scores))
#         term_scores.sort(key=lambda x: x[1], reverse=True)

#         # Separate unigrams and bigrams
#         top_unigrams = [(t, s) for t, s in term_scores if " " not in t][:TOP_N_KEYWORDS]
#         top_bigrams  = [(t, s) for t, s in term_scores if " " in t][:TOP_N_KEYWORDS // 2]

#         # Raw word frequencies for transparency
#         word_freq = Counter()
#         for doc in cluster_docs:
#             word_freq.update(tokenize(doc))

#         # Auto-generate a cluster label from top 3 keywords
#         top3        = [t for t, _ in top_unigrams[:3]]
#         auto_label  = "_".join(top3) if top3 else f"cluster_{cluster_id}"

#         results[cluster_id] = {
#             "auto_label":     auto_label,
#             "doc_count":      len(indices),
#             "top_keywords":   [t for t, _ in top_unigrams],
#             "top_bigrams":    [t for t, _ in top_bigrams],
#             "keyword_scores": {t: round(float(s), 4) for t, s in top_unigrams},
#             "bigram_scores":  {t: round(float(s), 4) for t, s in top_bigrams},
#             "top_raw_freq":   dict(word_freq.most_common(20)),
#             "sample_subjects": [
#                 data[i]["subject"] for i in indices[:5]
#                 if data[i]["subject"]
#             ],
#         }

#         log.info(f"\n{'─'*60}")
#         log.info(f"  📂 CLUSTER {cluster_id} — '{auto_label}' ({len(indices)} docs)")
#         log.info(f"  🔑 Keywords : {', '.join([t for t, _ in top_unigrams[:12]])}")
#         log.info(f"  🔗 Bigrams  : {', '.join([t for t, _ in top_bigrams[:6]])}")
#         log.info(f"  📧 Samples  : {results[cluster_id]['sample_subjects'][:3]}")

#     return results

# # ── Find optimal cluster count using elbow method ────────────────────────────
# def find_optimal_clusters(matrix_lsa, max_k: int = 10) -> None:
#     try:
#         from sklearn.cluster import KMeans
#         import numpy as np
#     except ImportError:
#         return

#     log.info("📈 Running elbow method to find optimal cluster count...")
#     inertias = []
#     k_range  = range(2, max_k + 1)

#     for k in k_range:
#         km = KMeans(n_clusters=k, init="k-means++", n_init=10, random_state=42, max_iter=100)
#         km.fit(matrix_lsa)
#         inertias.append(km.inertia_)
#         log.info(f"   k={k}: inertia={km.inertia_:.2f}")

#     log.info(f"\n  Suggestion: look for the 'elbow' in the above inertia values")
#     log.info(f"  Then rerun with N_CLUSTERS = <your chosen k>")

# # ── Save results ──────────────────────────────────────────────────────────────
# def save_results(results: dict):
#     # Full JSON output
#     with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
#         json.dump(results, f, indent=2, ensure_ascii=False)
#     log.info(f"\n✅ Full results → {OUTPUT_FILE}")

#     # Auto-generated KEYWORD_RULES for Intent.py
#     rules_file = "mined_keyword_rules.py"
#     lines      = [
#         "# Auto-generated by keyword_miner.py",
#         "# Each cluster was discovered from your actual complaint data",
#         "# Review the auto_label and rename if needed before pasting into Intent.py",
#         "",
#         "KEYWORD_RULES = [",
#     ]
#     for cluster_id, info in sorted(results.items()):
#         label    = info["auto_label"]
#         keywords = info["top_bigrams"][:5] + info["top_keywords"][:15]
#         kw_str   = ",\n        ".join([f'"{k}"' for k in keywords])
#         lines.append(f'    # Cluster {cluster_id} — {info["doc_count"]} docs')
#         lines.append(f'    ("{label}", [')
#         lines.append(f'        {kw_str}')
#         lines.append(f'    ]),')

#     lines.append("]")

#     with open(rules_file, "w", encoding="utf-8") as f:
#         f.write("\n".join(lines) + "\n")

#     log.info(f"✅ Keyword rules → {rules_file}")
#     log.info(f"\n  Review {rules_file}, rename auto_labels if needed,")
#     log.info(f"  then paste KEYWORD_RULES into agents/Intent.py\n")

# # ── Main ──────────────────────────────────────────────────────────────────────
# def run():
#     log.info("🔍 Keyword Miner Starting (unsupervised mode)...")
#     log.info(f"   Clusters       : {N_CLUSTERS}")
#     log.info(f"   Min word length: {MIN_WORD_LENGTH}")
#     log.info(f"   Top N keywords : {TOP_N_KEYWORDS}")
#     log.info("─" * 60)

#     # Fetch all text — no labels needed
#     data = fetch_all_texts()
#     if len(data) < N_CLUSTERS:
#         log.error(f"❌ Not enough data ({len(data)} docs) for {N_CLUSTERS} clusters")
#         return

#     # Vectorize
#     matrix, vectorizer = vectorize(data)

#     # Optional: find optimal k (comment out after first run)
#     from sklearn.decomposition import TruncatedSVD
#     from sklearn.preprocessing import Normalizer
#     from sklearn.pipeline import make_pipeline
#     svd        = TruncatedSVD(n_components=100, random_state=42)
#     normalizer = Normalizer(copy=False)
#     lsa        = make_pipeline(svd, normalizer)
#     matrix_lsa = lsa.fit_transform(matrix)
#     find_optimal_clusters(matrix_lsa, max_k=10)

#     # Cluster
#     labels, km, svd, matrix_lsa = cluster(matrix, N_CLUSTERS)

#     # Extract keywords per cluster
#     results = extract_cluster_keywords(data, labels, vectorizer, N_CLUSTERS)

#     # Summary
#     log.info(f"\n{'='*60}")
#     log.info(f"  MINING COMPLETE")
#     log.info(f"{'='*60}")
#     log.info(f"  Total documents : {len(data)}")
#     log.info(f"  Clusters found  : {len(results)}")
#     log.info(f"\n  CLUSTER SUMMARY:")
#     for cid, info in sorted(results.items()):
#         bar = "█" * min(info["doc_count"], 40)
#         log.info(f"    [{cid}] {info['auto_label']:<35} {bar} ({info['doc_count']})")
#     log.info(f"{'='*60}\n")

#     # Save
#     save_results(results)


# if __name__ == "__main__":
#     run()







import os
import json
import re
import requests
from tqdm import tqdm
from collections import Counter
from typing import Optional
import sys
import os
import json
import logging
import psycopg2
import psycopg2.pool
from collections import Counter

# ── CONFIG ─────────────────────────────────────────────
REKA_API_KEY = os.getenv("REKA_API_KEY")  # make sure this is set
REKA_URL = "https://api.reka.ai/v1/chat/completions"

OUTPUT_FILE = "reka_keywords.json"
TOP_K = 15
MAX_TEXT_LENGTH = 2000  # prevent token overflow

# ── PROMPT ─────────────────────────────────────────────
def build_prompt(text: str) -> str:
    return f"""
Extract the most important keywords and phrases from this banking complaint.

STRICT RULES:
- Return ONLY a valid JSON array
- No explanation
- No text before or after
- Max 15 items
- Focus on problems/issues (not generic words like good, helpful, service)

Example:
["login failure", "unauthorized transaction", "account locked"]

Text:
{text}
"""

from config import (
    POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER,
    POSTGRES_PASSWORD, POSTGRES_PORT
)


_pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None

def get_pool():
    global _pool
    if _pool is None:
        _pool = psycopg2.pool.ThreadedConnectionPool(
            minconn=1, maxconn=3,
            host=POSTGRES_HOST, database=POSTGRES_DB,
            user=POSTGRES_USER, password=POSTGRES_PASSWORD,
            port=POSTGRES_PORT, connect_timeout=10,
        )
    return _pool

# ── SAFE JSON PARSER ───────────────────────────────────
def extract_json_array(text: str):
    try:
        # Try direct parse first
        return json.loads(text)
    except:
        pass

    # Extract JSON array using regex
    match = re.search(r"\[.*?\]", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except:
            return []

    return []

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("keyword_miner.log", encoding="utf-8")
    ]
)
log = logging.getLogger(__name__)

# ── API CALL ───────────────────────────────────────────
def extract_keywords_llm(text: str):
    if not REKA_API_KEY:
        raise ValueError("❌ REKA_API_KEY is not set")

    try:
        response = requests.post(
            REKA_URL,
            headers={
                "Authorization": f"Bearer {REKA_API_KEY}",
                "Content-Type": "application/json"
            },
            json={
                "model": "reka-core",  # or "reka-flash"
                "messages": [
                    {"role": "user", "content": build_prompt(text)}
                ],
                "temperature": 0.2
            },
            timeout=30
        )

        # 🔍 DEBUG: print raw response if needed
        # print("RAW:", response.text)

        if response.status_code != 200:
            print(f"❌ API Error {response.status_code}: {response.text}")
            return []

        result = response.json()

        content = result.get("choices", [{}])[0].get("message", {}).get("content", "")

        keywords = extract_json_array(content)

        # Ensure clean output
        if isinstance(keywords, list):
            return [str(k).lower().strip() for k in keywords if isinstance(k, str)]

        return []

    except Exception as e:
        print(f"❌ Error extracting keywords: {e}")
        return []

# ── PROCESS DOCUMENTS ──────────────────────────────────
def process_documents(data):
    results = []

    for item in tqdm(data, desc="Processing documents"):
        text = (item.get("subject", "") + " " + item.get("text", ""))[:MAX_TEXT_LENGTH]

        keywords = extract_keywords_llm(text)

        results.append({
            "complaint_id": item.get("complaint_id"),
            "keywords": keywords[:TOP_K]
        })

    return results


def get_conn():
    return get_pool().getconn()

def release_conn(conn):
    try:
        get_pool().putconn(conn)
    except Exception:
        pass

# ── AGGREGATION ────────────────────────────────────────
def aggregate_keywords(results):
    counter = Counter()

    for r in results:
        counter.update(r["keywords"])

    return {
        "top_keywords": [k for k, _ in counter.most_common(30)],
        "frequency": dict(counter.most_common(50))
    }

# ── SAVE ───────────────────────────────────────────────
def save(results, summary):
    output = {
        "documents": results,
        "summary": summary
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"✅ Saved results → {OUTPUT_FILE}")

# ── MAIN RUN ───────────────────────────────────────────
def run(data):
    print("🚀 Running Reka Keyword Extraction...")

    results = process_documents(data)
    summary = aggregate_keywords(results)

    print("\n📊 TOP KEYWORDS:")
    for k in summary["top_keywords"][:10]:
        print(f"  - {k}")

    save(results, summary)


def fetch_all_texts() -> list[dict]:
    conn = get_conn()
    try:
        cursor = conn.cursor()

        # Pull from both complaints and trustpilot_reviews
        cursor.execute("""
            SELECT complaint_id, subject, text
            FROM complaints
            WHERE text IS NOT NULL AND LENGTH(text) > 30

            UNION ALL

            SELECT complaint_id, subject, review_text as text
            FROM trustpilot_reviews
            WHERE review_text IS NOT NULL AND LENGTH(review_text) > 30
        """)

        rows = cursor.fetchall()
        cursor.close()

        data = [
            {
                "complaint_id": row[0],
                "subject":      row[1] or "",
                "text":         row[2] or "",
            }
            for row in rows
        ]

        log.info(f"✅ Fetched {len(data)} total complaints/reviews")
        return data

    except Exception as e:
        log.error(f"❌ Failed to fetch data: {e}")
        raise
    finally:
        release_conn(conn)



# ── TEST / EXAMPLE ─────────────────────────────────────
if __name__ == "__main__":
    print("📥 Fetching real data from database...")

    data = fetch_all_texts()

    print(f"✅ Total records fetched: {len(data)}")

    # ⚠️ IMPORTANT: start small (to avoid API overload)
    data = data[:20]

    print(f"⚙️ Processing first {len(data)} records...")

    run(data)