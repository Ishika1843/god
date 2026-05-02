"""
rag_intent.py — RAG-based complaint classifier (standalone, decoupled from Intent.py)
=======================================================================================
Ingests a CSV, Excel, or PDF document of labelled complaints into a local ChromaDB
vector store. At classification time, retrieves the top-K most similar historical
examples and uses them as few-shot context for the LLM.

Key difference from the standard intent pipeline
-------------------------------------------------
The output `category` is the **raw category from your document**,
not forced into the standard intent taxonomy (fraud, billing_error, etc.).
The LLM chooses from the categories that exist in your uploaded data.

Document column contract
------------------------
  description    → complaint text (embedded + retrieved)
  category       → label returned in output
  sub_category   → extra context injected into LLM prompt
  severity_scores→ mapped to low / medium / high / critical priority

Where to place your file
------------------------
  Put it anywhere on disk, e.g.:
    agents/complaints_reference.pdf
    agents/complaints_reference.csv
    agents/complaints_reference.xlsx

  Then update RAG_DOCUMENT_PATH in pipeline.py to point to it.

Usage (standalone ingestion / testing)
---------------------------------------
  python rag_intent.py --ingest path/to/complaints.pdf
  python rag_intent.py --ingest path/to/complaints.csv
  python rag_intent.py --ingest path/to/complaints.xlsx --reset
  python rag_intent.py --stats
  python rag_intent.py --test "I was charged twice for the same transaction"
"""

import os
import sys
import logging
import argparse
import time
from pathlib import Path
from typing import Optional

import pandas as pd
import chromadb
from chromadb.config import Settings
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser

# ── Logging ───────────────────────────────────────────────────────────────────
log = logging.getLogger(__name__)

# ── Paths ─────────────────────────────────────────────────────────────────────
_AGENTS_DIR = Path(__file__).parent
_CHROMA_DIR = _AGENTS_DIR / "chroma_db"
_COLLECTION = "complaint_examples"

# ── Column aliases — what might appear in the uploaded CSV/Excel ──────────────
_TEXT_ALIASES     = {"description", "complaint_text", "text", "body", "review_text", "message", "content"}
_CATEGORY_ALIASES = {"category", "complaint_type", "type", "label", "intent", "class"}
_SUB_CAT_ALIASES  = {"sub_category", "subcategory", "sub category", "sub_type", "subtype"}
_SEVERITY_ALIASES = {"severity_scores", "severity", "severity_score", "priority", "score"}

# ── ChromaDB (lazy init) ──────────────────────────────────────────────────────
_chroma_client: Optional[chromadb.PersistentClient] = None
_collection    = None


def _get_collection():
    """Return (and lazily create) the persistent ChromaDB collection."""
    global _chroma_client, _collection
    if _collection is None:
        _CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        _chroma_client = chromadb.PersistentClient(
            path=str(_CHROMA_DIR),
            settings=Settings(anonymized_telemetry=False),
        )
        _collection = _chroma_client.get_or_create_collection(
            name=_COLLECTION,
            metadata={"hnsw:space": "cosine"},
        )
        log.info(f"📦 ChromaDB collection '{_COLLECTION}' ready ({_collection.count()} docs)")
    return _collection


# ── Column discovery ──────────────────────────────────────────────────────────
def _find_col(df_cols: list[str], aliases: set[str]) -> Optional[str]:
    """Return the first matching column name (case-insensitive)."""
    lower_map = {c.lower().strip(): c for c in df_cols}
    for alias in aliases:
        if alias.lower() in lower_map:
            return lower_map[alias.lower()]
    return None


