import os
import json
from datetime import datetime, timezone, timedelta
import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st
from fetch_data import run_fetch
from ai_analyst import run_ai_analysis
from notifier import build_html_email

IST = timezone(timedelta(hours=5, minutes=30))
SNAPSHOT_PATH = "data/market_snapshot.json"

st.set_page_config(
    page_title="AURA BI AGENT | Market Intelligence Terminal",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)


def format_as_of(updated_str):
    if not updated_str:
        return "as of latest sync"
    try:
        clean = updated_str.replace(" IST", "").strip()
        dt = datetime.strptime(clean, "%d %b %Y, %I:%M %p")
        return f"as of {dt.strftime('%d %b')} (at {dt.strftime('%H:%M')})"
    except Exception:
        return f"as of {updated_str}"


def format_price(item):
    if not item or item.get("price") is None:
        return "—"
    cur = item.get("currency", "")
    val = float(item["price"])
    if cur == "%":
        return f"{val:.2f}%"
    if cur in ["₹", "$"]:
        return f"{cur}{val:,.2f}"
    return f"{val:,.2f}"


def pct_badge_html(val, decimals=2):
    if val is None or pd.isna(val):
        return '<span style="color:#64748B;">—</span>'
    v = float(val)
    sign = "+" if v > 0 else ""
    if v >= 10:
        bg, fg, fw = "rgba(16,185,129,0.25)", "#A7F3D0", "700"
    elif v > 0:
        bg, fg, fw = "rgba(16,185,129,0.12)", "#34D399", "600"
    elif v <= -10:
        bg, fg, fw = "rgba(239,68,68,0.25)", "#FECACA", "700"
    elif v < 0:
        bg, fg, fw = "rgba(239,68,68,0.12)", "#F87171", "600"
    else:
        bg, fg, fw = "rgba(148,163,184,0.12)", "#CBD5E1", "500"
    return (
        f'<span style="display:inline-block;padding:2px 7px;border-radius:5px;'
        f'background:{bg};color:{fg};font-weight:{fw};font-family:\'JetBrains Mono\',monospace;font-size:12px;">'
        f'{sign}{v:.{decimals}f}%</span>'
    )


def stance_cell_html(item):
    label = item.get("bi_stance", "Hold")
    reason = item.get("bi_reasoning", "")
    l_low = label.lower()
    if "strong buy" in l_low or "accumulate" in l_low or "overweight" in l_low or "park" in l_low:
        b_bg, b_fg, b_bd = "rgba(16,185,129,0.18)", "#34D399", "rgba(16,185,129,0.45)"
    elif "trim" in l_low or "avoid" in l_low or "elevated fear" in l_low or "cautious" in l_low:
        b_bg, b_fg, b_bd = "rgba(239,68,68,0.18)", "#F87171", "rgba(239,68,68,0.45)"
    else:
        b_bg, b_fg, b_bd = "rgba(212,175,55,0.16)", "#F3D58D", "rgba(212,175,55,0.4)"

    return (
        f'<div style="min-width:210px;white-space:normal;line-height:1.35;">'
        f'<span style="display:inline-block;padding:2px 8px;border-radius:4px;'
        f'background:{b_bg};color:{b_fg};border:1px solid {b_bd};font-weight:700;font-size:11px;">'
        f'{label}</span>'
        f'<div style="color:#CBD5E1;font-size:11.5px;margin-top:3px;">{reason}</div>'
        f'</div>'
    )


