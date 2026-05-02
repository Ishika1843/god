import streamlit as st
import pandas as pd
import plotly.express as px
from sqlalchemy import create_engine
import sys, os

# ── PAGE CONFIG ─────────────────────────────────────────
st.set_page_config(page_title="CCMS Dashboard", layout="wide")

st.write("✅ NEW VERSION RUNNING")  # DEBUG LINE (remove later)

# ── DB CONNECTION ───────────────────────────────────────
@st.cache_resource
def get_engine():
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(_root, "agents"))

    from config import (
        POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER,
        POSTGRES_PASSWORD, POSTGRES_PORT
    )

    return create_engine(
        f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}@"
        f"{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
    )

# ── LOAD DATA ───────────────────────────────────────────
@st.cache_data(ttl=30)
def load_data():
    engine = get_engine()
    df = pd.read_sql("SELECT * FROM intent ORDER BY processed_at DESC", engine)

    # Safe conversions
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")

    return df

df = load_data()

if df.empty:
    st.warning("No data available")
    st.stop()

# ── FILTERS ─────────────────────────────────────────────
st.sidebar.header("Filters")

if "complaint_type" in df.columns:
    type_filter = st.sidebar.selectbox(
        "Complaint Type",
        ["All"] + list(df["complaint_type"].dropna().unique())
    )

    if type_filter != "All":
        df = df[df["complaint_type"] == type_filter]

# ── HEADER ──────────────────────────────────────────────
st.title("🏦 Complaint Intelligence Dashboard")

# ── 🧠 AI INSIGHTS ─────────────────────────────────────
st.markdown("## 🧠 AI Insights")

top_type = df["complaint_type"].mode()[0] if "complaint_type" in df and not df["complaint_type"].mode().empty else "N/A"
top_channel = df["channel"].mode()[0] if "channel" in df and not df["channel"].mode().empty else "N/A"
top_sentiment = df["sentiment"].mode()[0] if "sentiment" in df and not df["sentiment"].mode().empty else "N/A"

needs_review = df["needs_review"].sum() if "needs_review" in df else 0

st.info(f"""
• Most complaints: **{top_type}**  
• Top channel: **{top_channel}**  
• Sentiment: **{top_sentiment}**  
• **{needs_review}** need review  
""")

# ── 🚨 CRITICAL ALERTS ─────────────────────────────────
st.markdown("## 🚨 Critical Alerts")

if "priority" in df.columns:
    critical_df = df[df["priority"] == "critical"]
else:
    critical_df = pd.DataFrame()

if not critical_df.empty:
    st.error(f"{len(critical_df)} critical complaints detected")

    for _, row in critical_df.head(3).iterrows():
        st.write(f"⚠️ {row.get('subject','No subject')} ({row.get('channel','')})")
else:
    st.success("No critical complaints 🎉")

# ── 📊 KPI ─────────────────────────────────────────────
st.markdown("## 📊 Overview")

total = len(df)
fraud = len(df[df["complaint_type"] == "fraud"]) if "complaint_type" in df else 0
avg_conf = df["confidence"].mean() if "confidence" in df else 0

c1, c2, c3, c4 = st.columns(4)
c1.metric("Total", total)
c2.metric("🚨 Critical", len(critical_df))
c3.metric("Fraud", fraud)
c4.metric("Confidence", f"{avg_conf:.0%}")

# ── 📈 TREND ───────────────────────────────────────────
st.markdown("## 📈 Trends")

if "timestamp" in df.columns:
    df["date"] = df["timestamp"].dt.date
    trend = df.groupby("date").size().reset_index(name="count")

    fig = px.line(trend, x="date", y="count", title="Complaints Over Time", markers=True)
    st.plotly_chart(fig, use_container_width=True)

    if len(trend) > 1:
        start = trend["count"].iloc[0]
        end = trend["count"].iloc[-1]
        if start > 0:
            growth = ((end - start) / start) * 100
            st.success(f"Change: {growth:.1f}%")

# ── 🔥 TOP TYPES ───────────────────────────────────────
st.markdown("## 🔥 Top Complaint Types")

if "complaint_type" in df.columns:
    type_counts = df["complaint_type"].value_counts().reset_index()
    type_counts.columns = ["type", "count"]

    fig2 = px.bar(type_counts, x="count", y="type", orientation='h')
    st.plotly_chart(fig2, use_container_width=True)

# ── 📌 SAMPLE COMPLAINTS ───────────────────────────────
st.markdown("## 📌 Sample Complaints")

if "priority" in df.columns:
    samples = df.sort_values("priority").head(5)
else:
    samples = df.head(5)

for _, row in samples.iterrows():
    st.markdown(f"""
**{row.get('complaint_type','')} ({row.get('priority','')})**  
{row.get('subject','No subject')}  
_{row.get('summary','')}_  
---  
""")

# ── ⚠️ MODEL RISK ─────────────────────────────────────
st.markdown("## ⚠️ Model Risk")

if "confidence" in df.columns:
    low_conf = df[df["confidence"] < 0.6]
    st.warning(f"{len(low_conf)} low-confidence predictions")

# ── 💼 BUSINESS IMPACT ────────────────────────────────
st.markdown("## 💼 Business Impact")

repeat = df["repeat_count"].sum() if "repeat_count" in df else 0
angry = len(df[df["sentiment"] == "angry"]) if "sentiment" in df else 0

st.info(f"""
• Fraud cases: {fraud}  
• Repeat complaints: {repeat}  
• Angry customers: {angry}  
""")

# ── 📋 TABLE ───────────────────────────────────────────
st.markdown("## 📋 All Complaints")

cols = [c for c in [
    "complaint_id","channel","complaint_type","priority",
    "sentiment","confidence","repeat_count","needs_review","timestamp"
] if c in df.columns]

st.dataframe(df[cols], use_container_width=True)