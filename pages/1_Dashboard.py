"""Past runs, results, and the intermediate results of every stage."""
import json

import pandas as pd
import streamlit as st

from invoicedesk import db, pipeline, ui

ui.setup("Dashboard", "📊")
ui.hero("Dashboard", "Every past run with its decision, reason and the intermediate result of each stage. Pick a run at the bottom to replay it.", ["Touchless rate", "Exceptions by cause", "Time to resolve"], icon="📊")

runs = db.list_runs()
if not runs:
    st.info("No runs yet. Go to the main page and process an invoice, or use **Reference Data → Process all 15 samples**.")
    st.stop()

df = pd.DataFrame(runs)
exc = pd.DataFrame(db.list_exceptions())
now = db.now()

total = len(df)
touchless = int((df["decision"] == "APPROVE").sum())
open_exc = exc[exc["status"] == "open"] if not exc.empty else exc
overdue = 0
if not open_exc.empty:
    overdue = int((pd.to_datetime(open_exc["deadline"]) < pd.Timestamp(now)).sum())
k = st.columns(5)
k[0].metric("Invoices processed", total)
k[1].metric("Touchless (auto-approved)", f"{touchless / total * 100:.0f}%", help="Share approved with no human touch. Quality matters more than this number: see the eval results.")
k[2].metric("Open exceptions", len(open_exc))
k[3].metric("Past deadline", overdue)
k[4].metric("Risk flags", int((df["decision"] == "RISK_HOLD").sum()))

c1, c2 = st.columns(2)
with c1:
    st.subheader("Decisions")
    counts = df["decision"].map(ui.DECISION_LABEL).value_counts().rename_axis("Decision").reset_index(name="Invoices")
    st.bar_chart(counts, x="Decision", y="Invoices")
with c2:
    st.subheader("Exceptions by cause")
    if exc.empty:
        st.caption("None yet.")
    else:
        by_cause = exc["label"].value_counts().rename_axis("Cause").reset_index(name="Count")
        st.bar_chart(by_cause, x="Cause", y="Count", horizontal=True)

st.subheader("Time to resolve, by owner")
if not exc.empty and (exc["status"] == "resolved").any():
    r = exc[exc["status"] == "resolved"].copy()
    r["hours"] = (pd.to_datetime(r["resolved_at"]) - pd.to_datetime(r["created_at"])).dt.total_seconds() / 3600
    g = r.groupby("owner").agg(resolved=("id", "count"), avg_hours=("hours", "mean")).reset_index()
    g["avg_hours"] = g["avg_hours"].round(2)
    ui.show_df(g)
    st.caption("Resolved exceptions only. Holds that cleared on their own (e.g. a goods receipt arrived) count too.")
else:
    st.caption("Nothing resolved yet. Resolve an item on the Exceptions page, or add a goods receipt and re-run the holds.")

st.subheader("All runs")
f1, f2 = st.columns([1, 3])
dec_filter = f1.multiselect("Decision", list(ui.DECISION_LABEL), default=list(ui.DECISION_LABEL), format_func=lambda d: ui.DECISION_LABEL[d])
show = df[df["decision"].isin(dec_filter)].copy()
show["decision"] = show["decision"].map(lambda d: f"{ui.DECISION_ICON[d]} {ui.DECISION_LABEL[d]}")
ui.show_df(show[["id", "created_at", "filename", "vendor", "invoice_number", "po_number", "total", "match_mode", "decision", "primary_exception", "reruns"]]
           .rename(columns={"id": "Run", "created_at": "Time", "filename": "File", "vendor": "Vendor", "invoice_number": "Invoice", "po_number": "PO",
                            "total": "Total", "match_mode": "Match", "decision": "Decision", "primary_exception": "Main reason", "reruns": "Re-runs"}))

st.subheader("Run detail: every stage and its intermediate results")
ids = [r["id"] for r in runs if r["decision"] in dec_filter] or [r["id"] for r in runs]
labels = {r["id"]: f"#{r['id']}  {r['filename']}  ->  {r['decision']}" for r in runs}
rid = st.selectbox("Pick a run", ids, format_func=lambda i: labels[i])
run = db.get_run(rid)
d = run["decision"]
ui.decision_banner({"decision": d, "summary": run["summary"], "headline": pipeline.HEADLINES[d]})
st.markdown(ui.pipeline_strip({s["id"]: s["status"] for s in run["stages"]}), unsafe_allow_html=True)
left, right = st.columns([3, 2])
with left:
    for s in run["stages"]:
        ui.render_stage(s, expanded=False)
    routing = (run.get("result") or {}).get("routing", [])
    if routing:
        st.subheader("Routing and drafted messages")
        ui.exception_cards(routing)
with right:
    with st.expander("Invoice", expanded=True):
        ui.pdf_preview(pipeline.stored_pdf(run["sha256"]))
    with st.expander("Extracted fields (JSON)"):
        st.json(run["extraction"] or {})
    st.caption(f"Reader: {run['method'] or 'none'}   |   Re-runs: {run['reruns']}   |   Last updated {run['updated_at']}")
