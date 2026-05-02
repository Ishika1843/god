import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from sqlalchemy import create_engine
import sys, os
from datetime import datetime, timedelta
from langchain_groq import ChatGroq
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser

# ── PAGE CONFIG ─────────────────────────────────────────
st.set_page_config(
    page_title="CCMS Executive Dashboard",
    page_icon="🏦",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for Premium Look
st.markdown("""
    <style>
    .main {
        background-color: #f8f9fa;
    }
    .stMetric {
        background-color: #ffffff;
        padding: 20px;
        border-radius: 10px;
        box-shadow: 0 4px 6px rgba(0,0,0,0.05);
    }
    .insight-card {
        background-color: #ffffff;
        padding: 25px;
        border-radius: 15px;
        border-left: 5px solid #007bff;
        margin-bottom: 20px;
        box-shadow: 0 4px 12px rgba(0,0,0,0.08);
    }
    .action-card {
        background-color: #ffffff;
        padding: 20px;
        border-radius: 12px;
        border-left: 5px solid #28a745;
        margin-bottom: 15px;
    }
    h1, h2, h3 {
        color: #1e293b;
        font-family: 'Inter', sans-serif;
    }
    </style>
    """, unsafe_allow_html=True)

# ── DB CONNECTION ───────────────────────────────────────
@st.cache_resource
def get_engine():
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(_root, "agents"))
    try:
        from config import (
            POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER,
            POSTGRES_PASSWORD, POSTGRES_PORT
        )
    except ImportError:
        # Fallback for local testing if config not found
        return None

    return create_engine(
        f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}@"
        f"{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
    )

@st.cache_data(ttl=60)
def load_all_data():
    engine = get_engine()
    if not engine:
        st.error("Could not connect to database.")
        return pd.DataFrame(), pd.DataFrame()
    
    # Load Intent Data
    df_intent = pd.read_sql("SELECT * FROM intent", engine)
    if not df_intent.empty and "timestamp" in df_intent.columns:
        df_intent["timestamp"] = pd.to_datetime(df_intent["timestamp"], errors="coerce")
    
    # Load Trustpilot Data
    try:
        df_reviews = pd.read_sql("SELECT * FROM trustpilot_reviews", engine)
        if not df_reviews.empty and "timestamp" in df_reviews.columns:
            df_reviews["timestamp"] = pd.to_datetime(df_reviews["timestamp"], errors="coerce")
    except:
        df_reviews = pd.DataFrame()
        
    return df_intent, df_reviews

# ── AI INSIGHTS GENERATOR ───────────────────────────────
def get_ai_insights(current_df, prev_df, current_reviews, prev_reviews, period_name):
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(_root, "agents"))
    from config import GROQ_API_KEY
    
    if not GROQ_API_KEY:
        return {"summary": "AI Insights unavailable (API Key missing).", "highlights": [], "actions": {}}

    llm = ChatGroq(api_key=GROQ_API_KEY, model="llama-3.1-70b-versatile", temperature=0.1)
    
    # Prepare data summary for prompt
    curr_count = len(current_df)
    prev_count = len(prev_df)
    count_change = ((curr_count - prev_count) / prev_count * 100) if prev_count > 0 else 0
    
    curr_rating = current_reviews["rating"].mean() if not current_reviews.empty else 0
    prev_rating = prev_reviews["rating"].mean() if not prev_reviews.empty else 0
    rating_change = curr_rating - prev_rating
    
    top_categories = current_df["complaint_type"].value_counts().head(3).to_dict()
    top_channels = current_df["channel"].value_counts().to_dict()
    
    # Sample issues for cluster detection
    sample_texts = current_df["summary"].dropna().head(15).tolist()
    
    prompt = f"""
    You are an expert customer experience analyst. Analyze the following complaint data for the period '{period_name}' and provide an executive summary.

    METRICS:
    - Total Complaints: {curr_count} (Change from previous period: {count_change:+.1f}%)
    - Avg Rating: {curr_rating:.2f} (Change: {rating_change:+.2f})
    - Top Categories (Count & %): {top_categories}
    - Channel Distribution: {top_channels}
    - Channel Repeat Rates: {current_df.groupby('channel')['repeat_count'].mean().to_dict()}
    - Sample Complaint Summaries: {sample_texts}

    GOAL:
    Identify:
    1. Key Highlights:
       - Change in average customer score compared to the previous period.
       - Top 3 specific issues during the reporting period.
       - Top complaint categories with percentage distribution.
       - Percentage increase/decrease in total complaints WoW/MoM and key drivers.
       - Channel effectiveness analysis (e.g., which channel has highest repeat rate).
       - Detection of new or emerging issue clusters (e.g., biometric login, OTP latency).
       - Improvements observed over time.

    2. Recommended Actions:
       - Immediate Fixes (tactical).
       - Operational Improvements (process/training).
       - Strategic Actions (long-term/alerts).

    RETURN A JSON OBJECT WITH EXACTLY THESE FIELDS:
    - "executive_summary": A high-level 2-sentence summary.
    - "key_highlights": A list of 7 specific insights matching the points above.
    - "immediate_fixes": A list of 2-3 tactical urgent actions.
    - "operational_improvements": A list of 2-3 workflow optimizations.
    - "strategic_actions": A list of 2-3 long-term preventive measures.

    Ensure the response is strictly JSON.
    """
    
    try:
        chain = ChatPromptTemplate.from_template(prompt) | llm | JsonOutputParser()
        return chain.invoke({})
    except Exception as e:
        return {"error": str(e)}

