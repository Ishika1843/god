"""Premium dark-theme CSS for CCMS Dashboard — mirrors the HTML mockup design."""

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display:ital@0;1&family=DM+Mono:wght@400;500&family=Outfit:wght@300;400;500;600;700&display=swap');

:root {
    --bg: #0c0f14;
    --surface: #13181f;
    --surface2: #1a2030;
    --border: #232c3b;
    --accent: #00d4aa;
    --accent2: #ff6b6b;
    --accent3: #ffc947;
    --accent4: #7b9fff;
    --text: #e8edf5;
    --muted: #6b7a99;
    --critical: #ff4757;
    --high: #ff9f43;
    --medium: #ffd32a;
    --low: #2ed573;
}

/* Global overrides */
.stApp { background-color: var(--bg) !important; color: var(--text) !important; font-family: 'Outfit', sans-serif !important; }
header[data-testid="stHeader"] { background: var(--bg) !important; }
section[data-testid="stSidebar"] {
    background: var(--surface) !important;
    border-right: 1px solid var(--border) !important;
}
section[data-testid="stSidebar"] * { color: var(--text) !important; font-family: 'Outfit', sans-serif !important; }
section[data-testid="stSidebar"] .stSelectbox > div > div { background: var(--bg) !important; border: 1px solid var(--border) !important; border-radius: 8px !important; }
section[data-testid="stSidebar"] .stRadio > div { gap: 4px !important; }

/* Hide Streamlit chrome */
#MainMenu, footer, .stDeployButton { display: none !important; }

/* KPI Cards */
.kpi-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 20px;
    position: relative;
    overflow: hidden;
    transition: transform 0.15s, box-shadow 0.15s;
}
.kpi-card:hover { transform: translateY(-2px); box-shadow: 0 6px 24px rgba(0,0,0,0.3); }
.kpi-label { font-size: 0.65rem; color: var(--muted); letter-spacing: 0.1em; font-family: 'DM Mono', monospace; text-transform: uppercase; margin-bottom: 8px; }
.kpi-val { font-family: 'DM Serif Display', serif; font-size: 2rem; line-height: 1; color: var(--text); }
.kpi-delta { font-size: 0.72rem; margin-top: 6px; color: var(--muted); }
.delta-up { color: var(--critical); font-weight: 500; }
.delta-down { color: var(--low); font-weight: 500; }
.kpi-bar { position: absolute; bottom: 0; left: 0; right: 0; height: 3px; border-radius: 0 0 14px 14px; }
.kpi-bar.total { background: var(--accent); }
.kpi-bar.critical { background: var(--critical); }
.kpi-bar.fraud { background: var(--accent2); }
.kpi-bar.score { background: var(--accent3); }
.kpi-bar.review { background: var(--accent4); }

/* Section headings */
.section-heading {
    font-family: 'DM Mono', monospace;
    font-size: 0.65rem;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--muted);
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
    margin: 16px 0 12px 0;
}

/* Chart cards */
.chart-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 20px 22px;
}
.chart-card-title { font-size: 0.92rem; font-weight: 600; color: var(--text); margin-bottom: 2px; }
.chart-card-sub { font-size: 0.72rem; color: var(--muted); margin-bottom: 12px; }

/* Executive Summary */
.exec-panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    overflow: hidden;
    margin-bottom: 16px;
}
.exec-head {
    background: linear-gradient(135deg, rgba(0,212,170,0.09), rgba(123,159,255,0.06));
    border-bottom: 1px solid var(--border);
    padding: 20px 24px;
}
.exec-title { font-family: 'DM Serif Display', serif; font-size: 1.35rem; color: var(--text); }
.exec-title em { color: var(--accent); font-style: italic; }
.exec-sub { font-size: 0.75rem; color: var(--muted); margin-top: 4px; }
.exec-body { padding: 24px; }

.hl-item {
    display: flex; align-items: flex-start; gap: 10px;
    padding: 10px 0; border-bottom: 1px solid rgba(35,44,59,0.55);
}
.hl-item:last-child { border-bottom: none; }
.hl-ico { font-size: 0.9rem; flex-shrink: 0; }
.hl-text { font-size: 0.84rem; line-height: 1.5; color: var(--text); }
.hl-text strong { color: var(--accent); }

.act-item { display: flex; align-items: flex-start; gap: 10px; margin-bottom: 12px; }
.act-num {
    width: 22px; height: 22px; flex-shrink: 0;
    background: rgba(0,212,170,0.08); border: 1px solid rgba(0,212,170,0.18);
    border-radius: 6px; display: grid; place-items: center;
    font-family: 'DM Mono', monospace; font-size: 0.62rem; color: var(--accent);
}
.act-label { font-size: 0.62rem; font-family: 'DM Mono', monospace; color: var(--muted); letter-spacing: 0.07em; text-transform: uppercase; margin-bottom: 2px; }
.act-text { font-size: 0.84rem; line-height: 1.45; color: var(--text); }

.neg { color: var(--critical); font-weight: 500; }
.pos { color: var(--low); font-weight: 500; }
.warn { color: var(--accent3); font-weight: 500; }

