"""Small Streamlit helpers shared by all pages."""
from __future__ import annotations

import io

import pandas as pd
import streamlit as st

from . import config, db, extract


CSS = """
<style>
.stAppDeployButton, [data-testid="stToolbar"] {display:none !important;}
footer {visibility:hidden;}
.block-container {padding-top: 4rem; max-width: 1280px;}
[data-testid="stHeader"] {background: transparent;}
h1, h2, h3 {letter-spacing:-0.01em;}

/* sidebar */
[data-testid="stSidebar"] {background: linear-gradient(180deg,#1b1f3b 0%,#2a2f66 100%);}
[data-testid="stSidebar"] * {color:#e8eaff;}
[data-testid="stSidebar"] [data-testid="stSidebarNavLink"] {border-radius:10px; margin:2px 0;}
[data-testid="stSidebar"] [data-testid="stSidebarNavLink"][aria-current="page"] {background:rgba(255,255,255,.16); font-weight:600;}
[data-testid="stSidebar"] [data-testid="stSidebarNavLink"]:hover {background:rgba(255,255,255,.10);}
.brand {display:flex; gap:.6rem; align-items:center; padding:.2rem 0 .6rem 0;}
.brand .logo {font-size:1.6rem; background:rgba(255,255,255,.14); border-radius:12px; padding:.2rem .5rem;}
.brand .name {font-weight:700; font-size:1.15rem; line-height:1.1;}
.brand .sub {font-size:.75rem; opacity:.75;}
.side-card {background:rgba(255,255,255,.09); border-radius:12px; padding:.7rem .8rem; margin:.4rem 0; font-size:.82rem;}
.side-card b {color:#fff;}

/* hero */
.hero {background: linear-gradient(120deg,#4f46e5 0%,#7c3aed 55%,#06b6d4 120%); color:#fff; border-radius:20px;
       padding:1.5rem 1.8rem; margin-bottom:1.2rem; box-shadow:0 10px 30px rgba(79,70,229,.25);}
.hero h1 {color:#fff; margin:0; font-size:2rem; padding:0;}
.hero p {margin:.35rem 0 0 0; opacity:.92; font-size:1.0rem; max-width:62rem;}
.hero .pill {display:inline-block; background:rgba(255,255,255,.18); border-radius:999px; padding:.15rem .7rem; font-size:.78rem; margin:.7rem .35rem 0 0;}

/* cards, metrics */
[data-testid="stMetric"] {background:#fff; border:1px solid #e6e8f0; border-radius:16px; padding:.8rem 1rem; box-shadow:0 2px 10px rgba(30,35,48,.05);}
[data-testid="stMetricLabel"] {opacity:.7;}
[data-testid="stExpander"] {background:#fff; border:1px solid #e6e8f0 !important; border-radius:14px !important; box-shadow:0 2px 8px rgba(30,35,48,.04); margin-bottom:.45rem;}
[data-testid="stExpander"] summary {font-weight:500;}
.stButton > button, .stDownloadButton > button {border-radius:12px; font-weight:600; padding:.5rem 1.1rem;}
.stButton > button[kind="primary"] {background:linear-gradient(120deg,#4f46e5,#7c3aed); border:0; box-shadow:0 6px 16px rgba(79,70,229,.3);}
.stButton > button[kind="primary"]:hover {filter:brightness(1.08);}
[data-testid="stTabs"] button[role="tab"] {font-weight:600;}
[data-testid="stDataFrame"] {border-radius:12px; overflow:hidden; border:1px solid #e6e8f0;}

/* decision card */
.dcard {border-radius:18px; padding:1.1rem 1.4rem; margin:.6rem 0 1rem 0; display:flex; gap:1rem; align-items:center; border:1px solid; box-shadow:0 6px 20px rgba(30,35,48,.07);}
.dcard .ic {font-size:2.3rem; line-height:1;}
.dcard .t {font-size:1.25rem; font-weight:700; margin:0;}
.dcard .d {margin:.2rem 0 0 0; font-size:.95rem; opacity:.9;}
.d-APPROVE {background:#ecfdf3; border-color:#a6f0c6; color:#05603a;}
.d-HOLD {background:#fffaeb; border-color:#fedf89; color:#93370d;}
.d-REVIEW {background:#fff4ed; border-color:#ffd6ae; color:#9c2a10;}
.d-REJECT {background:#fef3f2; border-color:#fecdca; color:#912018;}
.d-RISK_HOLD {background:#fdf2fa; border-color:#f9a8d4; color:#9c1c6b;}

/* chips */
.chip {display:inline-block; border-radius:999px; padding:.12rem .65rem; font-size:.78rem; font-weight:600; margin-right:.3rem;}
.c-APPROVE {background:#d1fadf; color:#05603a;} .c-HOLD {background:#fef0c7; color:#93370d;}
.c-REVIEW {background:#ffe6d0; color:#9c2a10;} .c-REJECT {background:#fee4e2; color:#912018;}
.c-RISK_HOLD {background:#fce7f6; color:#9c1c6b;}

/* pipeline strip */
.strip {display:flex; flex-wrap:wrap; gap:.4rem; margin:.4rem 0 1rem 0;}
.step {display:flex; align-items:center; gap:.4rem; background:#fff; border:1px solid #e6e8f0; border-radius:999px; padding:.25rem .75rem .25rem .3rem; font-size:.78rem; color:#475467;}
.step .n {width:1.35rem; height:1.35rem; border-radius:50%; background:#eef0f6; display:flex; align-items:center; justify-content:center; font-weight:700; font-size:.72rem;}
.step.running {border-color:#a5b4fc; background:#eef2ff; color:#3730a3;} .step.running .n {background:#4f46e5; color:#fff; animation:pulse 1s infinite;}
.step.ok .n {background:#12b76a; color:#fff;} .step.warn .n {background:#f79009; color:#fff;}
.step.fail .n {background:#f04438; color:#fff;} .step.skip {opacity:.5;} .step.info .n {background:#98a2b3; color:#fff;}
@keyframes pulse {0%{box-shadow:0 0 0 0 rgba(79,70,229,.5);} 100%{box-shadow:0 0 0 8px rgba(79,70,229,0);}}

/* how it works */
.how {display:grid; grid-template-columns:repeat(4,1fr); gap:.8rem; margin:.4rem 0 1rem 0;}
.how > div {background:#fff; border:1px solid #e6e8f0; border-radius:16px; padding:1rem; box-shadow:0 2px 10px rgba(30,35,48,.05);}
.how .e {font-size:1.6rem;} .how .h {font-weight:700; margin:.3rem 0 .15rem 0;} .how .x {font-size:.85rem; color:#667085;}
@media (max-width: 900px) {.how {grid-template-columns:repeat(2,1fr);}}
</style>
"""