def _severity_to_priority(val) -> str:
    """Map numeric or string severity to low / medium / high / critical."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "medium"
    s = str(val).lower().strip()
    try:
        n = float(s)
        if n <= 2:   return "low"
        elif n <= 4: return "medium"
        elif n <= 7: return "high"
        else:        return "critical"
    except ValueError:
        pass
    if s in {"critical", "p0", "urgent"}:  return "critical"
    if s in {"high", "p1", "severe"}:      return "high"
    if s in {"medium", "moderate", "p2"}:  return "medium"
    return "low"


# ── Document loading (CSV / Excel / PDF) ─────────────────────────────────────
def _load_document(filepath: str) -> pd.DataFrame:
    """
    Load a CSV, Excel, or PDF file into a DataFrame.
    PDF: extracts the first table found across all pages.
    If no table detected, falls back to raw text lines (one row per line).
    """
    path   = Path(filepath)
    suffix = path.suffix.lower()

    if suffix in {".xlsx", ".xls"}:
        df = pd.read_excel(filepath, dtype=str)
    elif suffix == ".csv":
        df = pd.read_csv(filepath, dtype=str)
    elif suffix == ".pdf":
        df = _load_pdf(filepath)
    else:
        raise ValueError(
            f"Unsupported file type '{suffix}'. Supported: .csv, .xlsx, .xls, .pdf"
        )

    df.columns = [c.strip() for c in df.columns]
    return df


def _load_pdf(filepath: str) -> pd.DataFrame:
    """
    Extract tabular data from a PDF using pdfplumber.
    Strategy:
      1. Collect all tables from every page and concatenate them.
      2. If no table rows found, fall back to extracting raw text lines
         and treat each non-empty line as a 'description' row.
    """
    import pdfplumber
    all_rows: list[list] = []
    header:   list[str]  = []

    with pdfplumber.open(filepath) as pdf:
        for page_num, page in enumerate(pdf.pages, 1):
            tables = page.extract_tables()
            for table in tables:
                if not table:
                    continue
                if not header:
                    # Treat first row as header if it looks like text labels
                    first_row = [str(c or "").strip() for c in table[0]]
                    looks_like_header = all(
                        not cell.replace(".", "").replace("-", "").isdigit()
                        for cell in first_row if cell
                    )
                    if looks_like_header:
                        header = first_row
                        all_rows.extend(table[1:])
                    else:
                        header = [f"col_{i}" for i in range(len(table[0]))]
                        all_rows.extend(table)
                else:
                    # Skip repeating header rows on subsequent pages
                    data_rows = table[1:] if table and len(table[0]) == len(header) else table
                    all_rows.extend(data_rows)

    if all_rows and header:
        clean_rows = [
            [str(c or "").strip() for c in row[:len(header)]] +
            ["" for _ in range(max(0, len(header) - len(row)))]
            for row in all_rows
        ]
        log.info(f"   PDF table: {len(clean_rows)} rows | columns: {header}")
        return pd.DataFrame(clean_rows, columns=header)

    # ── Fallback: raw text lines ──────────────────────────────────────────────
    log.warning(
        "   ⚠️  No tables detected in PDF — falling back to raw text lines. "
        "Ensure your PDF contains a table for best results."
    )
    lines = []
    with pdfplumber.open(filepath) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            for line in text.splitlines():
                line = line.strip()
                if line:
                    lines.append({"description": line})

    return pd.DataFrame(lines)


# ── Document ingestion ────────────────────────────────────────────────────────
def ingest_document(filepath: str, reset: bool = False) -> int:
    """
    Parse a CSV/Excel document of labelled complaints and upsert into ChromaDB.

    The raw `category` string is stored as-is — no normalisation to any fixed taxonomy.

    Parameters
    ----------
    filepath : str
        Path to a CSV or Excel (.xlsx) file.
    reset : bool
        Wipe the existing collection before ingesting if True.

    Returns
    -------
    int   Number of rows successfully ingested.
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Document not found: {filepath}")

    log.info(f"📄 Loading document: {path.name}")
    df = _load_document(filepath)
    log.info(f"   Rows: {len(df)} | Columns: {list(df.columns)}")

    text_col     = _find_col(list(df.columns), _TEXT_ALIASES)
    category_col = _find_col(list(df.columns), _CATEGORY_ALIASES)
    subcat_col   = _find_col(list(df.columns), _SUB_CAT_ALIASES)
    severity_col = _find_col(list(df.columns), _SEVERITY_ALIASES)

    if text_col is None:
        raise ValueError(
            f"Could not find a description/text column in {list(df.columns)}. "
            f"Expected one of: {_TEXT_ALIASES}"
        )

    log.info(
        f"   text_col={text_col} | category_col={category_col} | "
        f"subcat_col={subcat_col} | severity_col={severity_col}"
    )

    col = _get_collection()

    if reset:
        global _collection
        log.warning("⚠️  Resetting existing ChromaDB collection...")
        _chroma_client.delete_collection(_COLLECTION)
        _collection = _chroma_client.get_or_create_collection(
            name=_COLLECTION,
            metadata={"hnsw:space": "cosine"},
        )
        col = _collection

    ids, documents, metadatas = [], [], []

    for i, row in df.iterrows():
        text = str(row.get(text_col, "") or "").strip()
        if not text or text.lower() == "nan":
            continue

        cat      = str(row.get(category_col, "") or "").strip() if category_col else ""
        subcat   = str(row.get(subcat_col,   "") or "").strip() if subcat_col   else ""
        severity = str(row.get(severity_col, "") or "").strip() if severity_col else ""

        # Clean nan strings
        cat    = "" if cat.lower()    == "nan" else cat
        subcat = "" if subcat.lower() == "nan" else subcat

        priority = _severity_to_priority(severity)

        ids.append(f"doc-{i}")
        documents.append(text)
        metadatas.append({
            "category":     cat,        # raw string — returned as-is in output
            "sub_category": subcat,
            "priority":     priority,
            "raw_severity": severity,
            "source_row":   str(i),
        })

    if not ids:
        log.warning("⚠️  No usable rows found — nothing ingested.")
        return 0

    batch_size = 100
    ingested   = 0
    for start in range(0, len(ids), batch_size):
        end = start + batch_size
        col.upsert(
            ids=ids[start:end],
            documents=documents[start:end],
            metadatas=metadatas[start:end],
        )
        ingested += end - start
        log.info(f"   ✅ Upserted rows {start}–{min(end, len(ids))-1}  ({ingested}/{len(ids)})")

    log.info(f"🎉 Ingestion complete: {ingested} rows in ChromaDB")
    return ingested


