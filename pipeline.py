# import sys
# import os
# import time
# import logging
# import threading

# # ── Path setup ────────────────────────────────────────────────────────────────
# sys.path.insert(0, os.path.join(os.path.dirname(__file__), "email"))
# sys.path.insert(0, os.path.join(os.path.dirname(__file__), "agents"))
# sys.path.insert(0, os.path.join(os.path.dirname(__file__), "scraper"))

# from main    import run_idle_listener
# from Intent  import run_intent_agent, init_intent_table
# from trustpilot import run as run_scraper, init_reviews_table

# # ── Logging ───────────────────────────────────────────────────────────────────
# logging.basicConfig(
#     level=logging.INFO,
#     format="%(asctime)s [%(levelname)s] %(message)s",
#     handlers=[
#         logging.StreamHandler(),
#         logging.FileHandler("pipeline.log", encoding="utf-8")
#     ]
# )
# log = logging.getLogger(__name__)

# # ── Intervals ─────────────────────────────────────────────────────────────────
# INTENT_POLL_INTERVAL   = 30           # seconds — intent agent polling
# SCRAPER_POLL_INTERVAL  = 6 * 60 * 60  # 6 hours — trustpilot scraper


# # ── Intent agent loop ─────────────────────────────────────────────────────────
# def intent_agent_loop():
#     """Polls DB every 30s — classifies emails + trustpilot reviews."""
#     log.info("🤖 Intent Agent thread started")
#     init_intent_table()

#     while True:
#         try:
#             results = run_intent_agent()
#             if results:
#                 email_results = [r for r in results if r["complaint_id"].startswith("EM")]
#                 tp_results    = [r for r in results if r["complaint_id"].startswith("TP-")]
#                 if email_results:
#                     log.info(f"📧 Intent: processed {len(email_results)} email complaint(s)")
#                 if tp_results:
#                     log.info(f"🌐 Intent: processed {len(tp_results)} Trustpilot review(s)")
#         except Exception as e:
#             log.error(f"❌ Intent agent error: {e}")

#         time.sleep(INTENT_POLL_INTERVAL)


# # ── Scraper loop ──────────────────────────────────────────────────────────────
# # def scraper_loop():
# #     """Runs Trustpilot scraper every 6 hours."""
# #     log.info("🕸️  Scraper thread started")
# #     init_reviews_table()

# #     while True:
# #         try:
# #             log.info("🕸️  Starting Trustpilot scrape run...")
# #             run_scraper()
# #             log.info(f"🕸️  Scrape complete — next run in {SCRAPER_POLL_INTERVAL // 3600}h")
# #         except Exception as e:
# #             log.error(f"❌ Scraper error: {e}")

# #         time.sleep(SCRAPER_POLL_INTERVAL)



# def scraper_loop():
#     """Runs Trustpilot scraper every 6 hours."""
#     log.info("🕸️  Scraper thread started")

#     while True:
#         try:
#             log.info("🕸️  Starting Trustpilot scrape run...")
#             run_scraper()
#             log.info(f"🕸️  Scrape complete — next run in {SCRAPER_POLL_INTERVAL // 3600}h")
#         except Exception as e:
#             log.error(f"❌ Scraper error: {e}")

#         time.sleep(SCRAPER_POLL_INTERVAL)
# # ── Main entrypoint ───────────────────────────────────────────────────────────
# def main():
#     log.info("🚀 Starting CCMS Pipeline")
#     log.info("   → Email fetcher     : IMAP IDLE (main thread)")
#     log.info(f"  → Intent agent      : polling every {INTENT_POLL_INTERVAL}s (background thread)")
#     log.info(f"  → Trustpilot scraper: every {SCRAPER_POLL_INTERVAL // 3600}h (background thread)")
#     log.info("─" * 60)

#     # ── Init all tables before any thread starts ──────────────────────────
#     from Intent  import init_intent_table
#     from trustpilot import init_reviews_table
#     init_intent_table()
#     init_reviews_table()
#     log.info("✅ All tables initialized")

#     # Thread 1 — Intent agent
#     intent_thread = threading.Thread(
#         target=intent_agent_loop,
#         name="IntentAgentThread",
#         daemon=True
#     )
#     intent_thread.start()
#     log.info("✅ Intent Agent thread started")

