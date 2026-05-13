import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from sqlalchemy import create_engine
import sys, os, json
from datetime import datetime, timedelta
from styles import CUSTOM_CSS, kpi_card_html, section_heading, pill, PLOTLY_LAYOUT, COLORS
from time import sleep
import time

# ── PIPELINE INTEGRATION ────────────────────────────────
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_root, "agents"))
try:
    import prompt_generator_agent
except ImportError:
    st.error("Error: Could not import prompt_generator_agent. Make sure the agents folder is in the python path.")
    st.stop()

# ── BUSINESS PROCESS MAPPING ────────────────────────────
BUSINESS_PROCESS_MAP = {
    "fraud":              "Services",
    "billing_error":      "Services",
    "service_failure":    "Services",
    "account_issue":      "Onboarding",
    "product_complaint":  "Sales Process",
    "general_inquiry":    "Sales Process",
    "unknown":            "Services",
}
BP_COLORS = {
    "Services":      "#00d4aa",
    "Onboarding":    "#7b9fff",
    "Sales Process": "#ffd166",
}

# ── PAGE CONFIG ─────────────────────────────────────────
st.set_page_config(page_title="A(i)pex Intelligence Dashboard", page_icon="⚡", layout="wide", initial_sidebar_state="expanded")
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

# ── DB CONNECTION ───────────────────────────────────────
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_root, "agents"))

@st.cache_resource
def get_engine():
    try:
        from config import POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_PORT
        return create_engine(f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}")
    except Exception:
        return None

@st.cache_data(ttl=60)
def load_data():
    engine = get_engine()
    if not engine:
        return pd.DataFrame(), pd.DataFrame()
    df_intent = pd.read_sql("SELECT * FROM intent", engine)
    if not df_intent.empty and "timestamp" in df_intent.columns:
        df_intent["timestamp"] = pd.to_datetime(df_intent["timestamp"], errors="coerce")
    try:
        df_reviews = pd.read_sql("SELECT * FROM trustpilot_reviews", engine)
        if not df_reviews.empty and "timestamp" in df_reviews.columns:
            df_reviews["timestamp"] = pd.to_datetime(df_reviews["timestamp"], errors="coerce")
    except Exception:
        df_reviews = pd.DataFrame()
    return df_intent, df_reviews

def load_companies(df_reviews=None):
    """Detect available companies from domain configs, generated agents, and DB."""
    companies = []
    
    # 1. Check generated configs
    cfg_path = os.path.join(_root, "generated_configs", "domain_config.json")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path) as f:
                cfg = json.load(f)
            url = cfg.get("trustpilot_url", "")
            if url:
                name = url.strip("/").split("/")[-1].replace("www.", "").split(".")[0].capitalize()
                companies.append(name)
        except Exception:
            pass
            
    # 2. Check generated agents
    agents_dir = os.path.join(_root, "generated_agents")
    if os.path.exists(agents_dir):
        for fn in os.listdir(agents_dir):
            if fn.endswith("_Intent.py"):
                slug = fn.replace("_Intent.py", "").replace("_", " ").title()
                if slug not in companies:
                    companies.append(slug)
                    
    # 3. Check Database dynamically
    if df_reviews is not None and not df_reviews.empty and "source_url" in df_reviews.columns:
        db_companies = df_reviews["source_url"].apply(
            lambda x: str(x).strip("/").split("/")[-1].replace("www.", "").split(".")[0].capitalize() if pd.notna(x) else None
        ).dropna().unique().tolist()
        for c in db_companies:
            if c not in companies:
                companies.append(c)

    if not companies:
        companies = ["All Companies"]
    
    # Always include an "All Companies" option
    if "All Companies" not in companies:
        companies.insert(0, "All Companies")
        
    return companies

# ── INDUSTRY CATEGORIES ─────────────────────────────────
# We pull these directly from the agent to keep them in sync
INDUSTRY_DATA = {}
INDUSTRY_PRIORITIES = {}
for k, v in prompt_generator_agent.INDUSTRY_CATEGORIES.items():
    INDUSTRY_DATA[v["label"]] = v["categories"]
    INDUSTRY_PRIORITIES[v["label"]] = v["priority_map"]

# ── SIDEBAR NAVIGATION ──────────────────────────────────
with st.sidebar:
    st.markdown(f"""<div style="text-align:center;padding-bottom:20px"><h1 style="color:white;font-size:1.8rem;margin:0">⚡ A(i)pex</h1><p style="color:#6b7a99;font-size:0.75rem">Intelligence System</p></div>""", unsafe_allow_html=True)
    page = st.radio("Navigation", ["Analytics Dashboard", "System Onboarding"], label_visibility="collapsed")
    st.markdown("---")