# ── MAIN UI ─────────────────────────────────────────────
df_intent_raw, df_reviews_raw = load_all_data()

if df_intent_raw.empty:
    st.warning("🚀 No data found in the 'intent' table. Please run the pipeline first.")
    st.stop()

# Sidebar Filters
st.sidebar.title("🛠️ Control Panel")
period_option = st.sidebar.selectbox(
    "Reporting Period",
    ["Last 7 Days", "Last 30 Days", "Custom Range"]
)

end_date = datetime.now()
if period_option == "Last 7 Days":
    start_date = end_date - timedelta(days=7)
    prev_start_date = start_date - timedelta(days=7)
elif period_option == "Last 30 Days":
    start_date = end_date - timedelta(days=30)
    prev_start_date = start_date - timedelta(days=30)
else:
    start_date = st.sidebar.date_input("Start Date", end_date - timedelta(days=90))
    end_date = st.sidebar.date_input("End Date", end_date)
    start_date = datetime.combine(start_date, datetime.min.time())
    end_date = datetime.combine(end_date, datetime.max.time())
    prev_start_date = start_date - (end_date - start_date)

# Filter Data
df = df_intent_raw[(df_intent_raw["timestamp"] >= start_date) & (df_intent_raw["timestamp"] <= end_date)]
prev_df = df_intent_raw[(df_intent_raw["timestamp"] >= prev_start_date) & (df_intent_raw["timestamp"] < start_date)]

reviews_df = df_reviews_raw[(df_reviews_raw["timestamp"] >= start_date) & (df_reviews_raw["timestamp"] <= end_date)] if not df_reviews_raw.empty else pd.DataFrame()
prev_reviews = df_reviews_raw[(df_reviews_raw["timestamp"] >= prev_start_date) & (df_reviews_raw["timestamp"] < start_date)] if not df_reviews_raw.empty else pd.DataFrame()

# ── HEADER ──────────────────────────────────────────────
st.title("🏛️ CCMS Executive Dashboard")
st.markdown(f"**Reporting Period:** {start_date.strftime('%b %d, %Y')} to {end_date.strftime('%b %d, %Y')}")

# ── 🧠 AI EXECUTIVE SUMMARY ────────────────────────────
with st.spinner("🤖 Generating AI Insights..."):
    insights = get_ai_insights(df, prev_df, reviews_df, prev_reviews, period_option)

col_sum, col_act = st.columns([1.2, 0.8])

