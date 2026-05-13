import os
import re
import sys
import json
import time
import logging
import subprocess
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("prompt_generator.log", encoding="utf-8")
    ]
)
log = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────
MODEL_PRIMARY  = "llama-3.3-70b-versatile"
MODEL_FALLBACK = "gemma2-9b-it"
MAX_RETRIES    = 3
RETRY_BACKOFF  = 2
INTENT_FILE    = "Intent.py"

INDUSTRY_CATEGORIES = {
    "1": {
        "label": "Banking & Financial Services",
        "categories": ["fraud", "billing_error", "service_failure", "account_issue", "product_complaint", "general_inquiry", "unknown"],
        "priority_map": {
            "fraud": "critical", "billing_error": "high", "service_failure": "high",
            "account_issue": "medium", "product_complaint": "medium",
            "general_inquiry": "low", "unknown": "low"
        }
    },
    "2": {
        "label": "E-Commerce / Retail",
        "categories": ["delivery_issue", "return_refund", "product_quality", "payment_failure", "account_issue", "seller_dispute", "general_inquiry", "unknown"],
        "priority_map": {
            "delivery_issue": "high", "return_refund": "high", "product_quality": "medium",
            "payment_failure": "critical", "account_issue": "medium",
            "seller_dispute": "medium", "general_inquiry": "low", "unknown": "low"
        }
    },
    "3": {
        "label": "Telecom / Internet Services",
        "categories": ["network_outage", "billing_error", "service_failure", "device_issue", "contract_dispute", "account_issue", "general_inquiry", "unknown"],
        "priority_map": {
            "network_outage": "critical", "billing_error": "high", "service_failure": "high",
            "device_issue": "medium", "contract_dispute": "medium",
            "account_issue": "medium", "general_inquiry": "low", "unknown": "low"
        }
    },
    "4": {
        "label": "Insurance",
        "categories": ["claim_rejection", "premium_dispute", "policy_lapse", "agent_misconduct", "service_failure", "general_inquiry", "unknown"],
        "priority_map": {
            "claim_rejection": "critical", "premium_dispute": "high", "policy_lapse": "high",
            "agent_misconduct": "medium", "service_failure": "high",
            "general_inquiry": "low", "unknown": "low"
        }
    },
    "5": {
        "label": "Healthcare / MedTech",
        "categories": ["appointment_issue", "billing_error", "misdiagnosis", "data_privacy", "service_failure", "general_inquiry", "unknown"],
        "priority_map": {
            "appointment_issue": "high", "billing_error": "high", "misdiagnosis": "critical",
            "data_privacy": "critical", "service_failure": "high",
            "general_inquiry": "low", "unknown": "low"
        }
    },
    "6": {
        "label": "SaaS / Software",
        "categories": ["service_failure", "billing_error", "feature_request", "data_loss", "account_issue", "integration_issue", "general_inquiry", "unknown"],
        "priority_map": {
            "service_failure": "critical", "billing_error": "high", "feature_request": "low",
            "data_loss": "critical", "account_issue": "medium",
            "integration_issue": "high", "general_inquiry": "low", "unknown": "low"
        }
    },
    "7": {
        "label": "Travel & Hospitality",
        "categories": ["booking_issue", "refund_dispute", "service_failure", "cancellation", "baggage_issue", "accommodation_complaint", "general_inquiry", "unknown"],
        "priority_map": {
            "booking_issue": "high", "refund_dispute": "high", "service_failure": "high",
            "cancellation": "high", "baggage_issue": "medium",
            "accommodation_complaint": "medium", "general_inquiry": "low", "unknown": "low"
        }
    },
    "8": {
        "label": "EdTech / Online Learning",
        "categories": ["content_quality", "billing_error", "access_issue", "certificate_issue", "service_failure", "instructor_complaint", "general_inquiry", "unknown"],
        "priority_map": {
            "content_quality": "medium", "billing_error": "high", "access_issue": "high",
            "certificate_issue": "high", "service_failure": "high",
            "instructor_complaint": "medium", "general_inquiry": "low", "unknown": "low"
        }
    },
    "9": {
        "label": "Fintech / Payments",
        "categories": ["fraud", "payment_failure", "kyc_issue", "billing_error", "account_issue", "service_failure", "general_inquiry", "unknown"],
        "priority_map": {
            "fraud": "critical", "payment_failure": "critical", "kyc_issue": "high",
            "billing_error": "high", "account_issue": "medium",
            "service_failure": "high", "general_inquiry": "low", "unknown": "low"
        }
    },
    "10": {
        "label": "Other / Custom",
        "categories": ["service_failure", "billing_error", "account_issue", "product_complaint", "general_inquiry", "unknown"],
        "priority_map": {
            "service_failure": "high", "billing_error": "high", "account_issue": "medium",
            "product_complaint": "medium", "general_inquiry": "low", "unknown": "low"
        }
    },
}