#     # Thread 2 — Trustpilot scraper
#     scraper_thread = threading.Thread(
#         target=scraper_loop,
#         name="ScraperThread",
#         daemon=True
#     )
#     scraper_thread.start()
#     log.info("✅ Scraper thread started")

#     # Main thread — Email IMAP IDLE
#     try:
#         run_idle_listener()
#     except KeyboardInterrupt:
#         log.info("\n🛑 Pipeline shutting down...")
#     except Exception as e:
#         log.error(f"❌ Pipeline crashed: {e}")
#         raise


# if __name__ == "__main__":
#     main()

import sys
import os
import time
import logging
import multiprocessing

# ── Path setup ────────────────────────────────────────────────────────────────
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "email"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "agents"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "scraper"))

from main       import run_idle_listener
from Intent     import run_intent_agent, init_intent_table
from trustpilot import run as run_scraper, init_reviews_table

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("pipeline.log", encoding="utf-8")
    ]
)
log = logging.getLogger(__name__)

# ── Intervals ─────────────────────────────────────────────────────────────────
INTENT_POLL_INTERVAL  = 60
SCRAPER_POLL_INTERVAL = 6 * 60 * 60

# ── Mode selector ─────────────────────────────────────────────────────────────
# Switch between the standard 3-stage LLM pipeline and the RAG-based pipeline.
#
#   INTENT_MODE = "llm"   → Standard: rule-based → LLM classify → LLM verify → tiebreaker
#   INTENT_MODE = "rag"   → RAG:      retrieve similar docs → LLM classify with few-shot context
#
# When using RAG mode, set RAG_DOCUMENT_PATH to the CSV/Excel file containing
# historical complaints with columns: description, category, sub_category, severity_scores
INTENT_MODE        = "rag"   # "llm" | "rag"
RAG_DOCUMENT_PATH  = os.path.join(os.path.dirname(__file__), "agents", "complaints_reference.xlsx")
RAG_TRUSTPILOT_URL = "https://www.trustpilot.com/review/www.hsbc.co.uk"  # Put your specific URL here for RAG mode


# ── Intent agent process ──────────────────────────────────────────────────────
def intent_agent_process(queue: multiprocessing.Queue):
    """
    Listens on queue for specific complaint IDs (immediate trigger)
    AND polls DB every 60s as a safety net for anything missed.
    """
    import sys
    import os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "agents"))
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "scraper"))

    import time
    import logging
    from Intent import run_intent_agent, init_intent_table, set_intent_mode

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler("intent_agent.log", encoding="utf-8")
        ]
    )
    log = logging.getLogger(__name__)

    # ── Apply intent mode from pipeline config ────────────────────────────────
    use_rag = (INTENT_MODE == "rag")
    set_intent_mode(use_rag=use_rag)

    if use_rag:
        log.info(f"📚 RAG mode enabled — loading knowledge base from: {RAG_DOCUMENT_PATH}")
        try:
            from rag_intent import ingest_document, get_rag_stats
            if os.path.exists(RAG_DOCUMENT_PATH):
                ingest_document(RAG_DOCUMENT_PATH)
                stats = get_rag_stats()
                log.info(f"✅ RAG knowledge base ready: {stats['document_count']} examples")
            else:
                log.warning(
                    f"⚠️  RAG document not found: {RAG_DOCUMENT_PATH}\n"
                    f"   Falling back to standard LLM mode."
                )
                set_intent_mode(use_rag=False)
        except Exception as e:
            log.error(f"❌ RAG init failed: {e} — falling back to standard LLM mode")
            set_intent_mode(use_rag=False)

    # ── Init DB table ─────────────────────────────────────────────────────────
    log.info("🤖 Intent Agent process started")
    init_intent_table()

    last_poll = time.time()

    while True:
        # ── Check queue for immediate triggers ────────────────────────────────
        try:
            complaint_id = queue.get(timeout=5)  # wait up to 5s for a new ID
            if complaint_id:
                log.info(f"⚡ Immediate trigger received: {complaint_id}")
                try:
                    run_intent_agent(complaint_id=complaint_id)
                except Exception as e:
                    log.error(f"❌ Intent failed for {complaint_id}: {e}")
        except Exception:
            pass  # queue.Empty — no new emails, continue to poll check

        # ── Periodic poll as safety net ───────────────────────────────────────
        if time.time() - last_poll >= INTENT_POLL_INTERVAL:
            try:
                results = run_intent_agent()  # catches anything missed
                if results:
                    email_results = [r for r in results if r["complaint_id"].startswith("EM")]
                    tp_results    = [r for r in results if r["complaint_id"].startswith("TP-")]
                    if email_results:
                        log.info(f"📧 Poll: processed {len(email_results)} email complaint(s)")
                    if tp_results:
                        log.info(f"🌐 Poll: processed {len(tp_results)} Trustpilot review(s)")
            except Exception as e:
                log.error(f"❌ Poll error: {e}")
            last_poll = time.time()


