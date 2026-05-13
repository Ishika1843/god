# import re
# import time
# import uuid
# import json
# import hashlib
# import logging
# import psycopg2
# import psycopg2.pool
# import sys
# import os
# from typing   import Optional
# from datetime import datetime
# from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

# # ── Import shared config ──────────────────────────────────────────────────────
# _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# sys.path.insert(0, os.path.join(_root, "agents"))
# from config import (
#     POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER,
#     POSTGRES_PASSWORD, POSTGRES_PORT
# )

# try:
#     from bs4 import BeautifulSoup
# except ImportError:
#     raise ImportError("pip install beautifulsoup4")

# # ── Load dynamic company from domain_config.json ─────────────────────────────
# domain_config_path = os.path.join(_root, "agents", "domain_config.json")
# try:
#     with open(domain_config_path, "r", encoding="utf-8") as f:
#         domain_config = json.load(f)
#         tp_url = domain_config.get("trustpilot_url", "")
#         if tp_url:
#             parts = tp_url.strip("/").split("/")
#             slug = "/".join(parts[-2:])
#             company_name = parts[-2].replace("www.", "").split(".")[0].capitalize()
#         else:
#             COMPANIES = [("HSBC UK", "www.hsbc.co.uk")]
# except Exception:
#     COMPANIES = [("HSBC UK", "www.hsbc.co.uk")]

# MAX_PAGES       = 10
# PAGE_DELAY      = 3
# COMPANY_DELAY   = 5
# TRUSTPILOT_BASE = "https://www.trustpilot.com/review"

# # ── Logging ───────────────────────────────────────────────────────────────────
# logging.basicConfig(
#     level=logging.INFO,
#     format="%(asctime)s [%(levelname)s] %(message)s",
#     handlers=[
#         logging.StreamHandler(),
#         logging.FileHandler("scraper_agent.log", encoding="utf-8")
#     ]
# )
# log = logging.getLogger(__name__)

# # ── Connection pool ───────────────────────────────────────────────────────────
# _pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None

# def get_pool() -> psycopg2.pool.ThreadedConnectionPool:
#     global _pool
#     if _pool is None or _pool.closed:
#         log.info("🔌 Initializing scraper DB connection pool...")
#         _pool = psycopg2.pool.ThreadedConnectionPool(
#             minconn=1, maxconn=5,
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

# # ── Init table ────────────────────────────────────────────────────────────────
# def init_reviews_table():
#     conn = get_conn()
#     try:
#         cursor = conn.cursor()
#         cursor.execute("""
#             CREATE TABLE IF NOT EXISTS trustpilot_reviews (
#                 complaint_id  TEXT PRIMARY KEY,
#                 customer_name TEXT,
#                 subject       TEXT,
#                 review_text   TEXT,
#                 review_hash   TEXT,
#                 timestamp     TIMESTAMPTZ,
#                 repeat_count  INTEGER DEFAULT 1,
#                 channel       VARCHAR(20),
#                 platform      VARCHAR(50),
#                 rating        NUMERIC(3,1),
#                 source_url    TEXT,
#                 raw_json      JSONB,
#                 created_at    TIMESTAMPTZ DEFAULT NOW(),
#                 updated_at    TIMESTAMPTZ DEFAULT NOW()
#             )
#         """)

#         cursor.execute("""
#             DO $
#             BEGIN
#                 IF NOT EXISTS (
#                     SELECT 1 FROM information_schema.columns
#                     WHERE table_name='trustpilot_reviews'
#                     AND column_name='review_hash'
#                 ) THEN
#                     ALTER TABLE trustpilot_reviews ADD COLUMN review_hash TEXT;
#                 END IF;
#             END $$;
#         """)

#         cursor.execute("""
#             UPDATE trustpilot_reviews
#             SET review_hash = MD5(review_text)
#             WHERE review_hash IS NULL AND review_text IS NOT NULL
#         """)

#         cursor.execute("""
#             CREATE UNIQUE INDEX IF NOT EXISTS idx_tp_review_hash
#             ON trustpilot_reviews(review_hash)
#         """)

#         for idx, col in [
#             ("idx_tp_platform",  "platform"),
#             ("idx_tp_rating",    "rating"),
#             ("idx_tp_timestamp", "timestamp"),
#         ]:
#             cursor.execute(f"CREATE INDEX IF NOT EXISTS {idx} ON trustpilot_reviews({col})")