# ── LLM Setup ─────────────────────────────────────────────────────────────────
def get_llm(groq_api_key: str):
    primary = ChatGroq(
        api_key=groq_api_key,
        model=MODEL_PRIMARY,
        temperature=0.2,
        max_tokens=4096,
        max_retries=2,
    )
    fallback = ChatGroq(
        api_key=groq_api_key,
        model=MODEL_FALLBACK,
        temperature=0.2,
        max_tokens=4096,
        max_retries=2,
    )
    return primary.with_fallbacks([fallback])

# ── Generator Prompt ──────────────────────────────────────────────────────────
GENERATOR_PROMPT = ChatPromptTemplate.from_template("""
You are a senior prompt engineering expert specializing in complaint classification systems.

Generate THREE production-ready LLM prompts tailored to this business domain.
These prompts plug directly into a LangChain multi-agent pipeline.

Business Details:
- Company Name   : {company_name}
- Industry       : {industry_label}
- Complaint Types: [{complaint_types}]
- Trustpilot URL : {trustpilot_url}

Priority Map:
{priority_map}

Return EXACTLY this JSON structure. No markdown. No explanation. Pure JSON only.

{{
  "classification_prompt": "<full prompt string>",
  "verification_prompt": "<full prompt string>",
  "tiebreaker_prompt": "<full prompt string>",
  "trustpilot_fetch_url": "{trustpilot_url}",
  "trustpilot_sql_snippet": "<full SQL SELECT string>"
}}

RULES:

1. CLASSIFICATION_PROMPT:
   - Open: "You are an expert complaint classification agent for {company_name}, a {industry_label} company."
   - List complaint types: [{complaint_types}]
   - ANTI-MANIPULATION rules:
       * DO NOT trust subject line for priority
       * Priority only from body text
       * Vague body under 20 words → priority=low, confidence < 0.5
       * Urgency subject + empty body → unknown, priority=low, confidence=0.1
   - Classification rules in strict priority order using priority map
   - Priority escalation: repeat_count > 2 bump one level, > 5 with 20+ word body → critical, legal keywords in body → critical
   - Output fields: complaint_type, confidence, priority, sentiment, summary, reasoning
   - Input variables (use single curly braces): complaint_id, channel, subject, text, repeat_count, has_attachment, timestamp, rule_hint
   - End: "Return ONLY a valid JSON object. No markdown. No explanation. No extra text."

2. VERIFICATION_PROMPT:
   - Role: "You are a senior complaint auditor at {company_name}."
   - Input variable: predicted_type (the primary agent's prediction)
   - Independently re-classifies the complaint
   - Domain-specific key distinctions
   - Anti-manipulation rules
   - Output fields: complaint_type, confidence, agree (bool), priority, sentiment, reasoning
   - Input variables: predicted_type, subject, text, repeat_count
   - End: "Return ONLY a valid JSON object. No markdown. No extra text."

3. TIEBREAKER_PROMPT:
   - Role: "You are the chief complaint analyst at {company_name}."
   - Shows both conflicting types and confidence scores
   - Makes final binding decision
   - Anti-manipulation rules
   - Output fields: complaint_type, confidence, priority, sentiment, reasoning
   - Input variables: type_1, conf_1, type_2, conf_2, subject, text
   - End: "Return ONLY valid JSON. No markdown. No extra text."

4. TRUSTPILOT SQL SNIPPET:
   - PostgreSQL SELECT query with comment: -- Trustpilot source: {trustpilot_url}
   - Selects from trustpilot_reviews r LEFT JOIN intent i ON r.complaint_id = i.complaint_id
   - WHERE r.source_url = '{trustpilot_url}' AND i.complaint_id IS NULL
   - Columns: r.complaint_id, r.subject, r.review_text, r.timestamp, r.repeat_count, r.channel, NULL as file_name, r.rating, r.platform
   - ORDER BY r.timestamp ASC
   - LIMIT 20

Make prompts deeply specific to {industry_label} with domain vocabulary and concrete edge-case rules.
Return ONLY the JSON object.
""")