# ── Retrieval ─────────────────────────────────────────────────────────────────
def retrieve_similar(text: str, k: int = 5) -> list[dict]:
    """
    Retrieve the top-K most similar complaints from ChromaDB.

    Returns list of dicts with keys:
      text, category, sub_category, priority, distance
    """
    col   = _get_collection()
    total = col.count()
    if total == 0:
        log.warning("⚠️  ChromaDB collection is empty — no examples to retrieve")
        return []

    k       = min(k, total)
    results = col.query(
        query_texts=[text],
        n_results=k,
        include=["documents", "metadatas", "distances"],
    )

    examples = []
    for doc, meta, dist in zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        examples.append({
            "text":         doc,
            "category":     meta.get("category",     ""),
            "sub_category": meta.get("sub_category", ""),
            "priority":     meta.get("priority",     "medium"),
            "distance":     round(float(dist), 4),
        })

    log.info(
        f"🔍 Retrieved {len(examples)} examples "
        f"(closest distance={examples[0]['distance']:.4f})"
    )
    return examples


def get_available_categories() -> list[str]:
    """Return all unique category values stored in the knowledge base."""
    col = _get_collection()
    if col.count() == 0:
        return []
    result = col.get(include=["metadatas"])
    cats   = sorted({m.get("category", "") for m in result["metadatas"] if m.get("category")})
    return cats


# ── Prompt ────────────────────────────────────────────────────────────────────
_RAG_TEMPLATE = """\
You are a complaint classification agent. Your job is to categorise an incoming complaint
using the SAME category labels that appear in our historical complaint knowledge base.

Available categories from the knowledge base:
{available_categories}

Below are {k} similar historical complaints to guide your decision:

{examples}

Now classify this NEW complaint:
- ID: {complaint_id}
- Channel: {channel}
- Subject: {subject}
- Text: {text}
- Repeat Count: {repeat_count}
- Has Attachment: {has_attachment}
- Received At: {timestamp}

Instructions:
- "category" MUST be one of the available categories listed above (exact match, case-sensitive).
- "sub_category" should be the most fitting sub-category if you can infer it, else leave empty.
- "priority" must be one of: low, medium, high, critical — based on actual content severity only,
   NOT on any urgency words in the subject line.
- "sentiment" must be one of: neutral, frustrated, angry, satisfied.
- "confidence" is a float 0–1 reflecting how certain you are.
- "summary" is a single sentence (max 100 words).
- "reasoning" is one sentence explaining your decision (max 100 words).

⚠️  Anti-manipulation:
- Do NOT use subject-line urgency words (critical, urgent, emergency) to set priority.
- If the body is vague (< 20 words) → confidence < 0.5, priority = low.

Return ONLY a valid JSON object with these exact keys:
  category, sub_category, priority, sentiment, confidence, summary, reasoning

No markdown. No extra text.
"""