/* Alert banner */
.alert-banner {
    background: linear-gradient(135deg, rgba(255,71,87,0.07), rgba(255,159,67,0.05));
    border: 1px solid rgba(255,71,87,0.22);
    border-radius: 12px;
    padding: 14px 18px;
    display: flex; align-items: flex-start; gap: 12px;
    font-size: 0.84rem; line-height: 1.5;
    margin-bottom: 12px;
}
.alert-banner strong { color: var(--accent2); }

/* Pills */
.pill {
    display: inline-block; border-radius: 20px;
    padding: 2px 10px; font-size: 0.68rem;
    font-family: 'DM Mono', monospace; font-weight: 500; white-space: nowrap;
}
.pill-critical { background: rgba(255,71,87,0.14); color: var(--critical); border: 1px solid rgba(255,71,87,0.22); }
.pill-high { background: rgba(255,159,67,0.14); color: var(--high); border: 1px solid rgba(255,159,67,0.22); }
.pill-medium { background: rgba(255,211,42,0.1); color: var(--medium); border: 1px solid rgba(255,211,42,0.18); }
.pill-low { background: rgba(46,213,115,0.1); color: var(--low); border: 1px solid rgba(46,213,115,0.18); }
.pill-type { background: rgba(0,212,170,0.08); color: var(--accent); border: 1px solid rgba(0,212,170,0.15); }
.pill-sent { background: rgba(123,159,255,0.08); color: var(--accent4); border: 1px solid rgba(123,159,255,0.15); }

/* Table styling */
.styled-table { width: 100%; border-collapse: collapse; }
.styled-table th {
    padding: 10px 16px; text-align: left;
    font-size: 0.62rem; font-family: 'DM Mono', monospace; letter-spacing: 0.1em;
    text-transform: uppercase; color: var(--muted);
    border-bottom: 1px solid var(--border);
    background: rgba(26,32,48,0.5);
}
.styled-table td { padding: 11px 16px; font-size: 0.82rem; color: var(--text); border-bottom: 1px solid rgba(35,44,59,0.4); }
.styled-table tr:hover { background: rgba(0,212,170,0.025); }

/* Confidence bar */
.conf-wrap { display: flex; align-items: center; gap: 7px; }
.conf-bar { width: 50px; height: 4px; background: var(--surface2); border-radius: 4px; overflow: hidden; }
.conf-fill { height: 100%; border-radius: 4px; }

/* Topbar */
.page-title { font-family: 'DM Serif Display', serif; font-size: 1.85rem; line-height: 1.1; color: var(--text); }
.page-title span { color: var(--accent); }
.page-sub { font-size: 0.78rem; color: var(--muted); margin-top: 4px; }
.live-badge {
    display: inline-flex; align-items: center; gap: 7px;
    background: rgba(0,212,170,0.07); border: 1px solid rgba(0,212,170,0.2);
    border-radius: 20px; padding: 7px 14px; font-size: 0.74rem; color: var(--accent);
}
.live-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--accent); animation: blink 1.6s infinite; }
@keyframes blink { 0%,100%{opacity:1} 50%{opacity:0.3} }

/* Stars */
.star { font-size: 0.9rem; color: var(--accent3); }
.star.empty { color: var(--border); }

/* Plotly chart background overrides */
.js-plotly-plot .plotly .main-svg { background: transparent !important; }

/* Sidebar stat */
.sb-stat { background: var(--surface2); border: 1px solid var(--border); border-radius: 12px; padding: 14px; }
.sb-stat-val { font-family: 'DM Mono', monospace; font-size: 1.5rem; color: var(--accent); }
.sb-stat-label { font-size: 0.68rem; color: var(--muted); margin-top: 2px; }

/* Streamlit metric overrides */
div[data-testid="stMetric"] { display: none !important; }
div[data-testid="stDataFrame"] { border: 1px solid var(--border) !important; border-radius: 12px !important; }
</style>
"""


def kpi_card_html(label, value, delta_html, bar_class):
    return f"""
    <div class="kpi-card">
        <div class="kpi-label">{label}</div>
        <div class="kpi-val">{value}</div>
        <div class="kpi-delta">{delta_html}</div>
        <div class="kpi-bar {bar_class}"></div>
    </div>
    """


def section_heading(text):
    return f'<div class="section-heading">{text}</div>'


def pill(text, cls):
    return f'<span class="pill pill-{cls}">{text}</span>'


PLOTLY_LAYOUT = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(family="Outfit, sans-serif", size=11, color="#6b7a99"),
    margin=dict(l=40, r=20, t=40, b=40),
    xaxis=dict(gridcolor="rgba(35,44,59,0.55)", linecolor="rgba(35,44,59,0.55)"),
    yaxis=dict(gridcolor="rgba(35,44,59,0.55)", linecolor="rgba(35,44,59,0.55)"),
    hovermode="x unified",
)

COLORS = {
    "accent": "#00d4aa", "accent2": "#ff6b6b", "accent3": "#ffc947", "accent4": "#7b9fff",
    "critical": "#ff4757", "high": "#ff9f43", "medium": "#ffd32a", "low": "#2ed573",
    "type_palette": ["#00d4aa", "#7b9fff", "#ffc947", "#ff6b6b", "#a29bfe", "#74b9ff", "#2ed573", "#fd79a8"],
    "priority_map": {"critical": "#ff4757", "high": "#ff9f43", "medium": "#ffd32a", "low": "#2ed573"},
}