#         conn.commit()
#         cursor.close()
#         log.info("✅ Trustpilot reviews table ready")
#     except Exception as e:
#         conn.rollback()
#         log.error(f"❌ Failed to init trustpilot_reviews table: {e}")
#         raise
#     finally:
#         release_conn(conn)

# # ── Parse reviews from HTML ───────────────────────────────────────────────────
# def parse_page(html: str, slug: str, company_name: str) -> list[dict]:
#     soup    = BeautifulSoup(html, "html.parser")
#     reviews = []

#     # ── Primary: parse from __NEXT_DATA__ JSON ────────────────────────────────
#     script = soup.find("script", {"id": "__NEXT_DATA__"})
#     if script:
#         try:
#             data        = json.loads(script.string)
#             props       = data.get("props", {}).get("pageProps", {})
#             raw_reviews = props.get("reviews", [])

#             for r in raw_reviews:
#                 consumer = r.get("consumer", {})
#                 dates    = r.get("dates", {})

#                 rating = None
#                 stars  = r.get("rating", {})
#                 if isinstance(stars, dict):
#                     rating = stars.get("stars")
#                 elif isinstance(stars, (int, float)):
#                     rating = stars

#                 ts        = None
#                 published = dates.get("publishedDate") if isinstance(dates, dict) else None
#                 if published:
#                     try:
#                         ts = datetime.fromisoformat(published.replace("Z", "+00:00"))
#                     except Exception:
#                         pass

#                 text  = (r.get("text")  or "").strip()
#                 title = (r.get("title") or "").strip()
#                 if not text:
#                     continue

#                 reviews.append({
#                     "complaint_id":  f"TP-{str(uuid.uuid4())[:8].upper()}",
#                     "customer_name": consumer.get("displayName") or "Anonymous",
#                     "subject":       title,
#                     "review_text":   text,
#                     "review_hash":   hashlib.md5(text.encode("utf-8")).hexdigest(),
#                     "timestamp":     ts,
#                     "rating":        float(rating) if rating else None,
#                     "platform":      "Trustpilot",
#                     "channel":       "WEB",
#                     "source_url":    f"{TRUSTPILOT_BASE}/{slug}",
#                     "company":       company_name,
#                     "repeat_count":  1,
#                 })

#             if reviews:
#                 return reviews

#         except Exception as e:
#             log.warning(f"   ⚠️  JSON parse failed, falling back to HTML: {e}")

#     # ── Fallback: parse from HTML directly ────────────────────────────────────
#     cards = soup.find_all("article", attrs={"data-service-review-card-paper": True})
#     for card in cards:
#         rating   = None
#         star_div = card.find(attrs={"data-service-review-rating": True})
#         if star_div:
#             try:
#                 rating = float(star_div["data-service-review-rating"])
#             except Exception:
#                 pass

#         name_el  = card.find(attrs={"data-consumer-name": True})
#         name     = name_el["data-consumer-name"] if name_el else "Anonymous"
#         title_el = card.find("h2")
#         title    = title_el.get_text(strip=True) if title_el else ""
#         body_el  = card.find(attrs={"data-service-review-text-typography": "true"})
#         if not body_el:
#             body_el = card.find("p")
#         body     = body_el.get_text(separator="\n", strip=True) if body_el else ""

#         ts      = None
#         time_el = card.find("time")
#         if time_el and time_el.get("datetime"):
#             try:
#                 ts = datetime.fromisoformat(time_el["datetime"].replace("Z", "+00:00"))
#             except Exception:
#                 pass

#         if not body:
#             continue

#         reviews.append({
#             "complaint_id":  f"TP-{str(uuid.uuid4())[:8].upper()}",
#             "customer_name": name,
#             "subject":       title,
#             "review_text":   body,
#             "review_hash":   hashlib.md5(body.encode("utf-8")).hexdigest(),
#             "timestamp":     ts,
#             "rating":        rating,
#             "platform":      "Trustpilot",
#             "channel":       "WEB",
#             "source_url":    f"{TRUSTPILOT_BASE}/{slug}",
#             "company":       company_name,
#             "repeat_count":  1,
#         })

#     return reviews