# ── Scraper process ───────────────────────────────────────────────────────────
def scraper_process(override_url=None):
    import sys
    import os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "agents"))
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "scraper"))

    import time
    import logging
    from trustpilot import run as run_scraper

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler("scraper_agent.log", encoding="utf-8")
        ]
    )
    log = logging.getLogger(__name__)
    log.info("🕸️  Scraper process started")

    while True:
        try:
            log.info("🕸️  Starting Trustpilot scrape run...")
            run_scraper(override_url=override_url)
            log.info(f"🕸️  Scrape complete — next run in {SCRAPER_POLL_INTERVAL // 3600}h")
        except Exception as e:
            log.error(f"❌ Scraper error: {e}")
        time.sleep(SCRAPER_POLL_INTERVAL)


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    import argparse
    parser = argparse.ArgumentParser(description="CCMS Pipeline")
    parser.add_argument("--setup-domain", action="store_true", help="Run domain prompt generator before starting pipeline")
    args = parser.parse_args()

    if args.setup_domain:
        log.info("🚀 Running Prompt Generator Setup...")
        from prompt_generator_agent import main as generator_main
        generator_main()
        log.info("✅ Domain setup complete. Starting pipeline...\n")

    log.info("🚀 Starting CCMS Pipeline")
    log.info("   → Email fetcher     : IMAP IDLE (main process)")
    log.info(f"  → Intent agent      : separate process (queue + {INTENT_POLL_INTERVAL}s poll)")
    log.info(f"  → Trustpilot scraper: separate process, every {SCRAPER_POLL_INTERVAL // 3600}h")
    log.info("─" * 60)

    # ── Init all tables ───────────────────────────────────────────────────────
    init_intent_table()
    init_reviews_table()
    log.info("✅ All tables initialized")

    # ── Shared queue — email process pushes IDs, intent process consumes ──────
    intent_queue = multiprocessing.Queue()

    # ── Start intent agent process ────────────────────────────────────────────
    intent_proc = multiprocessing.Process(
        target=intent_agent_process,
        args=(intent_queue,),
        name="IntentAgentProcess",
        daemon=True
    )
    intent_proc.start()
    log.info(f"✅ Intent Agent process started (PID: {intent_proc.pid})")

    # ── Start scraper process ─────────────────────────────────────────────────
    rag_tp_url = RAG_TRUSTPILOT_URL if INTENT_MODE == "rag" else None
    scraper_proc = multiprocessing.Process(
        target=scraper_process,
        args=(rag_tp_url,),
        name="ScraperProcess",
        daemon=True
    )
    scraper_proc.start()
    log.info(f"✅ Scraper process started (PID: {scraper_proc.pid})")

    # ── Run email listener — pass queue so it can trigger intent immediately ──
    try:
        run_idle_listener(intent_queue=intent_queue)
    except KeyboardInterrupt:
        log.info("\n🛑 Shutting down pipeline...")
        intent_proc.terminate()
        scraper_proc.terminate()
        intent_proc.join()
        scraper_proc.join()
        log.info("👋 All processes stopped. Bye!")
    except Exception as e:
        log.error(f"❌ Pipeline crashed: {e}")
        intent_proc.terminate()
        scraper_proc.terminate()
        raise


if __name__ == "__main__":
    multiprocessing.set_start_method("spawn", force=True)
    main()