if page == "System Onboarding":
    st.markdown(section_heading("System Onboarding"), unsafe_allow_html=True)
    st.markdown("<p style='color:#6b7a99;margin-bottom:30px'>Intelligent company setup and AI agent generation.</p>", unsafe_allow_html=True)
    
    col1, col2 = st.columns([1, 1])
    
    with col1:
        st.markdown("<div style='background:var(--surface);padding:24px;border-radius:16px;border:1px solid var(--border)'>", unsafe_allow_html=True)
        company_name = st.text_input("🏢 Company Name", placeholder="e.g. HSBC UK")
        industry = st.selectbox("📂 Industry", options=list(INDUSTRY_DATA.keys()))
        
        # Auto-mapping logic
        default_cats = INDUSTRY_DATA.get(industry, [])
        selected_cats = st.multiselect("📋 Complaint Categories", options=default_cats, default=default_cats)
        
        # Auto-resolution of Trustpilot URL
        tp_url = ""
        if company_name:
            clean_name = "".join(filter(str.isalnum, company_name)).lower()
            if "amazon" in clean_name: slug = "amazon.com"
            elif "hsbc" in clean_name: slug = "www.hsbc.co.uk"
            elif "barclays" in clean_name: slug = "barclays.co.uk"
            elif "britishairways" in clean_name or clean_name == "ba": slug = "www.britishairways.com"
            else:
                slug = company_name.lower().replace(" ", "")
                if "." not in slug: slug += ".com"
            tp_url = f"https://www.trustpilot.com/review/{slug}"
            
        resolved_url = st.text_input("🌐 Trustpilot URL (Auto-resolved)", value=tp_url)
        st.markdown(f"<div style='font-size:0.75rem;color:#00d4aa;margin-top:-10px'>✓ System intelligently derived URL from '{company_name}'</div>", unsafe_allow_html=True)
        
        st.markdown("</div>", unsafe_allow_html=True)
        
    with col2:
        st.markdown("<div style='background:var(--surface);padding:24px;border-radius:16px;border:1px solid var(--border);height:100%'>", unsafe_allow_html=True)
        st.markdown("<div style='font-weight:600;margin-bottom:12px'>Onboarding Summary</div>", unsafe_allow_html=True)
        st.markdown(f"""
        <div style="font-size:0.9rem;color:#6b7a99;line-height:1.6">
            <b>Company:</b> {company_name if company_name else '---'}<br>
            <b>Industry:</b> {industry}<br>
            <b>Categories:</b> {len(selected_cats)} selected<br>
            <b>Data Source:</b> <span style="color:#7b9fff">{resolved_url if resolved_url else 'Pending...'}</span>
        </div>
        """, unsafe_allow_html=True)
        
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("🚀 Generate AI Agent & Start Pipeline", width="stretch"):
            if not company_name:
                st.error("Please enter a company name.")
            else:
                try:
                    from dotenv import load_dotenv
                    load_dotenv(os.path.join(_root, "agents", ".env"))
                    groq_api_key = os.environ.get("GROQ_API_KEY", "").strip()
                    if not groq_api_key:
                        st.error("GROQ_API_KEY not found in environment.")
                    else:
                        with st.status("Initializing pipeline...", expanded=True) as status:
                            st.write("🤖 Crafting domain-specific prompts...")
                            
                            # Build priority map for selected categories
                            base_pmap = INDUSTRY_PRIORITIES.get(industry, {})
                            final_pmap = {k: v for k, v in base_pmap.items() if k in selected_cats}
                            
                            config = {
                                "company_name": company_name,
                                "industry_label": industry,
                                "categories": selected_cats,
                                "priority_map": final_pmap,
                                "trustpilot_url": tp_url if tp_url else resolved_url,
                                "groq_api_key": groq_api_key
                            }
                            
                            # 1. Generate Prompts
                            result = prompt_generator_agent.generate_prompts(config)
                            
                            st.write("📄 Generating custom Intent Agent...")
                            # 2. Save configs
                            prompt_generator_agent.save_domain_config(result, config)
                            intent_copy_path = prompt_generator_agent.create_custom_intent_file(result, config)
                            
                            st.write("🕸️ Launching Trustpilot Scraper & Intent Agent...")
                            # 3. We run the pipeline synchronously so data is ready when we reload
                            prompt_generator_agent.run_full_pipeline(intent_copy_path, config)
                            
                            status.update(label="✅ Onboarding Complete! Data fetched.", state="complete")
                        
                        st.success(f"System is now monitoring {company_name}. Loading dashboard...")
                        # Rerun app to refresh state and show new data
                        time.sleep(2)
                        st.rerun()
                except Exception as e:
                    st.error(f"Failed to start pipeline: {str(e)}")
        st.markdown("</div>", unsafe_allow_html=True)

    st.stop() # Prevent the rest of the dashboard from loading if we're on onboarding

# ── MAIN DASHBOARD LOGIC ────────────────────────────────
# (Rest of the existing app.py code continues here...)

# ── AI INSIGHTS ─────────────────────────────────────────
def get_ai_insights(df, prev_df, reviews_df, prev_reviews, period_name):
    try:
        from config import GROQ_API_KEY
        if not GROQ_API_KEY:
            print("AI Insights Error: GROQ_API_KEY is not set.")
            return None
    except Exception as e:
        print("AI Insights Error (import config):", e)
        return None
        
    try:
        from langchain_groq import ChatGroq
        from langchain_core.prompts import ChatPromptTemplate
        from langchain_core.output_parsers import JsonOutputParser
    except ImportError as e:
        print("AI Insights Error (ImportError):", e)
        return None

    try:
        llm = ChatGroq(api_key=GROQ_API_KEY, model="llama-3.3-70b-versatile", temperature=0.1, max_tokens=4096)
        curr_count = len(df)
        prev_count = len(prev_df)
        count_change = ((curr_count - prev_count) / prev_count * 100) if prev_count > 0 else 0
        curr_rating = reviews_df["rating"].mean() if not reviews_df.empty and "rating" in reviews_df.columns else 0
        prev_rating = prev_reviews["rating"].mean() if not prev_reviews.empty and "rating" in prev_reviews.columns else 0
        top_cats = df["complaint_type"].value_counts().head(5).to_dict() if "complaint_type" in df.columns else {}
        top_chans = df["channel"].value_counts().to_dict() if "channel" in df.columns else {}
        samples = df["summary"].dropna().head(10).tolist() if "summary" in df.columns else []

        prompt_text = f"""You are an expert customer experience analyst. Analyze complaint data for '{period_name}'.
METRICS:
- Total Complaints: {curr_count} (Change: {count_change:+.1f}%)
- Avg Rating: {curr_rating:.2f} (Change: {curr_rating - prev_rating:+.2f})
- Top Categories: {top_cats}
- Channels: {top_chans}
- Samples: {samples[:5]}

Return JSON with:
- "executive_summary": 2-sentence summary
- "key_highlights": list of 5-7 insights (score changes, top issues, category %, WoW change, channel analysis, emerging clusters)
- "immediate_fixes": list of 2-3 urgent actions
- "operational_improvements": list of 2-3 workflow improvements
- "strategic_actions": list of 2-3 long-term actions
Return ONLY valid JSON."""

        # Escape curly braces for LangChain's ChatPromptTemplate
        safe_prompt = prompt_text.replace("{", "{{").replace("}", "}}")
        chain = ChatPromptTemplate.from_template(safe_prompt) | llm | JsonOutputParser()
        return chain.invoke({})
    except Exception as e:
        print("AI Insights Error (Generation):", e)
        return {"error": str(e)}

