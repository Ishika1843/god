import os
import subprocess
import sys
import time

# ── List of companies to process ─────────────────────────────────────────────
COMPANIES = [
    {"name": "HSBC UK",           "slug": "www.hsbc.co.uk",         "agent": "hsbc_uk_Intent.py"},
    {"name": "Barclays",          "slug": "barclays.co.uk",          "agent": "barclays_Intent.py"},
    {"name": "Amazon",            "slug": "amazon.com",              "agent": "amazon_Intent.py"},
    {"name": "British Airways",   "slug": "www.britishairways.com", "agent": "british_airways_Intent.py"},
    {"name": "Combined Insurance", "slug": "combinedinsurance.com/ca-en", "agent": "combined_insurance_Intent.py"},
]

def run_step(command, description):
    print(f"\n🚀 {description}...")
    print(f"   Executing: {' '.join(command)}")
    try:
        # Run and wait for completion, stream output
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in process.stdout:
            print(f"   {line.strip()}")
        process.wait()
        if process.returncode == 0:
            print(f"✅ {description} complete.")
        else:
            print(f"❌ {description} failed with exit code {process.returncode}.")
    except Exception as e:
        print(f"❌ Error during {description}: {e}")

def main():
    python = sys.executable
    root_dir = os.path.dirname(os.path.abspath(__file__))
    scraper_path = os.path.join(root_dir, "scraper", "trustpilot.py")
    agents_dir = os.path.join(root_dir, "generated_agents")

    print("=" * 60)
    print("      A(i)PEX BATCH PIPELINE RUNNER")
    print("=" * 60)

    for company in COMPANIES:
        print(f"\n\n🏭 PROCESSING: {company['name']} ({company['slug']})")
        print("-" * 60)

        # 1. Update domain_config.json so the scraper knows which one to pick
        # Actually, let's just modify the scraper to accept a slug as an env var or argument.
        # But for now, let's stick to the simplest path: update the JSON file.
        import json
        config_path = os.path.join(root_dir, "generated_configs", "domain_config.json")
        try:
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump({"trustpilot_url": f"https://www.trustpilot.com/review/{company['slug']}"}, f, indent=4)
        except Exception as e:
            print(f"❌ Could not update domain_config.json: {e}")
            continue

        # 2. Run Scraper
        run_step([python, scraper_path], f"Scraping reviews for {company['name']}")

        # 3. Run Intent Agent
        agent_path = os.path.join(agents_dir, company["agent"])
        if os.path.exists(agent_path):
            run_step([python, agent_path], f"Classifying reviews for {company['name']}")
        else:
            print(f"⚠️ Agent file not found: {agent_path}")

    print("\n" + "=" * 60)
    print("🏁 ALL BATCH PROCESSING COMPLETE")
    print("=" * 60)

if __name__ == "__main__":
    main()