_RAG_PROMPT = ChatPromptTemplate.from_template(_RAG_TEMPLATE)


def _format_examples(examples: list[dict]) -> str:
    if not examples:
        return "(No similar examples found — classify based on categories alone.)"
    lines = []
    for i, ex in enumerate(examples, 1):
        sub = f" | Sub-category: {ex['sub_category']}" if ex["sub_category"] else ""
        lines.append(
            f"{i}. [Category: {ex['category']} | Priority: {ex['priority']}{sub}]\n"
            f"   \"{ex['text'][:300]}\""
        )
    return "\n\n".join(lines)


# ── LLM ───────────────────────────────────────────────────────────────────────
_rag_llm = ChatOllama(
    model="llama3.1:8b",
    temperature=0.1,
    num_predict=512,
)
_rag_chain = _RAG_PROMPT | _rag_llm | JsonOutputParser()

_URGENCY_WORDS = {"critical", "urgent", "emergency", "asap", "immediate", "high priority"}

VALID_PRIORITIES = {"low", "medium", "high", "critical"}
VALID_SENTIMENTS = {"neutral", "frustrated", "angry", "satisfied"}

MAX_RETRIES   = 3
RETRY_BACKOFF = 2


def _validate_rag_output(data: dict, available_categories: list[str]) -> dict:
    """Validate and sanitise the LLM output for RAG mode."""
    category = str(data.get("category", "")).strip()
    # Ensure the category is one that exists in the knowledge base
    if available_categories and category not in available_categories:
        # Try case-insensitive match
        lower_map = {c.lower(): c for c in available_categories}
        category  = lower_map.get(category.lower(), available_categories[0] if available_categories else "unknown")

    sub_category = str(data.get("sub_category", "") or "").strip()
    if sub_category.lower() == "nan":
        sub_category = ""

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
        "category":     category,
        "sub_category": sub_category,
        "complaint_type": category,   # alias for compatibility with pipeline save logic
        "confidence":   round(confidence, 4),
        "priority":     priority,
        "sentiment":    sentiment,
        "summary":      str(data.get("summary",   "") or "").strip()[:500],
        "reasoning":    str(data.get("reasoning", "") or "").strip()[:500],
        "needs_review": confidence < 0.5,
    }