# ── LOAD DATA ───────────────────────────────────────────
df_raw, reviews_raw = load_data()

if df_raw.empty:
    st.markdown('<div class="page-title">A(i)pex <span>Intelligence</span></div>', unsafe_allow_html=True)
    st.warning("🚀 No data found. Please run the pipeline first: `python agents/prompt_generator_agent.py`")
    st.stop()

# ── DERIVE MAPPED BUSINESS PROCESS ─────────────────────
if not df_raw.empty and "complaint_type" in df_raw.columns:
    df_raw["mapped_business_process"] = df_raw["complaint_type"].str.lower().str.strip().map(BUSINESS_PROCESS_MAP).fillna("Services")

# ── SIDEBAR ─────────────────────────────────────────────
with st.sidebar:
    st.markdown("""
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">
        <div style="width:34px;height:34px;background:linear-gradient(135deg,#00d4aa,#00a882);border-radius:9px;display:grid;place-items:center;font-size:16px;box-shadow:0 0 16px rgba(0,212,170,0.3)">⚡</div>
        <div><div style="font-family:'DM Serif Display',serif;font-size:1.1rem">A(i)pex</div>
        <div style="font-size:0.62rem;color:#6b7a99;font-family:'DM Mono',monospace;letter-spacing:0.08em">Intelligence System</div></div>
    </div>""", unsafe_allow_html=True)
    st.markdown("---")

    companies = load_companies(reviews_raw)
    selected_company = st.selectbox("🏢 Company", companies)

    st.markdown('<div style="font-size:0.62rem;color:#6b7a99;font-family:\'DM Mono\',monospace;letter-spacing:0.1em;text-transform:uppercase;margin:12px 0 6px">TIME RANGE</div>', unsafe_allow_html=True)
    time_range = st.radio("Time Range", ["7 Days", "30 Days", "90 Days", "6 Months"], index=1, horizontal=True, label_visibility="collapsed")
    range_days = {"7 Days": 7, "30 Days": 30, "90 Days": 90, "6 Months": 180}[time_range]

    if "complaint_type" in df_raw.columns:
        types = ["All Types"] + sorted(df_raw["complaint_type"].dropna().unique().tolist())
        type_filter = st.selectbox("Complaint Type", types)
    else:
        type_filter = "All Types"

    if "channel" in df_raw.columns:
        channels = ["All Channels"] + sorted(df_raw["channel"].dropna().unique().tolist())
        channel_filter = st.selectbox("Channel", channels)
    else:
        channel_filter = "All Channels"

    if "priority" in df_raw.columns:
        priorities = ["All Priorities"] + ["critical", "high", "medium", "low"]
        priority_filter = st.selectbox("Priority", priorities)
    else:
        priority_filter = "All Priorities"

    if "mapped_business_process" in df_raw.columns:
        bp_options = ["All Processes"] + sorted(df_raw["mapped_business_process"].dropna().unique().tolist())
        bp_filter = st.selectbox("Business Process", bp_options)
    else:
        bp_filter = "All Processes"

# ── FILTER DATA ─────────────────────────────────────────
if selected_company != "All Companies":
    if not reviews_raw.empty and "source_url" in reviews_raw.columns:
        reviews_raw = reviews_raw[reviews_raw["source_url"].fillna("").str.contains(selected_company.lower(), case=False)].copy()
    if not df_raw.empty and "complaint_id" in df_raw.columns and "complaint_id" in reviews_raw.columns:
        df_raw = df_raw[df_raw["complaint_id"].isin(reviews_raw["complaint_id"])].copy()

end_date = datetime.now()
start_date = end_date - timedelta(days=range_days)
prev_start = start_date - timedelta(days=range_days)

df = df_raw[(df_raw["timestamp"] >= start_date) & (df_raw["timestamp"] <= end_date)].copy()
prev_df = df_raw[(df_raw["timestamp"] >= prev_start) & (df_raw["timestamp"] < start_date)].copy()
reviews_df = reviews_raw[(reviews_raw["timestamp"] >= start_date) & (reviews_raw["timestamp"] <= end_date)].copy() if not reviews_raw.empty and "timestamp" in reviews_raw.columns else pd.DataFrame()
prev_reviews = reviews_raw[(reviews_raw["timestamp"] >= prev_start) & (reviews_raw["timestamp"] < start_date)].copy() if not reviews_raw.empty and "timestamp" in reviews_raw.columns else pd.DataFrame()

if type_filter != "All Types" and "complaint_type" in df.columns:
    df = df[df["complaint_type"] == type_filter]
if channel_filter != "All Channels" and "channel" in df.columns:
    df = df[df["channel"] == channel_filter]
if priority_filter != "All Priorities" and "priority" in df.columns:
    df = df[df["priority"] == priority_filter]
if bp_filter != "All Processes" and "mapped_business_process" in df.columns:
    df = df[df["mapped_business_process"] == bp_filter]

# Sidebar stat
with st.sidebar:
    st.markdown(f"""
    <div class="sb-stat">
        <div class="sb-stat-val">{len(df):,}</div>
        <div class="sb-stat-label">Complaints in view</div>
        <div style="font-size:0.65rem;color:#6b7a99;margin-top:8px;display:flex;align-items:center;gap:5px">
            <div class="live-dot"></div> Live
        </div>
    </div>""", unsafe_allow_html=True)

# ── TOPBAR ──────────────────────────────────────────────
c1, c2 = st.columns([3, 1])
with c1:
    st.markdown(f'<div class="page-title">A(i)pex <span>Intelligence</span></div>', unsafe_allow_html=True)
    st.markdown(f'<div class="page-sub">{start_date.strftime("%d %b %Y")} – {end_date.strftime("%d %b %Y")} · {selected_company}</div>', unsafe_allow_html=True)