# # ── Get total pages ───────────────────────────────────────────────────────────
# def get_total_pages(html: str) -> int:
#     soup   = BeautifulSoup(html, "html.parser")
#     script = soup.find("script", {"id": "__NEXT_DATA__"})
#     if script:
#         try:
#             data  = json.loads(script.string)
#             props = data.get("props", {}).get("pageProps", {})
#             total = (
#                 props.get("totalReviews") or
#                 props.get("businessUnit", {}).get("numberOfReviews") or
#                 props.get("filters", {}).get("numberOfReviews")
#             )
#             if total:
#                 pages = min((int(total) // 20) + 1, MAX_PAGES)
#                 log.info(f"   📊 Found {total:,} total reviews → scraping {pages} pages (max={MAX_PAGES})")
#                 return pages
#         except Exception:
#             pass
#     return 1

# # ── Save one review ───────────────────────────────────────────────────────────
# def save_review(review: dict) -> bool:
#     conn = get_conn()
#     try:
#         cursor = conn.cursor()
#         cursor.execute("""
#             INSERT INTO trustpilot_reviews (
#                 complaint_id, customer_name, subject,
#                 review_text, review_hash, timestamp,
#                 repeat_count, channel, platform,
#                 rating, source_url, raw_json,
#                 created_at, updated_at
#             ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW(),NOW())
#             ON CONFLICT (review_hash) DO NOTHING
#         """, (
#             review["complaint_id"],
#             review.get("customer_name"),
#             review.get("subject"),
#             review.get("review_text"),
#             review.get("review_hash"),
#             review.get("timestamp"),
#             review.get("repeat_count") or 1,
#             review.get("channel") or "WEB",
#             review.get("platform") or "Trustpilot",
#             review.get("rating"),
#             review.get("source_url"),
#             json.dumps({k: str(v) for k, v in review.items() if v is not None}),
#         ))
#         saved = cursor.rowcount > 0
#         conn.commit()
#         cursor.close()
#         return saved
#     except Exception as e:
#         conn.rollback()
#         log.error(f"❌ Save failed for {review['complaint_id']}: {e}")
#         return False
#     finally:
#         release_conn(conn)

# # ── Crawl one company using Playwright ───────────────────────────────────────
# def crawl_company(name: str, slug: str) -> tuple[int, int]:
#     log.info(f"\n{'─'*60}")
#     log.info(f"  🏢 Company : {name}")
#     log.info(f"  🌐 URL     : {TRUSTPILOT_BASE}/{slug}")
#     log.info(f"{'─'*60}")

#     saved   = 0
#     skipped = 0

#     with sync_playwright() as p:
#         browser = p.chromium.launch(headless=True)
#         context = browser.new_context(
#             user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
#             viewport={"width": 1280, "height": 800},
#             locale="en-US",
#         )
#         page = context.new_page()

#         # Block unnecessary resources to speed things up
#         page.route("**/*.{png,jpg,jpeg,gif,svg,mp4,woff,woff2}", lambda route: route.abort())

#         # Fetch page 1
#         url = f"{TRUSTPILOT_BASE}/{slug}?page=1&sort=recency"
#         log.info(f"  [Page 1] Fetching with Playwright browser...")
#         try:
#             page.goto(url, wait_until="domcontentloaded", timeout=30000)
#             page.wait_for_timeout(2000)  # let JS render
#             html = page.content()
#         except PlaywrightTimeout:
#             log.error(f"  ❌ Timeout loading page 1 for {slug}")
#             browser.close()
#             return 0, 0

#         # Check for block / login walls
#         if "trustpilot.com/users/connect" in page.url or "403" in page.title():
#             log.warning(f"  🔒 Blocked or login wall detected at page 1")
#             browser.close()
#             return 0, 0

#         if not html or len(html) < 1000:
#             log.error(f"  ❌ Got empty or near-empty page for {slug}")
#             browser.close()
#             return 0, 0

#         total_pages = get_total_pages(html)
#         reviews     = parse_page(html, slug, name)
#         log.info(f"  [Page 1] {len(reviews)} reviews parsed")

#         for r in reviews:
#             if save_review(r): saved   += 1
#             else:              skipped += 1

#         log.info(f"  [Page 1] ✅ {saved} saved  ⏭️  {skipped} duplicates")