# ── Utils ─────────────────────────────────────────────────────────────────────
def resolve_trustpilot_url(company_name: str) -> str:
    """Intelligently derives a Trustpilot URL from a company name."""
    # Clean name: remove special chars, lowercase, remove spaces
    clean_name = re.sub(r'[^a-zA-Z0-9]', '', company_name).lower()
    
    # Common domains/slugs heuristics
    if "amazon" in clean_name: return "https://www.trustpilot.com/review/amazon.com"
    if "hsbc" in clean_name:   return "https://www.trustpilot.com/review/www.hsbc.co.uk"
    if "barclays" in clean_name: return "https://www.trustpilot.com/review/barclays.co.uk"
    if "britishairways" in clean_name or "ba" == clean_name: return "https://www.trustpilot.com/review/www.britishairways.com"
    
    # Default fallback: try .com or .co.uk
    return f"https://www.trustpilot.com/review/{clean_name}.com"

# ── Collect User Input ────────────────────────────────────────────────────────
def collect_user_input() -> dict:
    print("\n" + "━" * 60)
    print("  ⚡  DOMAIN-AWARE PROMPT GENERATOR")
    print("━" * 60)
    print("  Intelligently automates setup from Company Name\n")

    while True:
        company_name = input("  🏢  Company Name: ").strip()
        if company_name:
            break
        print("  ⚠️   Company name cannot be empty.")

    print("\n  📂  Select your Industry:\n")
    industry_list = list(INDUSTRY_CATEGORIES.items())
    for key, val in industry_list:
        print(f"       {key:>2}.  {val['label']}")

    while True:
        choice = input("\n  Enter number (1-10): ").strip()
        if choice in INDUSTRY_CATEGORIES:
            industry = INDUSTRY_CATEGORIES[choice]
            break
        print("  ⚠️   Invalid choice. Enter a number between 1 and 10.")

    industry_label = industry["label"]
    categories     = list(industry["categories"])
    priority_map   = dict(industry["priority_map"])

    if choice == "10":
        custom_desc = input("\n  ✏️   Describe your domain briefly: ").strip()
        if custom_desc:
            industry_label = custom_desc

    print(f"\n  📋  Default categories for {industry_label} loaded.")
    # Show categories but don't force removal step if they want to keep all
    print(f"      [{', '.join([c.replace('_', ' ') for c in categories])}]")

    remove_input = input(
        "\n  Remove any? (Enter numbers separated by commas, or Enter to keep all): "
    ).strip()

    if remove_input:
        try:
            remove_idx = [int(x.strip()) - 1 for x in remove_input.split(",")]
            categories   = [c for i, c in enumerate(categories) if i not in remove_idx]
            priority_map = {k: v for k, v in priority_map.items() if k in categories}
            print(f"  ✅  Final Categories: {', '.join(categories)}")
        except ValueError:
            print("  ⚠️   Invalid input — keeping all categories.")

    # AUTO-RESOLUTION
    trustpilot_url = resolve_trustpilot_url(company_name)
    print(f"\n  🌐  Auto-resolved Trustpilot: {trustpilot_url}")
    
    confirm_url = input("      Is this correct? (Y/n or enter manual URL): ").strip()
    if confirm_url.lower() not in ["", "y", "yes"]:
        if "http" in confirm_url:
            trustpilot_url = confirm_url
        else:
            tp_slug = confirm_url if confirm_url else input("      Enter Trustpilot slug: ").strip()
            trustpilot_url = f"https://www.trustpilot.com/review/{tp_slug}"

    load_dotenv()
    groq_api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not groq_api_key:
        raise ValueError("GROQ_API_KEY not found in .env file or environment variables.")

    return {
        "company_name":   company_name,
        "industry_label": industry_label,
        "categories":     categories,
        "priority_map":   priority_map,
        "trustpilot_url": trustpilot_url,
        "groq_api_key":   groq_api_key,
    }