with c2:
    st.markdown('<div style="text-align:right;padding-top:8px"><div class="live-badge"><div class="live-dot"></div>&nbsp;Live Dashboard</div></div>', unsafe_allow_html=True)

# ── EXECUTIVE SUMMARY (top of dashboard) ───────────────
st.markdown(section_heading("Executive Summary"), unsafe_allow_html=True)

exec_period = st.radio("Period", ["Last 7 Days", "Last 30 Days"], horizontal=True, label_visibility="collapsed", key="exec_period")

with st.spinner("🤖 Generating AI insights..."):
    insights = get_ai_insights(df, prev_df, reviews_df, prev_reviews, exec_period)

st.markdown("""
<div class="exec-panel">
  <div class="exec-head">
    <div class="exec-title">AI-Generated <em>Executive Summary</em></div>
    <div class="exec-sub">Auto-generated insights from complaint &amp; review data</div>
  </div>
  <div style="padding:18px 28px 0;border-bottom:1px solid rgba(255,255,255,0.06);margin-bottom:4px">
    <div style="background:linear-gradient(135deg,rgba(0,212,170,0.08),rgba(123,159,255,0.06),rgba(255,209,102,0.05));border:1px solid rgba(0,212,170,0.15);border-radius:12px;padding:16px 20px;margin-bottom:18px">
      <div style="font-family:'DM Mono',monospace;font-size:0.56rem;letter-spacing:0.18em;text-transform:uppercase;color:#00d4aa;margin-bottom:8px">Context &amp; Purpose</div>
      <div style="font-size:0.83rem;color:#c5cfe8;line-height:1.75">
        This dashboard enhances complaint analysis by reclassifying default complaint categories into three key customer lifecycle stages —
        <strong style="color:#ffd166">Sales Process</strong>, <strong style="color:#7b9fff">Onboarding</strong>, and <strong style="color:#00d4aa">Services</strong>.
        The purpose is to move beyond identifying <em>what</em> the complaint is and instead highlight <em>where</em> in the business process the issue originated —
        enabling clearer ownership, faster root-cause identification, and more actionable insights for stakeholders.
        Leadership can quickly determine whether issues arise from mis-selling during sales, friction during onboarding, or gaps in ongoing service delivery.
      </div>
    </div>
  </div>
""", unsafe_allow_html=True)

if insights and "key_highlights" in insights:
    hl_html = ""
    icons = ["⭐", "🔴", "📊", "📈", "💬", "🔍", "📉"]
    for i, h in enumerate(insights.get("key_highlights", [])):
        ico = icons[i % len(icons)]
        hl_html += f'<div class="hl-item"><div class="hl-ico">{ico}</div><div class="hl-text">{h}</div></div>'

    act_html = ""
    n = 1
    for fix in insights.get("immediate_fixes", []):
        act_html += f'<div class="act-item"><div class="act-num">{n}</div><div><div class="act-label">Immediate Fix</div><div class="act-text">{fix}</div></div></div>'
        n += 1
    for op in insights.get("operational_improvements", []):
        act_html += f'<div class="act-item"><div class="act-num">{n}</div><div><div class="act-label">Operational Improvement</div><div class="act-text">{op}</div></div></div>'
        n += 1
    for s in insights.get("strategic_actions", []):
        act_html += f'<div class="act-item"><div class="act-num">{n}</div><div><div class="act-label">Strategic Action</div><div class="act-text">{s}</div></div></div>'
        n += 1

    summary_text = insights.get("executive_summary", "")
    st.markdown(f"""
    <div class="exec-body" style="display:grid;grid-template-columns:1fr 1fr;gap:28px">
        <div>
            <div style="font-family:'DM Mono',monospace;font-size:0.6rem;letter-spacing:0.14em;text-transform:uppercase;color:#6b7a99;margin-bottom:12px">Key Highlights</div>
            <div style="font-size:0.84rem;color:#e8edf5;margin-bottom:16px;line-height:1.6">{summary_text}</div>
            {hl_html}
        </div>
        <div>
            <div style="font-family:'DM Mono',monospace;font-size:0.6rem;letter-spacing:0.14em;text-transform:uppercase;color:#6b7a99;margin-bottom:12px">Recommended Actions</div>
            {act_html}
        </div>
    </div>""", unsafe_allow_html=True)
else:
    error_msg = insights.get("error", "AI insights could not be generated. Check GROQ_API_KEY in your .env file.") if isinstance(insights, dict) else "AI insights could not be generated. Check GROQ_API_KEY in your .env file."
    st.markdown(f'<div class="exec-body"><div style="color:#ff4d4f;font-size:0.84rem;padding:20px">⚠️ {error_msg}</div></div>', unsafe_allow_html=True)

st.markdown('</div>', unsafe_allow_html=True)

# ── KPI ROW ─────────────────────────────────────────────
total = len(df)
prev_total = len(prev_df)
pct_change = round((total - prev_total) / prev_total * 100) if prev_total > 0 else 0
critical_count = len(df[df["priority"] == "critical"]) if "priority" in df.columns else 0
fraud_count = len(df[df["complaint_type"] == "fraud"]) if "complaint_type" in df.columns else 0
avg_score = reviews_df["rating"].mean() if not reviews_df.empty and "rating" in reviews_df.columns else 0
prev_score = prev_reviews["rating"].mean() if not prev_reviews.empty and "rating" in prev_reviews.columns else 0
review_count = len(df[df["confidence"] < 0.6]) if "confidence" in df.columns else 0
agreement_rate = round(
    df[df["verifier_agreed"] == True].shape[0] / df[df["verified"] == True].shape[0] * 100
) if "verified" in df.columns and df[df["verified"] == True].shape[0] > 0 else 0