STEP_ICON = {"intake": "1", "extract": "2", "risk": "3", "vendor": "4", "dups": "5", "document": "6", "po": "7", "lines": "8",
             "receipt": "9", "price": "10", "tax": "11", "gate": "12", "decision": "13"}
SHORT = {"intake": "Receive", "extract": "Read", "risk": "Safety", "vendor": "Vendor", "dups": "Duplicates", "document": "Document", "po": "PO",
         "lines": "Lines", "receipt": "Quantity", "price": "Price", "tax": "Tax", "gate": "Limits", "decision": "Decision"}


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def hero(title: str, subtitle: str, pills: list[str] | None = None, icon: str = "") -> None:
    pills_html = "".join(f'<span class="pill">{p}</span>' for p in (pills or []))
    st.markdown(f'<div class="hero"><h1>{icon} {title}</h1><p>{subtitle}</p>{pills_html}</div>', unsafe_allow_html=True)


def chip(decision: str) -> str:
    return f'<span class="chip c-{decision}">{DECISION_ICON[decision]} {DECISION_LABEL[decision]}</span>'


def pipeline_strip(states: dict[str, str] | None = None) -> str:
    states = states or {}
    parts = "".join(f'<div class="step {states.get(sid, "")}"><span class="n">{STEP_ICON[sid]}</span>{SHORT[sid]}</div>' for sid in STEP_ICON)
    return f'<div class="strip">{parts}</div>'


def how_it_works() -> None:
    st.markdown("""
<div class="how">
  <div><div class="e">📄</div><div class="h">1. Read</div><div class="x">An AI model reads the PDF into fields. It never decides anything.</div></div>
  <div><div class="e">🔎</div><div class="h">2. Check</div><div class="x">Plain code compares vendor, PO, receipts, price, tax and safety rules.</div></div>
  <div><div class="e">⚖️</div><div class="h">3. Decide</div><div class="x">Approve, hold, review, reject or risk flag. The most serious finding wins.</div></div>
  <div><div class="e">📬</div><div class="h">4. Route</div><div class="x">The team that can fix it gets a deadline and a drafted message.</div></div>
</div>""", unsafe_allow_html=True)


ICON = {"ok": "✅", "warn": "⚠️", "fail": "❌", "skip": "⏭️", "info": "ℹ️"}
DECISION_ICON = {"APPROVE": "🟢", "HOLD": "🟡", "REVIEW": "🟠", "REJECT": "🔴", "RISK_HOLD": "🚩"}
DECISION_LABEL = {"APPROVE": "Approved", "HOLD": "On hold", "REVIEW": "Needs review", "REJECT": "Rejected", "RISK_HOLD": "Risk flag"}