# ── Generate Prompts via LLM ──────────────────────────────────────────────────
def generate_prompts(config: dict) -> dict:
    log.info("🤖 Connecting to LLM...")
    llm   = get_llm(config["groq_api_key"])
    chain = GENERATOR_PROMPT | llm | JsonOutputParser()

    priority_map_str = "\n".join(
        f"  - {k}: {v}" for k, v in config["priority_map"].items()
    )

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            log.info(f"🔄 Attempt {attempt}/{MAX_RETRIES} — generating prompts...")
            result = chain.invoke({
                "company_name":    config["company_name"],
                "industry_label":  config["industry_label"],
                "complaint_types": ", ".join(config["categories"]),
                "trustpilot_url":  config["trustpilot_url"],
                "priority_map":    priority_map_str,
            })
            return result
        except Exception as e:
            last_error = e
            wait = RETRY_BACKOFF ** attempt
            log.warning(f"⚠️  Attempt {attempt} failed: {e}. Retrying in {wait}s...")
            time.sleep(wait)

    raise RuntimeError(f"Failed after {MAX_RETRIES} attempts: {last_error}")

# ── Save Domain Config ────────────────────────────────────────────────────────
def save_domain_config(result: dict, config: dict) -> str:
    """
    Saves the generated prompts and configuration into a JSON file,
    so that Intent.py can dynamically load them without text replacement.
    """
    domain_config = {
        "categories": config["categories"],
        "trustpilot_url": result.get("trustpilot_fetch_url", config["trustpilot_url"]),
        "classification_prompt": result.get("classification_prompt", ""),
        "verification_prompt": result.get("verification_prompt", ""),
        "tiebreaker_prompt": result.get("tiebreaker_prompt", ""),
        "trustpilot_sql_snippet": result.get("trustpilot_sql_snippet", "")
    }

    config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "generated_configs", "domain_config.json")
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(domain_config, f, indent=4)
        
    log.info(f"💾 Settings saved to {config_path}")
    return config_path

# ── Create Custom Intent File ─────────────────────────────────────────────────
def create_custom_intent_file(result: dict, config: dict) -> str:
    company_slug = config["company_name"].lower().replace(" ", "_")
    target_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), "generated_agents", f"{company_slug}_Intent.py")
    source_file = os.path.join(os.path.dirname(__file__), "Intent.py")

    with open(source_file, "r", encoding="utf-8") as f:
        content = f.read()

    categories = list(config["categories"])
    if "unknown" not in categories:
        categories.append("unknown")
    cat_set = set(categories)
    cat_set_str = "{\n        " + ",\n        ".join(f'"{c}"' for c in cat_set) + "\n    }"

    # Inject sys path to allow importing from agents/ at the very top of the file
    sys_path_injection = "import sys\nimport os\nsys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'agents'))\n\n"
    
    content = sys_path_injection + re.sub(
        r'DOMAIN_CONFIG_PATH\s*=\s*os\.path\.join.*?TRUSTPILOT_SQL_SNIPPET',
        f'DOMAIN_CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "generated_configs", "domain_config.json")\n\n'
        f'TRUSTPILOT_SQL_SNIPPET',
        content,
        flags=re.DOTALL
    )

    sql = result.get("trustpilot_sql_snippet", "").replace('"""', '\\"\\"\\"')
    content = re.sub(
        r'TRUSTPILOT_SQL_SNIPPET\s*=\s*domain_config\.get\("trustpilot_sql_snippet",\s*""\)',
        f'TRUSTPILOT_SQL_SNIPPET = """{sql}"""',
        content
    )

    content = re.sub(
        r'if domain_config and "categories" in domain_config:[\s\S]*?VALID_COMPLAINT_TYPES = \{[^}]+\}',
        f'VALID_COMPLAINT_TYPES = {cat_set_str}',
        content
    )

    for key, var_name in [
        ("classification_prompt", "_cls_tmpl"),
        ("verification_prompt", "_ver_tmpl"),
        ("tiebreaker_prompt", "_tie_tmpl"),
    ]:
        prompt_text = result.get(key, "").replace('"""', '\\"\\"\\"')
        content = re.sub(
            f'{var_name}\\s*=\\s*domain_config\\.get\\("{key}"\\)\\s*or\\s*\\"\\"\\"[\\s\\S]*?\\"\\"\\"',
            f'{var_name} = """\\n{prompt_text}\\n"""',
            content
        )

    content = re.sub(r'domain_config\s*=\s*\{\}', '', content)

    with open(target_file, "w", encoding="utf-8") as f:
        f.write(content)
        
    log.info(f"📄 Custom Intent file created: {target_file}")
    return target_file