pct_cls = "delta-up" if pct_change > 0 else "delta-down"
pct_arrow = "▲" if pct_change > 0 else "▼"
score_delta = avg_score - prev_score

k1, k2, k3, k4, k5, k6 = st.columns(6)
with k1:
    st.markdown(kpi_card_html("Total Complaints", f"{total:,}", f'<span class="{pct_cls}">{pct_arrow} {abs(pct_change)}%</span> vs prev period', "total"), unsafe_allow_html=True)
with k2:
    st.markdown(kpi_card_html("Critical", str(critical_count), f'<span class="{"delta-up" if critical_count > 5 else "delta-down"}">{"▲" if critical_count > 5 else "▼"} from last period</span>', "critical"), unsafe_allow_html=True)
with k3:
    st.markdown(kpi_card_html("Fraud Cases", str(fraud_count), f'<span class="{"delta-up" if fraud_count > 3 else "delta-down"}">trend this period</span>', "fraud"), unsafe_allow_html=True)
with k4:
    stars_html = "".join([f'<span class="star{"" if i < round(avg_score) else " empty"}">★</span>' for i in range(5)])
    st.markdown(kpi_card_html("Avg Review Score", f"{avg_score:.1f}", f'{stars_html} <span class="{"delta-up" if score_delta < 0 else "delta-down"}">{score_delta:+.2f}</span>', "score"), unsafe_allow_html=True)
with k5:
    st.markdown(kpi_card_html("Needs Review", str(review_count), '<span style="color:#7b9fff">⚑ Flagged for audit</span>', "review"), unsafe_allow_html=True)
with k6:
    agree_cls = "delta-down" if agreement_rate < 70 else "delta-up"
    st.markdown(kpi_card_html("Verifier Agreement", f"{agreement_rate}%", f'<span class="{agree_cls}">{"✓ Strong" if agreement_rate >= 80 else ("⚠ Review needed" if agreement_rate >= 60 else "✗ AI confused")}</span>', "review"), unsafe_allow_html=True)

# ── VOLUME CHART ────────────────────────────────────────
st.markdown(section_heading("Complaint Volume"), unsafe_allow_html=True)

if not df.empty and "timestamp" in df.columns:
    agg = st.radio("Aggregation", ["Weekly", "Monthly"], horizontal=True, label_visibility="collapsed", key="vol_agg")
    df_vol = df.copy()
    if agg == "Weekly":
        df_vol["period"] = df_vol["timestamp"].dt.to_period("W").apply(lambda r: r.start_time)
    else:
        df_vol["period"] = df_vol["timestamp"].dt.to_period("M").apply(lambda r: r.start_time)
    vol = df_vol.groupby("period").size().reset_index(name="Complaints")
    fig_vol = px.area(vol, x="period", y="Complaints", color_discrete_sequence=[COLORS["accent"]])
    fig_vol.update_traces(line=dict(width=2.5), fillcolor="rgba(0,212,170,0.07)")
    fig_vol.update_layout(**PLOTLY_LAYOUT, title=f"Total Complaint Volume — {agg}")
    st.plotly_chart(fig_vol, width="stretch", key="vol_chart")

# ── TREND CHARTS ────────────────────────────────────────
st.markdown(section_heading("Complaint Trends"), unsafe_allow_html=True)

t1, t2 = st.columns(2)
with t1:
    if not df.empty and "complaint_type" in df.columns:
        df_tt = df.copy()
        df_tt["date"] = df_tt["timestamp"].dt.date
        type_trend = df_tt.groupby(["date", "complaint_type"]).size().reset_index(name="count")
        fig_type = px.line(type_trend, x="date", y="count", color="complaint_type", color_discrete_sequence=COLORS["type_palette"], line_shape="spline")
        fig_type.update_layout(**PLOTLY_LAYOUT, title="Trend by Complaint Type")
        st.plotly_chart(fig_type, width="stretch", key="type_chart")

with t2:
    if not df.empty and "channel" in df.columns:
        df_ct = df.copy()
        df_ct["date"] = df_ct["timestamp"].dt.date
        chan_trend = df_ct.groupby(["date", "channel"]).size().reset_index(name="count")
        fig_chan = px.bar(chan_trend, x="date", y="count", color="channel", color_discrete_sequence=[COLORS["accent"], COLORS["accent4"], COLORS["accent3"], COLORS["accent2"], "#a29bfe"], barmode="stack")
        fig_chan.update_layout(**PLOTLY_LAYOUT, title="Trend by Channel")
        st.plotly_chart(fig_chan, width="stretch", key="chan_chart")

t3, t4 = st.columns([2, 1])
with t3:
    if not df.empty and "priority" in df.columns:
        df_pt = df.copy()
        df_pt["date"] = df_pt["timestamp"].dt.date
        pri_trend = df_pt.groupby(["date", "priority"]).size().reset_index(name="count")
        fig_pri = px.line(pri_trend, x="date", y="count", color="priority", color_discrete_map=COLORS["priority_map"], line_shape="spline")
        fig_pri.update_layout(**PLOTLY_LAYOUT, title="Trend by Priority")
        st.plotly_chart(fig_pri, width="stretch", key="pri_chart")

with t4:
    if not df.empty and "complaint_type" in df.columns:
        type_dist = df["complaint_type"].value_counts().reset_index()
        type_dist.columns = ["Type", "Count"]
        fig_donut = px.pie(type_dist, values="Count", names="Type", hole=0.68, color_discrete_sequence=COLORS["type_palette"])
        fig_donut.update_layout(**PLOTLY_LAYOUT, title="% Distribution by Category")
        st.plotly_chart(fig_donut, width="stretch", key="donut_chart")