#         # Remaining pages
#         for pg in range(2, total_pages + 1):
#             log.info(f"  [Page {pg}/{total_pages}] Fetching...")
#             try:
#                 page.goto(
#                     f"{TRUSTPILOT_BASE}/{slug}?page={pg}&sort=recency",
#                     wait_until="domcontentloaded",
#                     timeout=30000
#                 )
#                 page.wait_for_timeout(2000)
#                 html = page.content()
#             except PlaywrightTimeout:
#                 log.warning(f"  🛑 Timeout at page {pg} — stopping")
#                 break

#             if "users/connect" in page.url:
#                 log.warning(f"  🔒 Login wall at page {pg} — stopping")
#                 break

#             reviews = parse_page(html, slug, name)
#             log.info(f"  [Page {pg}/{total_pages}] {len(reviews)} parsed")

#             page_saved = page_skipped = 0
#             for r in reviews:
#                 if save_review(r):
#                     saved += 1; page_saved += 1
#                 else:
#                     skipped += 1; page_skipped += 1

#             log.info(f"  [Page {pg}/{total_pages}] ✅ {page_saved} saved  ⏭️  {page_skipped} duplicates  (total: {saved})")
#             time.sleep(PAGE_DELAY)

#         browser.close()

#     # Rating breakdown
#     conn = get_conn()
#     try:
#         cursor = conn.cursor()
#         cursor.execute("""
#             SELECT rating, COUNT(*) as count
#             FROM trustpilot_reviews
#             WHERE source_url LIKE %s AND rating IS NOT NULL
#             GROUP BY rating ORDER BY rating DESC
#         """, (f"%{slug}%",))
#         rows = cursor.fetchall()
#         cursor.close()
#         if rows:
#             log.info(f"\n  📊 Rating breakdown for {name}:")
#             for row in rows:
#                 stars = int(row[0])
#                 count = int(row[1])
#                 bar   = "█" * min(count, 40)
#                 log.info(f"    {stars}★  {bar} ({count})")
#     except Exception as e:
#         log.error(f"  Rating breakdown failed: {e}")
#     finally:
#         release_conn(conn)

#     return saved, skipped

# # ── Main runner ───────────────────────────────────────────────────────────────
# def run(override_url=None):
#     start_time = time.time()
#     log.info("🕸️  Trustpilot Scraper Agent Starting (Playwright)...")

#     if override_url:
#         slug = override_url.strip("/").split("/")[-1]
#         company_name = slug.replace("www.", "").split(".")[0].capitalize()
#         active_companies = [(company_name, slug)]
#         log.info(f"   Mode      : Override ({override_url})")
#     else:
#         active_companies = COMPANIES
#         log.info(f"   Mode      : Config ({COMPANIES})")

#     log.info(f"   Database  : {POSTGRES_DB}")
#     log.info(f"   Companies : {len(active_companies)}")
#     log.info(f"   Max pages : {MAX_PAGES}")
#     log.info("─" * 60)

#     grand_saved = grand_skipped = 0

#     for name, slug in active_companies:
#         saved, skipped  = crawl_company(name, slug)
#         grand_saved   += saved
#         grand_skipped += skipped
#         if len(active_companies) > 1:
#             log.info(f"\n  ⏳ Waiting {COMPANY_DELAY}s before next company...")
#             time.sleep(COMPANY_DELAY)

#     total_ms = int((time.time() - start_time) * 1000)

#     log.info(f"\n{'='*60}")
#     log.info(f"  🕸️  SCRAPER COMPLETE")
#     log.info(f"{'='*60}")
#     log.info(f"  ✅ New saved   : {grand_saved}")
#     log.info(f"  ⏭️  Duplicates  : {grand_skipped}")
#     log.info(f"  ⏱️  Total time  : {total_ms}ms")

#     conn = get_conn()
#     try:
#         cursor = conn.cursor()
#         cursor.execute("SELECT COUNT(*) FROM trustpilot_reviews")
#         total = cursor.fetchone()[0]
#         log.info(f"  📦 Total in DB : {total:,}")

#         cursor.execute("""
#             SELECT platform, COUNT(*) as c
#             FROM trustpilot_reviews
#             GROUP BY platform ORDER BY c DESC
#         """)
#         rows = cursor.fetchall()
#         if rows:
#             log.info(f"\n  BY PLATFORM:")
#             for row in rows:
#                 bar = "█" * min(int(row[1]), 40)
#                 log.info(f"    {row[0]:<20} {bar} ({row[1]})")

