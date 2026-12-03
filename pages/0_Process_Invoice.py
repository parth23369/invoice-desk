"""Process one invoice and watch every stage run."""
import streamlit as st

from invoicedesk import config, db, evals, pipeline, ui

ui.setup("Process an invoice")
ui.hero("Invoice Desk", "Drop in a supplier invoice. It is read, checked against the PO, goods receipt and policy, and decided in seconds, "
        "with every step shown live. The AI only reads. Plain code decides.",
        ["15 sample invoices", "3-way and 4-way matching", "GST-aware", "Safe auto-actions only"], icon="🧾")

manifest = evals.manifest()
by_title = {f"{m['order']:02d}. {m['title']}": m for m in manifest}

left, right = st.columns([1, 1])
with left:
    src = st.radio("Invoice source", ["Sample invoice", "Upload a PDF"], horizontal=True)
    sample = None
    pdf_bytes, filename = None, None
    if src == "Sample invoice":
        pick = st.selectbox("Choose a sample", list(by_title))
        sample = by_title[pick]
        st.caption(sample["description"])
        exp = f"Expected: **{sample['expected_decision']}**" + (f" ({sample['expected_primary']})" if sample["expected_primary"] else "")
        if sample.get("offline_note"):
            exp += f"  \n_{sample['offline_note']}_"
        st.caption(exp)
        filename = sample["file"]
        pdf_bytes = (config.SAMPLES_DIR / filename).read_bytes()
    else:
        up = st.file_uploader("PDF invoice", type=["pdf"])
        if up:
            pdf_bytes, filename = up.getvalue(), up.name
        st.caption("Uploaded files run against the same demo vendors, POs and receipts. "
                   "Without a Groq key the offline reader only understands the layout of the sample invoices.")
    pace = st.slider("Demo pace (seconds per stage)", 0.0, 1.5, 0.4, 0.1,
                     help="Slows the stages down so each one is visible while you present. Set to 0 for full speed.")
    go = st.button("▶ Process invoice", type="primary", disabled=pdf_bytes is None)
with right:
    if pdf_bytes:
        with st.expander("Invoice preview", expanded=True):
            ui.pdf_preview(pdf_bytes)


def strip_from(res: dict) -> str:
    return ui.pipeline_strip({s["id"]: s["status"] for s in res["stages"]})


def render_saved(res: dict) -> None:
    ui.decision_banner(res)
    st.markdown(strip_from(res), unsafe_allow_html=True)
    c = st.columns(4)
    c[0].metric("Run", f"#{res['run_id']}")
    c[1].metric("Match type", res.get("match_mode") or "-")
    c[2].metric("Reader", (res.get("method") or "none").replace("_", " "))
    c[3].metric("Time", f"{res.get('seconds', 0):.1f} s")
    st.subheader("Stages")
    for s in res["stages"]:
        ui.render_stage(s, expanded=False)
    if res["routing"]:
        st.subheader("Who must act, and by when")
        ui.exception_cards(res["routing"])


if go and pdf_bytes:
    st.divider()
    st.subheader("Live run")
    strip_slot = st.empty()
    states: dict[str, str] = {}
    strip_slot.markdown(ui.pipeline_strip(states), unsafe_allow_html=True)
    result_slot = st.container()
    live = st.status("Starting...", expanded=True)
    slots: dict[str, object] = {}

    def on_start(sid, title):
        states[sid] = "running"
        strip_slot.markdown(ui.pipeline_strip(states), unsafe_allow_html=True)
        live.update(label=f"Running: {title}", state="running")
        with live:
            slots[sid] = st.empty()
            slots[sid].caption(f"⏳ {title} ...")

    def on_end(stage):
        states[stage["id"]] = stage["status"]
        strip_slot.markdown(ui.pipeline_strip(states), unsafe_allow_html=True)
        with live:
            with slots[stage["id"]].container():
                ui.render_stage(stage, expanded=stage["status"] in ("fail", "warn"))

    res = pipeline.process_invoice(pdf_bytes, filename, on_start=on_start, on_end=on_end, pace=pace)
    live.update(label=f"Done: {res['headline']}. Open this to replay every stage.", state="complete", expanded=False)
    st.session_state["last"] = res
    with result_slot:
        ui.decision_banner(res)
        if res["routing"]:
            st.subheader("Who must act, and by when")
            ui.exception_cards(res["routing"])
        st.caption(f"Saved as run #{res['run_id']}. See the **Dashboard** for history and **Exceptions** for the work queue.")
elif "last" in st.session_state:
    st.divider()
    st.subheader("Last result")
    render_saved(st.session_state["last"])
else:
    st.markdown("#### How it works")
    ui.how_it_works()
    st.markdown("#### The 13 steps")
    st.markdown(ui.pipeline_strip(), unsafe_allow_html=True)
    st.info("Pick a sample on the left and press **Process invoice**. Start with sample 01 (the happy path), then try 03, 06 and 11.")