# ── Run Full Pipeline ────────────────────────────────────────────────────────
def run_full_pipeline(intent_copy_path: str, config: dict):
    """
    Step 1: Run the Trustpilot scraper to fetch reviews into the DB.
    Step 2: Run the custom Intent agent to classify them.
    """
    python = sys.executable
    agents_dir = os.path.dirname(__file__)
    scraper_path = os.path.join(agents_dir, "..", "scraper", "trustpilot.py")

    print("\n" + "━" * 60)
    print("  🕸️   STEP 1 — Scraping Trustpilot Reviews...")
    print(f"  🌐  URL: {config['trustpilot_url']}")
    print("━" * 60 + "\n")

    scraper_result = subprocess.run(
        [python, scraper_path],
        cwd=os.path.abspath(os.path.join(agents_dir, "..")),
    )

    if scraper_result.returncode != 0:
        print("\n  ⚠️   Scraper exited with errors — check scraper_agent.log for details.")
    else:
        print("\n  ✅  Scraper finished successfully.")

    print("\n" + "━" * 60)
    print("  🤖  STEP 2 — Running Intent Classification Agent...")
    print("━" * 60 + "\n")

    intent_result = subprocess.run(
        [python, intent_copy_path],
        cwd=agents_dir,
    )

    if intent_result.returncode != 0:
        print("\n  ⚠️   Intent agent exited with errors — check intent_agent.log for details.")
    else:
        print("\n  ✅  Intent classification complete.")

    print("\n" + "━" * 60)
    print("  🏁  PIPELINE COMPLETE")
    print("━" * 60 + "\n")


# ── Display Summary ───────────────────────────────────────────────────────────
def display_summary(result: dict, config_path: str, elapsed: float):
    print("\n" + "━" * 60)
    print("  ✅  DOMAIN CONFIGURATION GENERATED")
    print("━" * 60)

    sections = [
        ("🔵 Classification Prompt", "classification_prompt"),
        ("🟡 Verification Prompt",   "verification_prompt"),
        ("🔴 Tiebreaker Prompt",     "tiebreaker_prompt"),
        ("🗄️  Trustpilot SQL",        "trustpilot_sql_snippet"),
    ]

    for label, key in sections:
        content = result.get(key, "(not generated)")
        preview = (content[:160].replace("\n", " ") + "...") if len(content) > 160 else content
        print(f"\n  {label}")
        print(f"  {'─' * 55}")
        print(f"  {preview}")

    print(f"\n  🌐  Trustpilot URL : {result.get('trustpilot_fetch_url', 'N/A')}")
    print(f"  📦  Config saved to: {config_path}")
    print(f"  ⏱️   Time taken     : {elapsed}s")
    print("━" * 60 + "\n")

# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    try:
        config = collect_user_input()

        print("\n" + "━" * 60)
        print("  🚀  Generating domain config — please wait...")
        print("━" * 60 + "\n")

        t0      = time.time()
        result  = generate_prompts(config)
        elapsed = round(time.time() - t0, 1)

        config_path = save_domain_config(result, config)
        intent_copy_path = create_custom_intent_file(result, config)

        # Save JSON snapshot for reference
        company_slug = config["company_name"].lower().replace(" ", "_")
        json_file    = os.path.join(os.path.dirname(os.path.dirname(__file__)), "generated_configs", f"{company_slug}_prompts_snapshot.json")
        with open(json_file, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        log.info(f"📋 JSON snapshot → {json_file}")

        display_summary(result, intent_copy_path, elapsed)

        # ── Run the full pipeline: scraper → intent agent ─────────────────────
        run_pipeline = input("\n  ▶️   Run full pipeline now? (scrape → classify) [Y/n]: ").strip().lower()
        if run_pipeline in ("", "y", "yes"):
            run_full_pipeline(intent_copy_path, config)
        else:
            print("  ℹ️   Skipped pipeline. Run the scraper and intent agent manually when ready.\n")

    except KeyboardInterrupt:
        print("\n\n  ⛔  Cancelled by user.\n")
    except Exception as e:
        log.error(f"❌ Fatal error: {e}")
        raise


if __name__ == "__main__":
    main()