#         cursor.execute("""
#             SELECT rating, COUNT(*) as c
#             FROM trustpilot_reviews
#             WHERE rating IS NOT NULL
#             GROUP BY rating ORDER BY rating DESC
#         """)
#         rows = cursor.fetchall()
#         if rows:
#             log.info(f"\n  BY RATING:")
#             for row in rows:
#                 bar = "█" * min(int(row[1]), 40)
#                 log.info(f"    {int(row[0])}★  {bar} ({row[1]})")

#         cursor.close()
#     except Exception as e:
#         log.error(f"  Summary query failed: {e}")
#     finally:
#         release_conn(conn)

#     log.info(f"\n  ➡️  Next step → Intent Agent will classify new reviews automatically")
#     log.info(f"  📄 Log saved  → scraper_agent.log")
#     log.info(f"{'='*60}\n")


# # ── Entry point ───────────────────────────────────────────────────────────────
# if __name__ == "__main__":
#     init_reviews_table()
#     run()

import re
import time
import uuid
import json
import hashlib
import logging
import psycopg2
import psycopg2.pool
import sys
import os
from typing   import Optional
from datetime import datetime
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

# ── Import shared config ──────────────────────────────────────────────────────
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_root, "agents"))
from config import (
    POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER,
    POSTGRES_PASSWORD, POSTGRES_PORT
)

try:
    from bs4 import BeautifulSoup
except ImportError:
    raise ImportError("pip install beautifulsoup4")

# ── Load dynamic company from domain_config.json ─────────────────────────────
domain_config_path = os.path.join(_root, "generated_configs", "domain_config.json")
try:
    with open(domain_config_path, "r", encoding="utf-8") as f:
        domain_config = json.load(f)
        tp_url = domain_config.get("trustpilot_url", "")
        if tp_url:
            # Extract everything after "/review/" as the slug
            # e.g. "https://www.trustpilot.com/review/www.hsbc.co.uk" → slug = "www.hsbc.co.uk"
            # e.g. "https://www.trustpilot.com/review/combinedinsurance.com/ca-en" → slug = "combinedinsurance.com/ca-en"
            review_marker = "/review/"
            if review_marker in tp_url:
                slug = tp_url.split(review_marker, 1)[1].strip("/")
            else:
                parts = tp_url.strip("/").split("/")
                slug  = parts[-1]
            company_name = slug.split("/")[0].replace("www.", "").split(".")[0].capitalize()
            COMPANIES    = [(company_name, slug)]
        else:
            COMPANIES = [("HSBC UK", "www.hsbc.co.uk")]
except Exception:
    COMPANIES = [("HSBC UK", "www.hsbc.co.uk")]

MAX_PAGES       = 10
PAGE_DELAY      = 3
COMPANY_DELAY   = 5
TRUSTPILOT_BASE = "https://www.trustpilot.com/review"

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("scraper_agent.log", encoding="utf-8")
    ]
)
log = logging.getLogger(__name__)

# ── Connection pool ───────────────────────────────────────────────────────────
_pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None

def get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    global _pool
    if _pool is None or _pool.closed:
        log.info("🔌 Initializing scraper DB connection pool...")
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

# ── Init table ────────────────────────────────────────────────────────────────
def init_reviews_table():
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trustpilot_reviews (
                complaint_id  TEXT PRIMARY KEY,
                customer_name TEXT,
                subject       TEXT,
                review_text   TEXT,
                review_hash   TEXT,
                timestamp     TIMESTAMPTZ,
                repeat_count  INTEGER DEFAULT 1,
                channel       VARCHAR(20),
                platform      VARCHAR(50),
                rating        NUMERIC(3,1),
                source_url    TEXT,
                raw_json      JSONB,
                created_at    TIMESTAMPTZ DEFAULT NOW(),
                updated_at    TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        cursor.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name='trustpilot_reviews'
                    AND column_name='review_hash'
                ) THEN
                    ALTER TABLE trustpilot_reviews ADD COLUMN review_hash TEXT;
                END IF;
            END $$;
        """)

        cursor.execute("""
            UPDATE trustpilot_reviews
            SET review_hash = MD5(review_text)
            WHERE review_hash IS NULL AND review_text IS NOT NULL
        """)

        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_tp_review_hash
            ON trustpilot_reviews(review_hash)
        """)

        for idx, col in [
            ("idx_tp_platform",  "platform"),
            ("idx_tp_rating",    "rating"),
            ("idx_tp_timestamp", "timestamp"),
        ]:
            cursor.execute(f"CREATE INDEX IF NOT EXISTS {idx} ON trustpilot_reviews({col})")

        conn.commit()
        cursor.close()
        log.info("✅ Trustpilot reviews table ready")
    except Exception as e:
        conn.rollback()
        log.error(f"❌ Failed to init trustpilot_reviews table: {e}")
        raise
    finally:
        release_conn(conn)