# ── MAPPED BUSINESS PROCESS ─────────────────────────────
st.markdown(section_heading("Mapped Business Process"), unsafe_allow_html=True)
st.markdown("""
<div style="background:linear-gradient(135deg,rgba(0,212,170,0.07),rgba(123,159,255,0.07));border:1px solid rgba(0,212,170,0.18);border-radius:12px;padding:16px 22px;margin-bottom:20px;font-size:0.84rem;color:#c5cfe8;line-height:1.65">
    <strong style="color:#00d4aa">📌 Business Process Lens:</strong>&nbsp;
    This view reclassifies complaints into three customer lifecycle stages — <strong style="color:#00d4aa">Services</strong>, <strong style="color:#7b9fff">Onboarding</strong>, and <strong style="color:#ffd166">Sales Process</strong> — to highlight <em>where</em> in the business issues originate, enabling faster root-cause identification and clearer ownership across teams.
</div>
""", unsafe_allow_html=True)

bp1, bp2 = st.columns([1, 1])
with bp1:
    if not df.empty and "mapped_business_process" in df.columns:
        bp_dist = df["mapped_business_process"].value_counts().reset_index()
        bp_dist.columns = ["Process", "Count"]
        bp_pct = bp_dist.copy()
        bp_pct["Pct"] = (bp_pct["Count"] / bp_pct["Count"].sum() * 100).round(1)
        fig_bp_pie = px.pie(
            bp_dist, values="Count", names="Process", hole=0.62,
            color="Process",
            color_discrete_map=BP_COLORS,
        )
        fig_bp_pie.update_traces(textinfo="percent+label", pull=[0.04]*len(bp_dist))
        fig_bp_pie.update_layout(**PLOTLY_LAYOUT, title="% Distribution by Business Process")
        st.plotly_chart(fig_bp_pie, width="stretch", key="bp_pie_chart")

with bp2:
    if not df.empty and "mapped_business_process" in df.columns and "timestamp" in df.columns:
        df_bpt = df.copy()
        df_bpt["date"] = df_bpt["timestamp"].dt.date
        bp_trend = df_bpt.groupby(["date", "mapped_business_process"]).size().reset_index(name="count")
        fig_bp_trend = px.line(
            bp_trend, x="date", y="count", color="mapped_business_process",
            color_discrete_map=BP_COLORS, line_shape="spline",
            labels={"mapped_business_process": "Business Process", "count": "Complaints", "date": "Date"},
        )
        fig_bp_trend.update_layout(**PLOTLY_LAYOUT, title="Trend by Business Process")
        st.plotly_chart(fig_bp_trend, width="stretch", key="bp_trend_chart")

# KPI cards per business process
if not df.empty and "mapped_business_process" in df.columns:
    bp_counts = df["mapped_business_process"].value_counts().to_dict()
    bp_cols = st.columns(len(BP_COLORS))
    for idx, (proc, color) in enumerate(BP_COLORS.items()):
        count = bp_counts.get(proc, 0)
        pct = round(count / len(df) * 100) if len(df) > 0 else 0
        bp_cols[idx].markdown(f"""
        <div style="background:var(--surface);border:1px solid {color}33;border-radius:14px;padding:18px 22px;text-align:center">
            <div style="font-family:'DM Mono',monospace;font-size:0.6rem;letter-spacing:0.12em;text-transform:uppercase;color:{color};margin-bottom:8px">{proc}</div>
            <div style="font-size:2rem;font-weight:700;color:{color};line-height:1">{count:,}</div>
            <div style="font-size:0.75rem;color:#6b7a99;margin-top:4px">{pct}% of total</div>
        </div>""", unsafe_allow_html=True)

# ── CUSTOMER SCORE & SENTIMENT ──────────────────────────
st.markdown(section_heading("Customer Score & Sentiment"), unsafe_allow_html=True)

s1, s2 = st.columns(2)
with s1:
    if not reviews_df.empty and "rating" in reviews_df.columns:
        rev = reviews_df.copy()
        rev["date"] = rev["timestamp"].dt.date
        rating_trend = rev.groupby("date")["rating"].mean().reset_index()
        fig_rate = px.line(rating_trend, x="date", y="rating", markers=True, color_discrete_sequence=[COLORS["accent3"]])
        fig_rate.update_layout(**PLOTLY_LAYOUT, title="Avg Customer Score Trend")
        fig_rate.update_yaxes(range=[1, 5], gridcolor="rgba(35,44,59,0.55)")
        st.plotly_chart(fig_rate, width="stretch", key="rate_chart")
    else:
        st.info("No rating data available for this period.")

with s2:
    if not df.empty and "sentiment" in df.columns:
        sent_dist = df["sentiment"].value_counts().reset_index()
        sent_dist.columns = ["Sentiment", "Count"]
        sent_colors = {"angry": COLORS["critical"], "frustrated": COLORS["high"], "neutral": COLORS["accent4"], "satisfied": COLORS["low"]}
        fig_sent = px.pie(sent_dist, values="Count", names="Sentiment", hole=0.5, color="Sentiment", color_discrete_map=sent_colors)
        fig_sent.update_layout(**PLOTLY_LAYOUT, title="Sentiment Distribution")
        st.plotly_chart(fig_sent, width="stretch", key="sent_chart")



# ── COMPLAINTS TABLE ────────────────────────────────────
st.markdown(section_heading("Recent Complaints"), unsafe_allow_html=True)