# --- STYLING ---
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500;700&display=swap');

    .stApp {
        background: radial-gradient(circle at 15% 0%, #111C33 0%, #070B14 55%, #05080F 100%);
        color: #E2E8F0;
        font-family: 'Inter', sans-serif;
    }
    header[data-testid="stHeader"] {
        background: rgba(7, 11, 20, 0.85) !important;
        border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    }
    section[data-testid="stSidebar"] {
        background: #090E1A !important;
        border-right: 1px solid rgba(255, 255, 255, 0.06);
    }
    .block-container { padding-top: 2rem; max-width: 1480px; }

    .brand-title {
        font-size: 26px; font-weight: 700; letter-spacing: 1px;
        background: linear-gradient(90deg, #F8FAFC 0%, #E2C06D 65%, #D4AF37 100%);
        -webkit-background-clip: text; -webkit-text-fill-color: transparent;
        margin: 0;
    }
    .brand-sub { font-size: 12px; color: #94A3B8; margin-top: 4px; }
    .regime-pill {
        display: inline-block; padding: 2px 10px; border-radius: 999px;
        background: rgba(212, 175, 55, 0.14); border: 1px solid rgba(212, 175, 55, 0.4);
        color: #F3D58D; font-size: 11px; font-weight: 600; margin-left: 8px;
    }

    .kpi-card {
        background: rgba(17, 25, 40, 0.75);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-top: 2px solid rgba(212, 175, 55, 0.7);
        border-radius: 10px; padding: 13px 15px;
        transition: transform 0.15s ease, border-color 0.15s ease;
    }
    .kpi-card:hover { transform: translateY(-2px); border-color: rgba(212, 175, 55, 0.55); }
    .kpi-label { font-size: 10.5px; color: #94A3B8; text-transform: uppercase; letter-spacing: 0.8px; font-weight: 600; }
    .kpi-val { font-size: 20px; font-weight: 700; color: #F8FAFC; font-family: 'JetBrains Mono', monospace; margin-top: 5px; }
    .kpi-pos { font-size: 12px; color: #34D399; font-weight: 600; margin-top: 2px; font-family: 'JetBrains Mono', monospace; }
    .kpi-neg { font-size: 12px; color: #F87171; font-weight: 600; margin-top: 2px; font-family: 'JetBrains Mono', monospace; }

    .sec-hdr {
        display: flex; justify-content: space-between; align-items: baseline;
        margin: 16px 0 8px 0; padding-bottom: 5px;
        border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    }
    .sec-title { font-size: 16px; font-weight: 600; color: #E2C06D; }
    .as-of-badge {
        font-size: 11px; color: #94A3B8; font-family: 'JetBrains Mono', monospace;
        background: rgba(15, 23, 42, 0.85); padding: 2px 8px; border-radius: 4px;
        border: 1px solid rgba(148, 163, 184, 0.18);
    }

    .ai-box {
        background: rgba(17, 25, 40, 0.75);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-left: 3px solid #D4AF37;
        padding: 14px 18px; border-radius: 8px; margin-bottom: 10px;
        color: #E2E8F0; font-size: 13px; line-height: 1.55;
    }
    .news-card {
        background: rgba(17, 25, 40, 0.65);
        border: 1px solid rgba(255, 255, 255, 0.07);
        border-radius: 8px; padding: 12px 16px; margin-bottom: 9px;
    }
    .badge {
        display: inline-block; padding: 2px 7px; border-radius: 4px;
        font-size: 10.5px; font-weight: 700; background: rgba(212, 175, 55, 0.14);
        color: #E2C06D; margin-right: 6px;
    }
    .aura-tbl-wrap {
        width: 100%; overflow-x: auto; border-radius: 8px;
        border: 1px solid rgba(255, 255, 255, 0.08); background: rgba(13, 20, 34, 0.85);
        margin-bottom: 12px;
    }
    table.aura-tbl {
        width: 100%; border-collapse: collapse; font-size: 12.5px; color: #E2E8F0;
    }
    table.aura-tbl th {
        background: #0F172A; color: #94A3B8; font-size: 11px; text-transform: uppercase;
        letter-spacing: 0.5px; padding: 9px 10px; border-bottom: 1px solid rgba(255, 255, 255, 0.1);
        text-align: left; white-space: nowrap;
    }
    table.aura-tbl th.num { text-align: right; }
    table.aura-tbl td {
        padding: 8px 10px; border-bottom: 1px solid rgba(255, 255, 255, 0.05);
        vertical-align: middle; white-space: nowrap;
    }
    table.aura-tbl td.wrap { white-space: normal; min-width: 190px; }
    table.aura-tbl td.num {
        text-align: right; font-family: 'JetBrains Mono', monospace; font-size: 12px;
    }
    table.aura-tbl tr:hover { background: rgba(212, 175, 55, 0.05); }
    button[data-baseweb="tab"] {
        color: #94A3B8 !important; font-weight: 600 !important; font-size: 13.5px !important;
    }
    button[data-baseweb="tab"][aria-selected="true"] {
        color: #F3D58D !important; border-bottom-color: #D4AF37 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def section_header(title, as_of_str):
    st.markdown(
        f'<div class="sec-hdr"><span class="sec-title">{title}</span><span class="as-of-badge">{as_of_str}</span></div>',
        unsafe_allow_html=True,
    )


def trigger_refresh(status_note=""):
    with st.spinner("Fetching live market data, AMFI debt category averages & AI brief..."):
        run_fetch()
        if os.environ.get("GEMINI_API_KEY") or st.secrets.get("GEMINI_API_KEY", None):
            if "GEMINI_API_KEY" not in os.environ and "GEMINI_API_KEY" in st.secrets:
                os.environ["GEMINI_API_KEY"] = st.secrets["GEMINI_API_KEY"]
            run_ai_analysis()
    st.session_state["last_refresh_note"] = status_note


# --- LOAD SNAPSHOT & CHECK FRESHNESS ---
snapshot = None
if os.path.exists(SNAPSHOT_PATH):
    with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
        snapshot = json.load(f)

with st.sidebar:
    st.markdown("### ⚡ AURA BI AGENT")
    st.caption("Market & Valuation Intelligence")
    st.divider()

    auto_fetch_hours = st.selectbox("Auto-Fetch If Older Than", [4, 6, 12, 24], index=1)

    if st.button("🔄 Refresh Live Data & AI", use_container_width=True, type="primary"):
        trigger_refresh("Manual refresh triggered")
        st.rerun()

    if snapshot:
        printable_html = build_html_email(snapshot, "https://share.streamlit.io")
        st.download_button(
            label="📄 Export Printable Brief (HTML)",
            data=printable_html,
            file_name="AURA_BI_Daily_Brief.html",
            mime="text/html",
            use_container_width=True,
        )

    st.divider()
    st.caption("Schedule: 8:30 AM & 4:30 PM IST (Mon–Fri)")

should_auto_fetch = False
age_hours = None
if not snapshot:
    should_auto_fetch = True
else:
    try:
        clean_ts = snapshot.get("updated_at_ist", "").replace(" IST", "").strip()
        dt_last = datetime.strptime(clean_ts, "%d %b %Y, %I:%M %p").replace(tzinfo=IST)
        age_hours = round((datetime.now(IST) - dt_last).total_seconds() / 3600, 1)
        if age_hours >= auto_fetch_hours:
            should_auto_fetch = True
    except Exception:
        pass

if should_auto_fetch and not st.session_state.get("auto_fetch_attempted_this_session"):
    st.session_state["auto_fetch_attempted_this_session"] = True
    trigger_refresh("Auto-fetched due to freshness window")
    if os.path.exists(SNAPSHOT_PATH):
        with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
            snapshot = json.load(f)

if not snapshot:
    st.warning("No snapshot available yet. Click **🔄 Refresh Live Data & AI** in the sidebar.")
    st.stop()

updated_str = snapshot.get("updated_at_ist", "N/A")
as_of_label = format_as_of(updated_str)
ai = snapshot.get("ai_strategist", {})
macro = snapshot.get("macro_manual", {})
markets = snapshot.get("markets", {})
debt_cats = snapshot.get("amfi_debt_categories", [])
debt_schemes = snapshot.get("amfi_debt_funds", [])

# --- HEADER & FRESHNESS SIGNAL ---
col_h1, col_h2 = st.columns([4, 1])
with col_h1:
    regime = ai.get("market_regime", "Awaiting AI Sync")
    age_txt = f" • Age: {age_hours}h" if age_hours is not None else ""
    st.markdown(
        f"""
        <div class="brand-title">AURA BI AGENT</div>
        <div class="brand-sub">
            Last Fetched: <strong>{updated_str}</strong>{age_txt}
            <span class="regime-pill">REGIME: {regime.upper()}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
with col_h2:
    with st.popover("📘 AURA AI guide"):
        st.markdown(
            """
            * **BI Stance:** Combines ETF-proxied **P/E**, **200-DMA trend**, **1M/3M momentum**, and **1Y Sharpe**.
            * **CAGR:** Compound Annual Growth Rate anchored to exact historical dates (`(End/Start)^(1/Years) - 1`).
            * **Since Inception:** Annualized **CAGR** when $\ge 1$ year of NAV history is available, or **cumulative %** when $< 1$ year.
            * **Debt Category Calls:** Built from multi-scheme category averages, typical duration, yield-curve spread, real yield (`10Y G-Sec - CPI`), and horizon fit.
            """
        )

if age_hours is not None and age_hours > 24:
    st.warning(f"⚠️ **Stale Data Signal:** Snapshot is **{age_hours}h** old ({updated_str}). Click **Refresh Live Data & AI** to pull a fresh update.")

st.markdown("<br>", unsafe_allow_html=True)


def find_item(cat, keyword):
    for x in markets.get(cat, []):
        if keyword.lower() in x["name"].lower():
            return x
    return None


# --- TOP KPI STRIP ---
kpis = [
    ("Nifty 50", find_item("indian_equity", "Nifty 50")),
    ("BSE SENSEX", find_item("indian_equity", "SENSEX")),
    ("India VIX", find_item("volatility_indices", "India VIX")),
    ("S&P 500", find_item("global_indices", "S&P 500")),
    ("Gold (INR / 10g)", find_item("macro_commodities_fx", "Gold (INR")),
]

kpi_cols = st.columns(6)
for idx, (label, item) in enumerate(kpis):
    with kpi_cols[idx]:
        if item:
            d1 = item.get("1D") or 0
            cls = "kpi-pos" if d1 >= 0 else "kpi-neg"
            arrow = "▲" if d1 >= 0 else "▼"
            sign = "+" if d1 > 0 else ""
            st.markdown(
                f"""
                <div class="kpi-card">
                  <div class="kpi-label">{label}</div>
                  <div class="kpi-val">{format_price(item)}</div>
                  <div class="{cls}">{arrow} {sign}{d1:.2f}% (1D)</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

with kpi_cols[5]:
    repo = float(macro.get("rbi_repo_rate", 6.50))
    gsec = float(macro.get("india_10y_gsec_approx", 6.85))
    spread = round(gsec - repo, 2)
    st.markdown(
        f"""
        <div class="kpi-card">
          <div class="kpi-label">RBI Repo / 10Y G-Sec</div>
          <div class="kpi-val">{repo:.2f}% / {gsec:.2f}%</div>
          <div class="kpi-pos">▲ Spread: +{spread:.2f}%</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# --- AI STRATEGIST ---
if ai:
    st.markdown("<br>", unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        opp_md = "<br>".join(f"• {x}" for x in ai.get("opportunities", []))
        st.markdown(f'<div class="ai-box"><strong>🎯 Opportunities</strong><br><br>{opp_md}</div>', unsafe_allow_html=True)
    with c2:
        risk_md = "<br>".join(f"• {x}" for x in ai.get("risk_flags", []))
        st.markdown(f'<div class="ai-box"><strong>⚠️ Risk & Overextension Flags</strong><br><br>{risk_md}</div>', unsafe_allow_html=True)
    st.info(f"**🏦 Debt Duration & Macro:** {ai.get('debt_and_macro', 'N/A')}")


def render_heatmap_table(items, show_valuation=True, show_risk=True, show_stance=True):
    if not items:
        st.info("No rows available for this group.")
        return

    ret_cols = ["1D", "1W", "1M", "3M", "1Y", "3Y_CAGR", "5Y_CAGR", "dist_200dma"]
    ret_labels = {
        "1D": "1D", "1W": "1W", "1M": "1M", "3M": "3M", "1Y": "1Y",
        "3Y_CAGR": "3Y CAGR", "5Y_CAGR": "5Y CAGR", "dist_200dma": "vs 200-DMA",
    }

    th_html = ["<th>Benchmark</th>", "<th class='num'>Price</th>"]
    for c in ret_cols:
        th_html.append(f"<th class='num'>{ret_labels[c]}</th>")
    if show_risk:
        th_html.extend(["<th class='num'>Vol %</th>", "<th class='num'>Sharpe</th>", "<th class='num'>RSI</th>"])
    else:
        th_html.append("<th class='num'>Vol %</th>")
    if show_valuation:
        th_html.append("<th class='num'>P/E</th>")
    if show_stance:
        th_html.append("<th>BI Stance</th>")

    body_html = []
    for x in items:
        tds = [
            f"<td style='font-weight:600;color:#F8FAFC;'>{x.get('name', '')}</td>",
            f"<td class='num' style='font-weight:600;color:#F8FAFC;'>{format_price(x)}</td>",
        ]
        for c in ret_cols:
            tds.append(f"<td class='num'>{pct_badge_html(x.get(c))}</td>")

        vol_val = x.get("volatility_1y")
        vol_str = f"{float(vol_val):.1f}%" if vol_val is not None else "—"
        tds.append(f"<td class='num'>{vol_str}</td>")

        if show_risk:
            sh_val = x.get("sharpe_1y")
            sh_str = f"{float(sh_val):.2f}" if sh_val is not None else "—"
            rsi_val = x.get("rsi_14")
            rsi_str = f"{float(rsi_val):.1f}" if rsi_val is not None else "—"
            tds.append(f"<td class='num'>{sh_str}</td>")
            tds.append(f"<td class='num'>{rsi_str}</td>")

        if show_valuation:
            pe_val = x.get("pe")
            pe_str = f"{float(pe_val):.1f}x" if pe_val is not None else "—"
            tds.append(f"<td class='num'>{pe_str}</td>")

        if show_stance:
            tds.append(f"<td>{stance_cell_html(x)}</td>")

        body_html.append("<tr>" + "".join(tds) + "</tr>")

    st.markdown(
        f'<div class="aura-tbl-wrap"><table class="aura-tbl"><thead><tr>{"".join(th_html)}</tr></thead><tbody>{"".join(body_html)}</tbody></table></div>',
        unsafe_allow_html=True,
    )


# --- TABS ---
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "📊 Equity & Volatility",
    "📈 Sector & YoY Analytics",
    "🏦 Debt & Liquid MF",
    "🌍 Global, FX & Commodities",
    "📰 News Headlines",
])

with tab1:
    slice_choice = st.radio(
        "View Group",
        ["All Groups", "Broad Equity & MF Benchmarks", "Volatility Indices", "Indian Sectors"],
        horizontal=True,
    )
    if slice_choice in ["All Groups", "Broad Equity & MF Benchmarks"]:
        section_header("Indian Broad Equity & MF Category Benchmarks", as_of_label)
        render_heatmap_table(markets.get("indian_equity", []), show_valuation=True, show_risk=True, show_stance=True)

    if slice_choice in ["All Groups", "Volatility Indices"]:
        section_header("Volatility & Fear Indices", as_of_label)
        render_heatmap_table(markets.get("volatility_indices", []), show_valuation=False, show_risk=False, show_stance=True)

    if slice_choice in ["All Groups", "Indian Sectors"]:
        section_header("Indian Sectoral Benchmarks", as_of_label)
        render_heatmap_table(markets.get("indian_sectors", []), show_valuation=True, show_risk=True, show_stance=True)

with tab2:
    section_header("Sector Trend vs. 3M Momentum", as_of_label)
    sectors = markets.get("indian_sectors", [])
    if sectors:
        sdf = pd.DataFrame(sectors).dropna(subset=["dist_200dma", "3M"]).copy()
        if not sdf.empty:
            def map_bhs(s):
                s_low = str(s).lower()
                if "strong buy" in s_low or "accumulate" in s_low:
                    return "Buy"
                if "trim" in s_low or "avoid" in s_low:
                    return "Sell"
                return "Hold"

            sdf["BHS"] = sdf["bi_stance"].apply(map_bhs)
            sdf["Hover_Note"] = sdf.apply(
                lambda r: (
                    f"<b>{r['name']}</b><br>"
                    f"Call: {r['BHS']} ({r.get('bi_reasoning', '')})<br>"
                    f"3M Move: {r['3M']:+.1f}% | vs 200-DMA: {r['dist_200dma']:+.1f}%"
                ),
                axis=1,
            )
            fig = px.scatter(
                sdf,
                x="dist_200dma",
                y="3M",
                text="name",
                color="BHS",
                color_discrete_map={"Buy": "#10B981", "Hold": "#D4AF37", "Sell": "#EF4444"},
                custom_data=["Hover_Note"],
                labels={"dist_200dma": "Distance from 200-DMA (%)", "3M": "3-Month Return (%)"},
                template="plotly_dark",
                height=430,
            )
            fig.update_traces(hovertemplate="%{customdata[0]}<extra></extra>", textposition="top center")
            fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(17,25,40,0.5)")
            fig.add_vline(x=0, line_dash="dash", line_color="#64748B")
            fig.add_hline(y=0, line_dash="dash", line_color="#64748B")
            st.plotly_chart(fig, use_container_width=True)

    section_header("Year-on-Year Returns Heatmap (1995–Present)", as_of_label)
    all_eq = markets.get("indian_equity", []) + markets.get("indian_sectors", []) + markets.get("global_indices", [])
    yoy_candidates = [x for x in all_eq if x.get("yoy_returns")]
    if yoy_candidates:
        names_map = {x["name"]: x["yoy_returns"] for x in yoy_candidates}
        selected_names = st.multiselect(
            "Select Indices for YoY Heatmap",
            options=list(names_map.keys()),
            default=list(names_map.keys())[:5],
        )
        if selected_names:
            all_yrs = sorted({yr for nm in selected_names for yr in names_map[nm].keys()})
            z_vals = []
            text_vals = []
            for nm in selected_names:
                row_z = []
                row_t = []
                for yr in all_yrs:
                    v = names_map[nm].get(yr)
                    if v is None:
                        row_z.append(np.nan)
                        row_t.append("—")
                    else:
                        row_z.append(float(v))
                        row_t.append(f"{float(v):+.1f}%")
                z_vals.append(row_z)
                text_vals.append(row_t)

            hm = px.imshow(
                z_vals,
                x=all_yrs,
                y=selected_names,
                color_continuous_scale="RdYlGn",
                color_continuous_midpoint=0,
                aspect="auto",
                template="plotly_dark",
                height=max(260, 55 * len(selected_names) + 90),
            )
            hm.update_traces(text=text_vals, texttemplate="%{text}", textfont={"size": 10})
            hm.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(17,25,40,0.5)")
            st.plotly_chart(hm, use_container_width=True)

with tab3:
    section_header("Indian Sovereign Yield Curve & Spreads", as_of_label)
    repo_r = float(macro.get("rbi_repo_rate", 6.50))
    gsec_10y = float(macro.get("india_10y_gsec_approx", 6.85))
    cpi_r = float(macro.get("cpi_inflation_approx", 4.50))
    real_y = round(gsec_10y - cpi_r, 2)
    tbill_3m = round(repo_r + 0.05, 2)
    gsec_1y = round(repo_r + 0.15, 2)
    gsec_5y = round(repo_r + (gsec_10y - repo_r) * 0.65, 2)

    curve_df = pd.DataFrame({
        "Tenor": ["RBI Repo", "3M T-Bill", "1Y G-Sec", "5Y G-Sec", "10Y G-Sec"],
        "Yield (%)": [repo_r, tbill_3m, gsec_1y, gsec_5y, gsec_10y],
    })
    c_left, c_right = st.columns([1.2, 1.8])
    with c_left:
        st.dataframe(curve_df, use_container_width=True, hide_index=True)
        st.caption(
            f"10Y – Repo Spread: **+{gsec_10y - repo_r:.2f}%** | "
            f"10Y – 1Y Slope: **+{gsec_10y - gsec_1y:.2f}%** | "
            f"Est. Real Yield (10Y – CPI): **{real_y:+.2f}%**"
        )
    with c_right:
        fig_yc = px.line(
            curve_df, x="Tenor", y="Yield (%)", markers=True,
            template="plotly_dark", height=250,
        )
        fig_yc.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(17,25,40,0.5)")
        st.plotly_chart(fig_yc, use_container_width=True)

    section_header("AMFI Debt Category Averages, Duration & BI Playbook", as_of_label)
    horizon_filter = st.radio(
        "Filter by Horizon / Objective",
        ["All Horizons", "Overnight – 6M", "1Y – 3Y", "3Y – 5Y+ Rate Play"],
        horizontal=True,
    )

    with st.expander("📘 How BI Determines Debt Category Calls & Entry/Exit Logic"):
        st.markdown(
            """
            * **Category Average vs. Single Scheme:** Each category aggregates multiple Direct–Growth schemes to reduce single-fund bias and highlight category-wide momentum (**1W–1Y**), multi-year compounding (**3Y/5Y CAGR**), and **Since Inception** returns (annualized CAGR when $\ge 1$ yr history, cumulative % when $< 1$ yr).
            * **Duration & Horizon Fit:** Short-tenor/low-sensitivity buckets (**Liquid, Money Market, Short Duration**) fit **overnight to 6-month** cash/tactical parking or short horizons, while longer-duration buckets (**Corporate Bond, Banking & PSU, Gilt**) carry higher rate sensitivity and suit longer or rate-cycle-aligned horizons.
            * **Entry & Exit Discipline:** Entry improves when yields/carry and real-rate cushion (`10Y G-Sec - CPI`) are attractive and curve/rate risk aligns with horizon; exit/trim triggers on yield spikes (for duration), spread compression, or liquidity needs.
            """
        )

    filtered_cats = (
        debt_cats
        if horizon_filter == "All Horizons"
        else [dc for dc in debt_cats if dc.get("horizon_bucket") == horizon_filter]
    )

    if filtered_cats:
        cat_rows = []
        for dc in filtered_cats:
            stance_item = {"bi_stance": dc.get("bi_call", "Hold"), "bi_reasoning": dc.get("bi_note", "")}
            si_mode = dc.get("since_inception_mode", "")
            si_sub = f"<div style='font-size:10px;color:#94A3B8;'>{si_mode}</div>" if si_mode else ""
            cat_rows.append(
                f"<tr>"
                f"<td><span class='badge'>{dc.get('category', '')}</span><div style='font-size:10.5px;color:#94A3B8;margin-top:2px;'>{dc.get('schemes_count', 0)} funds</div></td>"
                f"<td class='num'>{dc.get('avg_duration', '—')}</td>"
                f"<td class='wrap' style='color:#CBD5E1;font-size:11.5px;'>{dc.get('horizon_fit', '—')}</td>"
                f"<td class='num'>{pct_badge_html(dc.get('1W'))}</td>"
                f"<td class='num'>{pct_badge_html(dc.get('1M'))}</td>"
                f"<td class='num'>{pct_badge_html(dc.get('3M'))}</td>"
                f"<td class='num'>{pct_badge_html(dc.get('6M'))}</td>"
                f"<td class='num'>{pct_badge_html(dc.get('1Y'))}</td>"
                f"<td class='num'>{pct_badge_html(dc.get('3Y_CAGR'))}</td>"
                f"<td class='num'>{pct_badge_html(dc.get('5Y_CAGR'))}</td>"
                f"<td class='num'>{pct_badge_html(dc.get('since_inception'))}{si_sub}</td>"
                f"<td>{stance_cell_html(stance_item)}</td>"
                f"<td class='wrap' style='font-size:11.5px;color:#CBD5E1;'>"
                f"<div><strong style='color:#34D399;'>In:</strong> {dc.get('entry_point', '')}</div>"
                f"<div style='margin-top:3px;'><strong style='color:#F87171;'>Out:</strong> {dc.get('exit_point', '')}</div>"
                f"</td>"
                f"</tr>"
            )
        st.markdown(
            f"""
            <div class="aura-tbl-wrap">
              <table class="aura-tbl">
                <thead>
                  <tr>
                    <th>Category</th>
                    <th class="num">Avg Dur.</th>
                    <th>Horizon Fit</th>
                    <th class="num">1W</th>
                    <th class="num">1M</th>
                    <th class="num">3M</th>
                    <th class="num">6M</th>
                    <th class="num">1Y</th>
                    <th class="num">3Y CAGR</th>
                    <th class="num">5Y CAGR</th>
                    <th class="num">Since Incep.</th>
                    <th>BI Category Call</th>
                    <th>Entry / Exit Points</th>
                  </tr>
                </thead>
                <tbody>{"".join(cat_rows)}</tbody>
              </table>
            </div>
            """,
            unsafe_allow_html=True,
        )

        filtered_schemes = (
            debt_schemes
            if horizon_filter == "All Horizons"
            else [s for s in debt_schemes if s.get("category") in {dc.get("category") for dc in filtered_cats}]
        )
        if filtered_schemes:
            with st.expander("🔎 Underlying Direct-Growth Schemes Used in Category Averages"):
                mf_rows = []
                for f in filtered_schemes:
                    s_mode = f.get("since_inception_mode") or ""
                    s_tag = f" <span style='color:#94A3B8;font-size:10px;'>({s_mode})</span>" if s_mode else ""
                    mf_rows.append(
                        f"<tr>"
                        f"<td><span class='badge'>{f.get('category', '')}</span></td>"
                        f"<td style='font-weight:600;color:#F8FAFC;'>{f.get('scheme_name', '')}</td>"
                        f"<td class='num'>₹{float(f.get('nav', 0)):,.4f}</td>"
                        f"<td class='num'>{f.get('nav_date', '—')}</td>"
                        f"<td class='num'>{pct_badge_html(f.get('1M'))}</td>"
                        f"<td class='num'>{pct_badge_html(f.get('1Y'))}</td>"
                        f"<td class='num'>{pct_badge_html(f.get('3Y_CAGR'))}</td>"
                        f"<td class='num'>{pct_badge_html(f.get('since_inception'))}{s_tag}</td>"
                        f"</tr>"
                    )
                st.markdown(
                    f"""
                    <div class="aura-tbl-wrap">
                      <table class="aura-tbl">
                        <thead>
                          <tr>
                            <th>Category</th>
                            <th>Scheme Name</th>
                            <th class="num">NAV</th>
                            <th class="num">NAV Date</th>
                            <th class="num">1M</th>
                            <th class="num">1Y</th>
                            <th class="num">3Y CAGR</th>
                            <th class="num">Since Incep.</th>
                          </tr>
                        </thead>
                        <tbody>{"".join(mf_rows)}</tbody>
                      </table>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
    else:
        st.info("No AMFI debt categories match this filter or snapshot yet. Click **🔄 Refresh Live Data & AI** in the sidebar.")

with tab4:
    section_header("Global Markets", as_of_label)
    render_heatmap_table(markets.get("global_indices", []), show_valuation=True, show_risk=True, show_stance=True)

    section_header("Gold, Currencies, Commodities & Yields", as_of_label)
    render_heatmap_table(markets.get("macro_commodities_fx", []), show_valuation=False, show_risk=True, show_stance=True)

with tab5:
    section_header("News Headlines", as_of_label)
    filter_reg = st.radio("Region", ["ALL", "INDIA", "GLOBAL"], horizontal=True)
    news_list = snapshot.get("verified_news", [])
    if not news_list:
        raw_pool = snapshot.get("raw_news", {})
        news_list = (raw_pool.get("india", []) + raw_pool.get("global", []))[:10]

    for n in news_list:
        reg = str(n.get("region", "")).upper()
        if filter_reg != "ALL" and reg != filter_reg:
            continue
        st.markdown(
            f"""
            <div class="news-card">
              <span class="badge">{reg}</span>
              <span class="badge">{n.get('tag', 'Market Wire')}</span>
              <a href="{n.get('link', '#')}" target="_blank" style="color:#F8FAFC;font-weight:600;text-decoration:none;font-size:14.5px;">
                {n.get('title', '')}
              </a>
              <div style="font-size:12.5px;color:#94A3B8;margin-top:5px;">
                {n.get('impact', '')} <em>— {n.get('source', '')}</em>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