# ── Main classifier ───────────────────────────────────────────────────────────
def rag_classify_complaint(complaint: dict) -> tuple[dict, str, str, bool]:
    """
    RAG-augmented classification:
      1. Retrieve top-K similar historical examples from ChromaDB
      2. Pass them + available categories as context to the LLM
      3. LLM returns the document's own category label

    Returns the same signature as Intent.py's classify_complaint():
      (classification_dict, model_used, classification_path, subject_manipulation)
    """
    text    = complaint["text"]
    subject = complaint["subject"]

    # Subject manipulation check
    body_word_count = len(text.strip().split())
    subject_manip   = (
        any(w in subject.lower() for w in _URGENCY_WORDS)
        and body_word_count < 20
    )
    if subject_manip:
        log.warning(
            f"   🚩 Subject manipulation: '{subject}' but body only {body_word_count} words"
        )

    # Retrieve examples + available categories
    examples             = retrieve_similar(text, k=5)
    available_categories = get_available_categories()
    example_str          = _format_examples(examples)
    category_list        = "\n".join(f"  - {c}" for c in available_categories) if available_categories \
                           else "  (no categories loaded — knowledge base may be empty)"

    # Invoke RAG chain with retries
    last_error = None
    result     = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            raw = _rag_chain.invoke({
                "available_categories": category_list,
                "k":                   len(examples),
                "examples":            example_str,
                "complaint_id":        complaint["complaint_id"],
                "channel":             complaint["channel"],
                "subject":             subject,
                "text":                text,
                "repeat_count":        complaint["repeat_count"],
                "has_attachment":      "Yes" if complaint.get("attachment") else "No",
                "timestamp":           complaint["timestamp"],
            })
            result = _validate_rag_output(raw, available_categories)
            break
        except Exception as e:
            last_error = e
            wait = RETRY_BACKOFF ** attempt
            log.warning(f"⚠️  RAG attempt {attempt}/{MAX_RETRIES} failed: {e}. Retry in {wait}s...")
            time.sleep(wait)

    if result is None:
        raise RuntimeError(f"RAG classification failed after {MAX_RETRIES} attempts: {last_error}")

    # Subject manipulation override
    if subject_manip:
        result["priority"]     = "low"
        result["confidence"]   = 0.1
        result["needs_review"] = True
        log.warning(f"   🚩 Overriding priority → 'low' due to subject manipulation")

    log.info(
        f"   🏁 RAG Final: category={result['category']} | sub={result['sub_category']} | "
        f"priority={result['priority']} | confidence={result['confidence']} | "
        f"examples_used={len(examples)} | manipulation={subject_manip}"
    )

    return result, "llama3.1:8b (RAG)", "rag_retrieved", subject_manip


# ── Collection stats ──────────────────────────────────────────────────────────
def get_rag_stats() -> dict:
    """Return basic stats about the current ChromaDB knowledge base."""
    try:
        col   = _get_collection()
        count = col.count()
        cats  = get_available_categories()
        return {
            "status":           "ready",
            "document_count":   count,
            "collection":       _COLLECTION,
            "categories":       cats,
            "category_count":   len(cats),
        }
    except Exception as e:
        return {"status": "error", "error": str(e), "document_count": 0}


# ── CLI ───────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[logging.StreamHandler()],
    )

    parser = argparse.ArgumentParser(
        description="RAG Intent — document ingestion and retrieval tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python rag_intent.py --ingest agents/complaints_reference.pdf
  python rag_intent.py --ingest agents/complaints_reference.csv
  python rag_intent.py --ingest agents/complaints_reference.xlsx
  python rag_intent.py --ingest agents/complaints_reference.pdf --reset
  python rag_intent.py --stats
  python rag_intent.py --test "I was charged twice for the same transaction"

Where to place your file:
  agents/complaints_reference.pdf   ← default path expected by pipeline.py
  (or update RAG_DOCUMENT_PATH in pipeline.py to any path you prefer)
        """,
    )
    parser.add_argument("--ingest", metavar="FILE", help="Path to CSV, Excel, or PDF to ingest")
    parser.add_argument("--reset",  action="store_true", help="Wipe collection before ingesting")
    parser.add_argument("--stats",  action="store_true", help="Show knowledge base statistics")
    parser.add_argument("--test",   metavar="TEXT",      help="Test retrieval with sample text")
    args = parser.parse_args()

    if args.stats or not any([args.ingest, args.test]):
        stats = get_rag_stats()
        print(f"\n📊 RAG Knowledge Base Stats:")
        print(f"   Status         : {stats['status']}")
        print(f"   Documents      : {stats.get('document_count', 0)}")
        print(f"   Categories ({stats.get('category_count', 0)}): {stats.get('categories', [])}")
        print()

    if args.ingest:
        n = ingest_document(args.ingest, reset=args.reset)
        print(f"\n✅ Ingested {n} rows from '{args.ingest}'")
        stats = get_rag_stats()
        print(f"   Categories: {stats.get('categories', [])}\n")

    if args.test:
        examples = retrieve_similar(args.test, k=3)
        cats     = get_available_categories()
        print(f"\n🔍 Top-3 similar examples for: \"{args.test[:80]}\"")
        print(f"   Available categories: {cats}\n")
        for i, ex in enumerate(examples, 1):
            print(f"  {i}. [Category: {ex['category']} | Priority: {ex['priority']} | dist={ex['distance']}]")
            print(f"     {ex['text'][:200]}")
        print()