if not df.empty:
    priority_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    tbl = df.copy()
    if "priority" in tbl.columns:
        tbl["_sort"] = tbl["priority"].map(priority_order).fillna(4)
        tbl = tbl.sort_values("_sort").head(15)

    rows_html = ""
    for _, r in tbl.iterrows():
        ctype = str(r.get("complaint_type", ""))
        bp = str(r.get("mapped_business_process", BUSINESS_PROCESS_MAP.get(ctype.lower().strip(), "Services")))
        bp_color = BP_COLORS.get(bp, "#6b7a99")
        pri = str(r.get("priority", ""))
        sent = str(r.get("sentiment", ""))
        conf = float(r.get("confidence", 0))
        conf_pct = round(conf * 100)
        conf_color = COLORS["low"] if conf_pct > 75 else (COLORS["accent3"] if conf_pct > 55 else COLORS["critical"])
        path = str(r.get("classification_path", "")).replace("_", " ")
        ts = r.get("timestamp")
        ts_str = ts.strftime("%d %b, %H:%M") if pd.notna(ts) else ""
        sent_emoji = {"angry": "😡", "frustrated": "😤", "neutral": "😐", "satisfied": "😊"}.get(sent, "")

        rows_html += f"""<tr>
            <td style="font-family:'DM Mono',monospace;font-size:0.72rem;color:#6b7a99">{r.get('complaint_id','')}</td>
            <td>{pill(ctype.replace('_',' '), 'type')}</td>
            <td><span style="background:{bp_color}22;color:{bp_color};border:1px solid {bp_color}55;border-radius:6px;padding:2px 9px;font-size:0.72rem;font-weight:600">{bp}</span></td>
            <td>{r.get('channel','')}</td>
            <td>{pill(pri, pri)}</td>
            <td>{pill(f'{sent_emoji} {sent}', 'sent')}</td>
            <td><div class="conf-wrap"><div class="conf-bar"><div class="conf-fill" style="width:{conf_pct}%;background:{conf_color}"></div></div><span style="font-family:'DM Mono',monospace;font-size:0.72rem;color:#6b7a99">{conf_pct}%</span></div></td>
            <td style="font-family:'DM Mono',monospace;font-size:0.7rem;color:#6b7a99">{path}</td>
            <td style="font-family:'DM Mono',monospace;font-size:0.72rem;color:#6b7a99">{ts_str}</td>
        </tr>"""

    st.markdown(f"""
    <div style="background:var(--surface);border:1px solid var(--border);border-radius:16px;overflow:hidden">
        <div style="padding:16px 22px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center">
            <div style="font-size:0.9rem;font-weight:600;color:var(--text)">Latest Processed Records</div>
            <div style="font-family:'DM Mono',monospace;font-size:0.72rem;color:#6b7a99">Showing top 15 · sorted by priority</div>
        </div>
        <table class="styled-table">
            <thead><tr><th>ID</th><th>Complaint Type</th><th>Business Process</th><th>Channel</th><th>Priority</th><th>Sentiment</th><th>Confidence</th><th>Classification Path</th><th>Timestamp</th></tr></thead>
            <tbody>{rows_html}</tbody>
        </table>
    </div>""", unsafe_allow_html=True)

    # CSV Download
    csv_data = tbl[[c for c in ["complaint_id","complaint_type","mapped_business_process","channel","priority","sentiment","confidence","classification_path","timestamp"] if c in tbl.columns]].copy()
    st.download_button(
        label="⬇ Download as CSV",
        data=csv_data.to_csv(index=False).encode("utf-8"),
        file_name=f"complaints_{selected_company}_{time_range.replace(' ','_')}.csv",
        mime="text/csv",
        key="dl_complaints"
    )

# ── AI PIPELINE INTELLIGENCE ─────────────────────────────
st.markdown(section_heading("AI Pipeline Intelligence"), unsafe_allow_html=True)

pi1, pi2 = st.columns(2)

# ─ Classification Path Breakdown
with pi1:
    if not df.empty and "classification_path" in df.columns:
        path_counts = df["classification_path"].value_counts().reset_index()
        path_counts.columns = ["Path", "Count"]
        path_counts["Pct"] = (path_counts["Count"] / path_counts["Count"].sum() * 100).round(1)
        PATH_COLORS = {
            "llm_verified": "#00d4aa", "llm_only": "#7b9fff",
            "tiebreaker": "#ffd166", "tiebreaker_failed": "#ff6b6b",
            "unverified": "#fd79a8", "failed": "#ff4d4f"
        }
        fig_path = px.bar(
            path_counts, x="Pct", y="Path", orientation="h",
            color="Path", color_discrete_map=PATH_COLORS,
            text=path_counts.apply(lambda r: f"{r['Pct']}% ({r['Count']})", axis=1),
            labels={"Pct": "% of Complaints", "Path": "Classification Path"}
        )
        fig_path.update_traces(textposition="outside")
        fig_path.update_layout(**PLOTLY_LAYOUT, title="Classification Path Breakdown", showlegend=False)
        st.plotly_chart(fig_path, width="stretch", key="path_chart")

# ─ AI Confidence Distribution
with pi2:
    if not df.empty and "confidence" in df.columns:
        fig_conf = px.histogram(
            df, x="confidence", nbins=20,
            color_discrete_sequence=[COLORS["accent"]],
            labels={"confidence": "AI Confidence Score", "count": "# Complaints"}
        )
        fig_conf.update_layout(**PLOTLY_LAYOUT, title="AI Confidence Distribution")
        fig_conf.add_vline(x=0.6, line_dash="dash", line_color=COLORS["critical"],
                           annotation_text="Review threshold (0.6)", annotation_position="top right")
        fig_conf.add_vline(x=0.5, line_dash="dot", line_color=COLORS["high"],
                           annotation_text="Low confidence (0.5)", annotation_position="bottom right")
        st.plotly_chart(fig_conf, width="stretch", key="conf_hist")

pi3, pi4 = st.columns(2)