# ── Parse reviews from HTML ───────────────────────────────────────────────────
def parse_page(html: str, slug: str, company_name: str) -> list[dict]:
    soup    = BeautifulSoup(html, "html.parser")
    reviews = []

    # ── Primary: parse from __NEXT_DATA__ JSON ────────────────────────────────
    script = soup.find("script", {"id": "__NEXT_DATA__"})
    if script:
        try:
            data        = json.loads(script.string)
            props       = data.get("props", {}).get("pageProps", {})
            raw_reviews = props.get("reviews", [])

            for r in raw_reviews:
                consumer = r.get("consumer", {})
                dates    = r.get("dates", {})

                rating = None
                stars  = r.get("rating", {})
                if isinstance(stars, dict):
                    rating = stars.get("stars")
                elif isinstance(stars, (int, float)):
                    rating = stars

                ts        = None
                published = dates.get("publishedDate") if isinstance(dates, dict) else None
                if published:
                    try:
                        ts = datetime.fromisoformat(published.replace("Z", "+00:00"))
                    except Exception:
                        pass

                text  = (r.get("text")  or "").strip()
                title = (r.get("title") or "").strip()
                if not text:
                    continue

                reviews.append({
                    "complaint_id":  f"TP-{str(uuid.uuid4())[:8].upper()}",
                    "customer_name": consumer.get("displayName") or "Anonymous",
                    "subject":       title,
                    "review_text":   text,
                    "review_hash":   hashlib.md5(text.encode("utf-8")).hexdigest(),
                    "timestamp":     ts,
                    "rating":        float(rating) if rating else None,
                    "platform":      "Trustpilot",
                    "channel":       "WEB",
                    "source_url":    f"{TRUSTPILOT_BASE}/{slug}",
                    "company":       company_name,
                    "repeat_count":  1,
                })

            if reviews:
                return reviews

        except Exception as e:
            log.warning(f"   ⚠️  JSON parse failed, falling back to HTML: {e}")

    # ── Fallback: parse from HTML directly ────────────────────────────────────
    cards = soup.find_all("article", attrs={"data-service-review-card-paper": True})
    for card in cards:
        rating   = None
        star_div = card.find(attrs={"data-service-review-rating": True})
        if star_div:
            try:
                rating = float(star_div["data-service-review-rating"])
            except Exception:
                pass

        name_el  = card.find(attrs={"data-consumer-name": True})
        name     = name_el["data-consumer-name"] if name_el else "Anonymous"
        title_el = card.find("h2")
        title    = title_el.get_text(strip=True) if title_el else ""
        body_el  = card.find(attrs={"data-service-review-text-typography": "true"})
        if not body_el:
            body_el = card.find("p")
        body     = body_el.get_text(separator="\n", strip=True) if body_el else ""

        ts      = None
        time_el = card.find("time")
        if time_el and time_el.get("datetime"):
            try:
                ts = datetime.fromisoformat(time_el["datetime"].replace("Z", "+00:00"))
            except Exception:
                pass

        if not body:
            continue

        reviews.append({
            "complaint_id":  f"TP-{str(uuid.uuid4())[:8].upper()}",
            "customer_name": name,
            "subject":       title,
            "review_text":   body,
            "review_hash":   hashlib.md5(body.encode("utf-8")).hexdigest(),
            "timestamp":     ts,
            "rating":        rating,
            "platform":      "Trustpilot",
            "channel":       "WEB",
            "source_url":    f"{TRUSTPILOT_BASE}/{slug}",
            "company":       company_name,
            "repeat_count":  1,
        })

    return reviews