with col_sum:
    st.subheader("🧠 Executive Summary")
    if "executive_summary" in insights:
        st.markdown(f"""
        <div class="insight-card">
            <p style="font-size: 1.1rem; color: #1e293b;">{insights['executive_summary']}</p>
            <hr>
            <ul style="color: #334155;">
                {"".join([f"<li>{h}</li>" for h in insights.get('key_highlights', [])])}
            </ul>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.info("Insights generation pending or failed.")

with col_act:
    st.subheader("🎯 Recommended Actions")
    if "immediate_fixes" in insights:
        st.markdown("**🚨 Immediate Fixes**")
        for fix in insights.get('immediate_fixes', []):
            st.markdown(f'<div class="action-card" style="border-left-color: #ef4444;">{fix}</div>', unsafe_allow_html=True)
        
        st.markdown("**⚙️ Operational Improvements**")
        for op in insights.get('operational_improvements', []):
            st.markdown(f'<div class="action-card" style="border-left-color: #f59e0b;">{op}</div>', unsafe_allow_html=True)
            
        st.markdown("**🔭 Strategic Actions**")
        for strat in insights.get('strategic_actions', []):
            st.markdown(f'<div class="action-card" style="border-left-color: #10b981;">{strat}</div>', unsafe_allow_html=True)

st.divider()

# ── 📊 KPI METRICS ─────────────────────────────────────
m1, m2, m3, m4 = st.columns(4)

total_vol = len(df)
prev_vol = len(prev_df)
vol_delta = f"{((total_vol - prev_vol)/prev_vol*100):+.1f}%" if prev_vol > 0 else "0%"

avg_rating = reviews_df["rating"].mean() if not reviews_df.empty else 0
prev_rating = prev_reviews["rating"].mean() if not prev_reviews.empty else 0
rating_delta = f"{avg_rating - prev_rating:+.2f}"

critical_count = len(df[df["priority"] == "critical"])
fraud_count = len(df[df["complaint_type"] == "fraud"])

m1.metric("Total Volume", total_vol, vol_delta)
m2.metric("Avg Rating", f"{avg_rating:.2f}", rating_delta)
m3.metric("Critical Issues", critical_count)
m4.metric("Fraud Detected", fraud_count)

# ── 📈 CHARTS ──────────────────────────────────────────
st.subheader("📊 Trend Analysis")

c1, c2 = st.columns(2)

with c1:
    # Volume over time
    if not df.empty:
        agg_level = st.radio("Aggregation", ["Daily", "Weekly", "Monthly"], horizontal=True)
        df_plot = df.copy()
        if agg_level == "Daily":
            df_plot['date'] = df_plot['timestamp'].dt.date
        elif agg_level == "Weekly":
            df_plot['date'] = df_plot['timestamp'].dt.to_period('W').apply(lambda r: r.start_time)
        else:
            df_plot['date'] = df_plot['timestamp'].dt.to_period('M').apply(lambda r: r.start_time)
            
        vol_data = df_plot.groupby('date').size().reset_index(name='Complaints')
        fig_vol = px.area(vol_data, x='date', y='Complaints', title=f"Complaint Volume Trend ({agg_level})",
                         color_discrete_sequence=['#3b82f6'])
        fig_vol.update_layout(hovermode="x unified", plot_bgcolor='rgba(0,0,0,0)')
        st.plotly_chart(fig_vol, use_container_width=True)

with c2:
    # Distribution by Type
    if not df.empty:
        type_dist = df['complaint_type'].value_counts().reset_index()
        type_dist.columns = ['Type', 'Count']
        fig_pie = px.pie(type_dist, values='Count', names='Type', title="Complaint Distribution by Type",
                        hole=0.4, color_discrete_sequence=px.colors.qualitative.Safe)
        st.plotly_chart(fig_pie, use_container_width=True)

c3, c4 = st.columns(2)

with c3:
    # Trend by Channel
    if not df.empty:
        channel_trend = df.groupby([df['timestamp'].dt.date, 'channel']).size().reset_index(name='count')
        channel_trend.columns = ['Date', 'Channel', 'Count']
        fig_chan = px.line(channel_trend, x='Date', y='Count', color='Channel', title="Complaint Trend by Channel",
                          line_shape='spline')
        st.plotly_chart(fig_chan, use_container_width=True)

with c4:
    # Trend by Priority
    if not df.empty:
        priority_trend = df.groupby([df['timestamp'].dt.date, 'priority']).size().reset_index(name='count')
        priority_trend.columns = ['Date', 'Priority', 'Count']
        fig_prio = px.bar(priority_trend, x='Date', y='Count', color='Priority', title="Complaint Trend by Priority",
                         color_discrete_map={'critical': '#ef4444', 'high': '#f59e0b', 'medium': '#3b82f6', 'low': '#10b981'})
        st.plotly_chart(fig_prio, use_container_width=True)

c5, c6 = st.columns(2)

with c5:
    # Rating Trend
    if not reviews_df.empty:
        reviews_df['date'] = reviews_df['timestamp'].dt.date
        rating_trend = reviews_df.groupby('date')['rating'].mean().reset_index()
        fig_rate = px.line(rating_trend, x='date', y='rating', title="Average Customer Rating Trend",
                          markers=True, color_discrete_sequence=['#f59e0b'])
        fig_rate.update_yaxes(range=[1, 5])
        st.plotly_chart(fig_rate, use_container_width=True)
    else:
        st.info("No rating data available for this period.")

with c6:
    # Stacked Area Trend by Type
    if not df.empty:
        type_trend = df.groupby([df['timestamp'].dt.date, 'complaint_type']).size().reset_index(name='count')
        type_trend.columns = ['Date', 'Type', 'Count']
        fig_type_stack = px.area(type_trend, x='Date', y='Count', color='Type', title="Complaint Trend by Type (Stacked)")
        st.plotly_chart(fig_type_stack, use_container_width=True)

# ── 📋 DATA TABLE ──────────────────────────────────────
st.subheader("📋 Recent Complaints")
cols_to_show = ["complaint_id", "channel", "complaint_type", "priority", "sentiment", "timestamp", "summary"]
st.dataframe(df[cols_to_show].sort_values("timestamp", ascending=False), use_container_width=True)

st.markdown("---")
st.caption("🏦 CCMS Complaint Intelligence System | Powered by AI")