# ─ Period-over-Period Comparison Table
with pi3:
    if not df.empty and not prev_df.empty and "complaint_type" in df.columns:
        curr_cat = df["complaint_type"].value_counts().rename("Current")
        prev_cat = prev_df["complaint_type"].value_counts().rename("Previous")
        pop_df = pd.concat([curr_cat, prev_cat], axis=1).fillna(0).astype(int)
        pop_df["Change"] = pop_df["Current"] - pop_df["Previous"]
        pop_df["Change %"] = pop_df.apply(
            lambda r: f"+{round(r['Change']/r['Previous']*100)}%" if r["Previous"] > 0 else "NEW", axis=1
        )
        pop_df = pop_df.sort_values("Current", ascending=False).reset_index()
        pop_df.columns = ["Category", "Current Period", "Prev Period", "Change", "Change %"]
        st.markdown("<div style='font-family:\"DM Mono\",monospace;font-size:0.6rem;letter-spacing:0.12em;text-transform:uppercase;color:#6b7a99;margin-bottom:8px'>Period-over-Period by Category</div>", unsafe_allow_html=True)
        rows_pop = ""
        for _, r in pop_df.iterrows():
            chg = r["Change"]
            chg_color = COLORS["critical"] if chg > 0 else COLORS["low"]
            chg_arrow = "▲" if chg > 0 else "▼"
            rows_pop += f"""<tr>
                <td>{pill(str(r['Category']).replace('_',' '), 'type')}</td>
                <td style='text-align:center;font-weight:700'>{r['Current Period']}</td>
                <td style='text-align:center;color:#6b7a99'>{r['Prev Period']}</td>
                <td style='text-align:center;color:{chg_color};font-weight:700'>{chg_arrow} {abs(chg)}</td>
                <td style='text-align:center;color:{chg_color}'>{r['Change %']}</td>
            </tr>"""
        st.markdown(f"""
        <div style='background:var(--surface);border:1px solid var(--border);border-radius:14px;overflow:hidden'>
            <table class='styled-table'>
                <thead><tr><th>Category</th><th style='text-align:center'>Current</th><th style='text-align:center'>Previous</th><th style='text-align:center'>Change</th><th style='text-align:center'>%</th></tr></thead>
                <tbody>{rows_pop}</tbody>
            </table>
        </div>""", unsafe_allow_html=True)

# ─ Repeat Complainants
with pi4:
    if not df.empty and "repeat_count" in df.columns:
        repeat_bins = pd.cut(df["repeat_count"], bins=[0,1,2,5,100], labels=["1 (First-time)","2 (Repeat)","3-5 (Frequent)","6+ (Chronic)"])
        repeat_dist = repeat_bins.value_counts().sort_index().reset_index()
        repeat_dist.columns = ["Segment", "Count"]
        rep_colors = [COLORS["low"], COLORS["accent3"], COLORS["high"], COLORS["critical"]]
        fig_rep = px.bar(
            repeat_dist, x="Segment", y="Count",
            color="Segment", color_discrete_sequence=rep_colors,
            text="Count"
        )
        fig_rep.update_traces(textposition="outside")
        fig_rep.update_layout(**PLOTLY_LAYOUT, title="Repeat Complainant Segmentation", showlegend=False)
        st.plotly_chart(fig_rep, width="stretch", key="repeat_chart")

# ─ Needs-Review Queue
st.markdown("<br>", unsafe_allow_html=True)
st.markdown("<div style='font-family:\"DM Mono\",monospace;font-size:0.6rem;letter-spacing:0.12em;text-transform:uppercase;color:#ff6b6b;margin-bottom:8px'>⚑ Needs Review Queue — Flagged for Human Audit</div>", unsafe_allow_html=True)
if not df.empty and "needs_review" in df.columns:
    review_queue = df[df["needs_review"] == True].copy()
    if review_queue.empty:
        st.success("✅ No complaints currently flagged for review.")
    else:
        review_queue = review_queue.sort_values("confidence").head(20)
        rq_cols = [c for c in ["complaint_id","complaint_type","mapped_business_process","priority","confidence","classification_path","needs_review","timestamp"] if c in review_queue.columns]
        st.dataframe(
            review_queue[rq_cols].style.map(
                lambda v: "color: #ff4d4f; font-weight: bold" if v == "critical" else "",
                subset=["priority"] if "priority" in rq_cols else []
            ),
            width="stretch", key="review_queue_df"
        )
        st.download_button(
            label="⬇ Download Review Queue",
            data=review_queue[rq_cols].to_csv(index=False).encode("utf-8"),
            file_name="needs_review_queue.csv",
            mime="text/csv",
            key="dl_review_queue"
        )

# ── SQL EXPLORER ────────────────────────────────────────
st.markdown("<br><br>", unsafe_allow_html=True)
st.markdown(section_heading("Database Terminal"), unsafe_allow_html=True)
st.markdown('<div style="font-size:0.85rem;color:#6b7a99;margin-bottom:12px">Execute raw SQL queries against the <b>ccms</b> database.</div>', unsafe_allow_html=True)

sql_suggestions = {
    "Tables": "SELECT table_name FROM information_schema.tables WHERE table_schema='public';",
    "Recent Intents": "SELECT complaint_id, complaint_type, priority, confidence FROM intent ORDER BY created_at DESC LIMIT 10;",
    "Count by Source": "SELECT source_url, COUNT(*) as count FROM trustpilot_reviews GROUP BY source_url;",
    "Worst Reviews": "SELECT subject, rating, source_url FROM trustpilot_reviews ORDER BY rating ASC LIMIT 5;",
}

cols = st.columns(len(sql_suggestions))
for idx, (label, query) in enumerate(sql_suggestions.items()):
    if cols[idx].button(label, key=f"sql_btn_{idx}", help=query, width="stretch"):
        st.session_state.sql_query = query

default_query = "SELECT * FROM intent LIMIT 5;"
if "sql_query" not in st.session_state:
    st.session_state.sql_query = default_query

sql_input = st.text_area("SQL Query", value=st.session_state.sql_query, height=100, label_visibility="collapsed")

if st.button("▶ Run Query", type="primary", width="stretch"):
    engine = get_engine()
    if engine:
        try:
            with st.spinner("Executing query..."):
                sql_df = pd.read_sql(sql_input, engine)
                if sql_df.empty:
                    st.info("Query executed successfully but returned 0 rows.")
                else:
                    st.dataframe(sql_df, width="stretch")
        except Exception as e:
            st.error(f"SQL Error: {str(e)}")
    else:
        st.error("Database connection not available.")

st.markdown("<br><br>", unsafe_allow_html=True)
st.markdown('<div style="text-align:center;padding:24px;font-size:0.68rem;color:#6b7a99;font-family:\'DM Mono\',monospace">⚡ A(i)pex Intelligence System · Powered by AI</div>', unsafe_allow_html=True)