def setup(title: str, icon: str = "🧾") -> None:
    try:
        st.set_page_config(page_title=f"{title} - Invoice Desk", page_icon=icon, layout="wide")
    except Exception:  # already set by the router in app.py
        pass
    db.init_db()
    inject_css()
    pol = db.effective_policy()
    gs = extract.groq_settings()
    mode = (config.env("EXTRACTION_MODE", "auto") or "auto").lower()
    if mode == "offline":
        reader = "Offline template parser"
    elif gs["api_key"]:
        reader = f"Groq <code>{gs['text_model']}</code>"
    else:
        reader = "Offline parser (no Groq key)"
    off = float(db.get_setting("clock_offset_hours", 0) or 0)
    with st.sidebar:
        st.markdown('<div class="brand"><div class="logo">🧾</div><div><div class="name">Invoice Desk</div>'
                    '<div class="sub">Acme Foods (fictional) · PS-1</div></div></div>', unsafe_allow_html=True)
        st.markdown(f'<div class="side-card"><b>Reader</b><br>{reader}</div>'
                    f'<div class="side-card"><b>Tolerance profile</b><br>{pol["profiles"][pol["active_profile"]]["label"]}</div>'
                    + (f'<div class="side-card">⏩ Demo clock is <b>{off:+.0f} h</b> ahead</div>' if off else ""), unsafe_allow_html=True)


def show_df(data, columns: list[str] | None = None, height: int | None = None) -> None:
    df = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data, columns=columns)
    df = df.copy()
    for col in df.columns:  # mixed int/str columns break Arrow; show everything as text
        if df[col].dtype == object or str(df[col].dtype).startswith("str"):
            df[col] = df[col].map(lambda v: "" if v is None else str(v))
    kw = {"hide_index": True}
    if height:
        kw["height"] = height
    try:
        st.dataframe(df, width="stretch", **kw)
    except TypeError:  # older Streamlit
        st.dataframe(df, use_container_width=True, **kw)


def render_stage(stage: dict, expanded: bool = False, container=None) -> None:
    box = container or st
    icon = ICON.get(stage["status"], "•")
    if stage["status"] == "skip":
        box.caption(f"{icon} {stage['title']}: {stage['summary']}")
        return
    with box.expander(f"{icon} {stage['title']}  -  {stage['summary']}", expanded=expanded):
        for n in stage.get("notes", []):
            st.caption(n)
        for t in stage.get("tables", []):
            if t["rows"]:
                st.markdown(f"**{t['title']}**")
                show_df(t["rows"], t["columns"])
        if stage.get("seconds") is not None:
            st.caption(f"{stage['seconds']:.2f} s")


def decision_banner(res: dict) -> None:
    d = res["decision"]
    head = res.get("headline", DECISION_LABEL[d])
    st.markdown(f'<div class="dcard d-{d}"><div class="ic">{DECISION_ICON[d]}</div><div><p class="t">{head}</p>'
                f'<p class="d">{_esc(res["summary"])}</p></div></div>', unsafe_allow_html=True)


def _esc(t: str) -> str:
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def exception_cards(routing: list[dict]) -> None:
    for r in routing:
        with st.expander(f"{DECISION_ICON[r['decision']]} {r['label']}  ->  {r['owner']}  (due {r['deadline']})", expanded=False):
            for m in r["messages"]:
                st.write("• " + m)
            c1, c2 = st.columns(2)
            c1.markdown("**Why this owner**")
            c1.write(r["why_owner"])
            c2.markdown("**Next steps**")
            for n, s in enumerate(r["next_steps"], 1):
                c2.write(f"{n}. {s}")
            st.markdown("**Drafted message** (nothing is sent)")
            st.code(r["draft"], language=None)


def pdf_preview(pdf_bytes: bytes | None, resolution: int = 75, max_pages: int = 2) -> None:
    if not pdf_bytes:
        st.caption("PDF not available.")
        return
    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages[:max_pages]:
                buf = io.BytesIO()
                page.to_image(resolution=resolution).original.convert("RGB").save(buf, "PNG")
                try:
                    st.image(buf.getvalue(), width="stretch")
                except Exception:
                    st.image(buf.getvalue(), use_container_width=True)
    except Exception as e:  # preview is a nicety
        st.caption(f"Preview unavailable: {e}")



def fmt_inr(v) -> str:
    try:
        return f"Rs {float(v):,.2f}"
    except (TypeError, ValueError):
        return "-"
