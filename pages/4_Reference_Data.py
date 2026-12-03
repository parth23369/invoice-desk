"""The data the checks run against (vendors, POs, receipts, item map) and the self-test on the 15 samples."""
import pandas as pd
import streamlit as st

from invoicedesk import config, db, evals, ui

ui.setup("Reference Data", "🗂️")
ui.hero("Reference data and self-test", "The made-up vendors, POs and receipts every invoice is checked against, plus a one-click test of all 15 samples.", ["Fictional data", "15 sample invoices"], icon="🗂️")

tabs = st.tabs(["Vendors", "PO headers", "PO lines", "Goods receipts", "Item map (supplier units to PO units)"])
for tab, t in zip(tabs, ["vendors", "po_headers", "po_lines", "grn", "item_map"]):
    with tab:
        ui.show_df(pd.DataFrame(db.table_rows(t)))

st.divider()
st.subheader("Self-test: process all 15 sample invoices")
st.write("Resets the demo data, runs the 15 invoices in order, and compares each result with what it should be. "
         "This also fills the dashboard with a realistic history.")
mode = st.radio("Reader", ["offline", "auto"], horizontal=True,
                help="offline = built-in template parser (no key). auto = Groq when a key is set, otherwise offline.")
if st.button("▶ Reset and process all 15", type="primary"):
    bar = st.progress(0.0, text="Starting")

    def prog(i, n, row):
        bar.progress(i / n, text=f"{i}/{n}  {row['file']}")

    rows = evals.run_all(reset=True, mode=mode, progress=prog)
    st.session_state["evals"] = rows
if "evals" in st.session_state:
    rows = st.session_state["evals"]
    ok = sum(r["pass"] for r in rows)
    (st.success if ok == len(rows) else st.warning)(f"{ok}/{len(rows)} samples gave the expected decision and main reason.")
    ui.show_df(pd.DataFrame([{"Result": "PASS" if r["pass"] else "FAIL", "Sample": r["file"], "Expected": r["expected"], "Got": r["got"],
                              "Main reason": r["got_primary"], "All findings": ", ".join(r["types"])} for r in rows]))

st.divider()
st.subheader("Reset")
c1, c2 = st.columns(2)
if c1.button("Clear runs, keep policy settings"):
    db.reset_demo(keep_policy=True)
    st.session_state.pop("last", None)
    st.success("Cleared. Reference data restored to the original files.")
if c2.button("Clear everything including policy changes"):
    db.reset_demo(keep_policy=False)
    st.session_state.pop("last", None)
    st.success("Cleared everything.")