# ── Get total pages ───────────────────────────────────────────────────────────
def get_total_pages(html: str) -> int:
    soup   = BeautifulSoup(html, "html.parser")
    script = soup.find("script", {"id": "__NEXT_DATA__"})
    if script:
        try:
            data  = json.loads(script.string)
            props = data.get("props", {}).get("pageProps", {})
            total = (
                props.get("totalReviews") or
                props.get("businessUnit", {}).get("numberOfReviews") or
                props.get("filters", {}).get("numberOfReviews")
            )
            if total:
                pages = min((int(total) // 20) + 1, MAX_PAGES)
                log.info(f"   📊 Found {total:,} total reviews → scraping {pages} pages (max={MAX_PAGES})")
                return pages
        except Exception:
            pass
    return 1

# ── Save one review ───────────────────────────────────────────────────────────
def save_review(review: dict) -> bool:
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO trustpilot_reviews (
                complaint_id, customer_name, subject,
                review_text, review_hash, timestamp,
                repeat_count, channel, platform,
                rating, source_url, raw_json,
                created_at, updated_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW(),NOW())
            ON CONFLICT (review_hash) DO NOTHING
        """, (
            review["complaint_id"],
            review.get("customer_name"),
            review.get("subject"),
            review.get("review_text"),
            review.get("review_hash"),
            review.get("timestamp"),
            review.get("repeat_count") or 1,
            review.get("channel") or "WEB",
            review.get("platform") or "Trustpilot",
            review.get("rating"),
            review.get("source_url"),
            json.dumps({k: str(v) for k, v in review.items() if v is not None}),
        ))
        saved = cursor.rowcount > 0
        conn.commit()
        cursor.close()
        return saved
    except Exception as e:
        conn.rollback()
        log.error(f"❌ Save failed for {review['complaint_id']}: {e}")
        return False
    finally:
        release_conn(conn)

# ── Crawl one company using Playwright ───────────────────────────────────────
def crawl_company(name: str, slug: str) -> tuple[int, int]:
    log.info(f"\n{'─'*60}")
    log.info(f"  🏢 Company : {name}")
    log.info(f"  🌐 URL     : {TRUSTPILOT_BASE}/{slug}")
    log.info(f"{'─'*60}")

    saved   = 0
    skipped = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
            locale="en-US",
        )
        page = context.new_page()

        # Block unnecessary resources to speed things up
        page.route("**/*.{png,jpg,jpeg,gif,svg,mp4,woff,woff2}", lambda route: route.abort())

        # Fetch page 1
        url = f"{TRUSTPILOT_BASE}/{slug}?page=1&sort=recency"
        log.info(f"  [Page 1] Fetching with Playwright browser...")
        try:
            page.goto(url, wait_until="networkidle", timeout=45000)
            page.wait_for_timeout(3000)  # let JS render
            html = page.content()
        except PlaywrightTimeout:
            log.error(f"  ❌ Timeout loading page 1 for {slug}")
            browser.close()
            return 0, 0

        # Check for block / login walls
        if "trustpilot.com/users/connect" in page.url or "403" in page.title():
            log.warning(f"  🔒 Blocked or login wall detected at page 1")
            browser.close()
            return 0, 0

        if not html or len(html) < 1000:
            log.error(f"  ❌ Got empty or near-empty page for {slug}")
            browser.close()
            return 0, 0

        total_pages = get_total_pages(html)
        reviews     = parse_page(html, slug, name)
        log.info(f"  [Page 1] {len(reviews)} reviews parsed")

        for r in reviews:
            if save_review(r): saved   += 1
            else:              skipped += 1

        log.info(f"  [Page 1] ✅ {saved} saved  ⏭️  {skipped} duplicates")

        # Remaining pages
        for pg in range(2, total_pages + 1):
            log.info(f"  [Page {pg}/{total_pages}] Fetching...")
            try:
                page.goto(
                    f"{TRUSTPILOT_BASE}/{slug}?page={pg}&sort=recency",
                    wait_until="domcontentloaded",
                    timeout=30000
                )
                page.wait_for_timeout(2000)
                html = page.content()
            except PlaywrightTimeout:
                log.warning(f"  🛑 Timeout at page {pg} — stopping")
                break

            if "users/connect" in page.url:
                log.warning(f"  🔒 Login wall at page {pg} — stopping")
                break

            reviews = parse_page(html, slug, name)
            log.info(f"  [Page {pg}/{total_pages}] {len(reviews)} parsed")

            page_saved = page_skipped = 0
            for r in reviews:
                if save_review(r):
                    saved += 1; page_saved += 1
                else:
                    skipped += 1; page_skipped += 1

            log.info(f"  [Page {pg}/{total_pages}] ✅ {page_saved} saved  ⏭️  {page_skipped} duplicates  (total: {saved})")
            time.sleep(PAGE_DELAY)

        browser.close()

    # Rating breakdown
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT rating, COUNT(*) as count
            FROM trustpilot_reviews
            WHERE source_url LIKE %s AND rating IS NOT NULL
            GROUP BY rating ORDER BY rating DESC
        """, (f"%{slug}%",))
        rows = cursor.fetchall()
        cursor.close()
        if rows:
            log.info(f"\n  📊 Rating breakdown for {name}:")
            for row in rows:
                stars = int(row[0])
                count = int(row[1])
                bar   = "█" * min(count, 40)
                log.info(f"    {stars}★  {bar} ({count})")
    except Exception as e:
        log.error(f"  Rating breakdown failed: {e}")
    finally:
        release_conn(conn)

    return saved, skipped

# ── Main runner ───────────────────────────────────────────────────────────────
def run(override_url=None):
    start_time = time.time()
    log.info("🕸️  Trustpilot Scraper Agent Starting (Playwright)...")

    if override_url:
        parts            = override_url.strip("/").split("/")
        slug             = "/".join(parts[-2:])
        company_name     = parts[-2].replace("www.", "").split(".")[0].capitalize()
        active_companies = [(company_name, slug)]
        log.info(f"   Mode      : Override ({override_url})")
    else:
        active_companies = COMPANIES
        log.info(f"   Mode      : Config ({COMPANIES})")

    log.info(f"   Database  : {POSTGRES_DB}")
    log.info(f"   Companies : {len(active_companies)}")
    log.info(f"   Max pages : {MAX_PAGES}")
    log.info("─" * 60)

    grand_saved = grand_skipped = 0

    for name, slug in active_companies:
        saved, skipped  = crawl_company(name, slug)
        grand_saved   += saved
        grand_skipped += skipped
        if len(active_companies) > 1:
            log.info(f"\n  ⏳ Waiting {COMPANY_DELAY}s before next company...")
            time.sleep(COMPANY_DELAY)

    total_ms = int((time.time() - start_time) * 1000)

    log.info(f"\n{'='*60}")
    log.info(f"  🕸️  SCRAPER COMPLETE")
    log.info(f"{'='*60}")
    log.info(f"  ✅ New saved   : {grand_saved}")
    log.info(f"  ⏭️  Duplicates  : {grand_skipped}")
    log.info(f"  ⏱️  Total time  : {total_ms}ms")

    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM trustpilot_reviews")
        total = cursor.fetchone()[0]
        log.info(f"  📦 Total in DB : {total:,}")

        cursor.execute("""
            SELECT platform, COUNT(*) as c
            FROM trustpilot_reviews
            GROUP BY platform ORDER BY c DESC
        """)
        rows = cursor.fetchall()
        if rows:
            log.info(f"\n  BY PLATFORM:")
            for row in rows:
                bar = "█" * min(int(row[1]), 40)
                log.info(f"    {row[0]:<20} {bar} ({row[1]})")

        cursor.execute("""
            SELECT rating, COUNT(*) as c
            FROM trustpilot_reviews
            WHERE rating IS NOT NULL
            GROUP BY rating ORDER BY rating DESC
        """)
        rows = cursor.fetchall()
        if rows:
            log.info(f"\n  BY RATING:")
            for row in rows:
                bar = "█" * min(int(row[1]), 40)
                log.info(f"    {int(row[0])}★  {bar} ({row[1]})")

        cursor.close()
    except Exception as e:
        log.error(f"  Summary query failed: {e}")
    finally:
        release_conn(conn)

    log.info(f"\n  ➡️  Next step → Intent Agent will classify new reviews automatically")
    log.info(f"  📄 Log saved  → scraper_agent.log")
    log.info(f"{'='*60}\n")


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    init_reviews_table()
    run()