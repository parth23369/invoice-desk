"""The work queue: who has to do what, by when. Also simulates the outside world (goods arrive, inspection done, time passes)."""
import pandas as pd
import streamlit as st

from invoicedesk import config, db, pipeline, ui

ui.setup("Exceptions", "📬")
ui.hero("Exceptions and follow-up", "Every non-approved invoice becomes a work item owned by the team that can fix it, with a deadline and an escalation contact. Messages are drafted, never sent.", ["Owners", "Deadlines", "Auto-resume holds"], icon="📬")

now = db.now()
st.write(f"Demo time: **{db.iso(now)}**")

with st.expander("⏩ Simulate the real world (for the demo)", expanded=False):
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Goods receipt arrives**")
        pos = sorted({r["po_number"] for r in db.table_rows("po_headers")})
        po = st.selectbox("PO", pos, key="grn_po")
        items = sorted({r["item_id"] for r in db.table_rows("po_lines") if r["po_number"] == po})
        item = st.selectbox("Item", items, key="grn_item")
        qty = st.number_input("Quantity received", min_value=1, value=800, step=1)
        if st.button("Record receipt"):
            db.add_grn(db.next_grn_no(), po, item, str(qty), db.now().strftime("%Y-%m-%d"))
            st.success(f"Receipt recorded for {po} / {item}: {qty}. Now click 're-run holds' below.")
        st.markdown("**Inspection result**")
        grns = db.table_rows("grn")
        pend = [g for g in grns if g["inspection_status"] in ("pending", "failed")]
        if pend:
            g = st.selectbox("Receipt", [x["grn_no"] for x in pend], format_func=lambda n: next(f"{x['grn_no']}  {x['po_number']}  {x['item_id']}  ({x['inspection_status']})" for x in pend if x["grn_no"] == n))
            newst = st.selectbox("New status", ["passed", "failed"])
            if st.button("Save inspection result"):
                db.set_inspection(g, newst)
                st.success("Saved. Re-run the holds to see the effect.")
        else:
            st.caption("No receipts waiting on inspection.")
    with c2:
        st.markdown("**Time passes**")
        off = float(db.get_setting("clock_offset_hours", 0) or 0)
        new_off = st.slider("Move the demo clock forward (hours)", 0, 120, int(off), 6)
        if new_off != off:
            db.set_setting("clock_offset_hours", new_off)
            st.rerun()
        st.caption("Items past their deadline show as overdue and name who they escalate to.")
        st.markdown("**Re-run everything on hold**")
        if st.button("🔁 Re-run holds"):
            changes = pipeline.rerun_holds()
            if not changes:
                st.info("Nothing on hold.")
            for c in changes:
                st.write(f"Run #{c['run_id']} {c['filename']}: {c['before']} -> **{c['after']}**")

open_items = [e for e in db.list_exceptions("open")]
done_items = [e for e in db.list_exceptions("resolved")]
teams = sorted({e["owner"] for e in open_items})
who = st.multiselect("Show owners", teams, default=teams)

rows = []
for e in open_items:
    if e["owner"] not in who:
        continue
    due = db.parse_ts(e["deadline"])
    late = due < now
    left = (due - now).total_seconds() / 3600
    rows.append({"id": e["id"], "Run": e["run_id"], "Invoice": e["invoice_number"], "Vendor": e["vendor"], "Issue": e["label"], "Decision": e["decision"],
                 "Owner": e["owner"], "Due": e["deadline"], "Status": (f"OVERDUE by {-left:.0f} h -> escalate to {e['escalate_to']}" if late else f"{left:.0f} h left")})
st.subheader(f"Open ({len(rows)})")
if rows:
    ui.show_df(pd.DataFrame(rows))
    st.markdown("**Resolve an item**")
    sel = st.selectbox("Item", [r["id"] for r in rows], format_func=lambda i: next(f"#{r['id']}  {r['Issue']}  ({r['Invoice']})" for r in rows if r["id"] == i))
    note = st.text_input("What was done?", "Checked and cleared by owner")
    if st.button("Mark resolved"):
        db.resolve_exception(sel, note)
        st.rerun()
else:
    st.success("Nothing open.")

st.subheader("Workload by owner")
if open_items:
    wl = pd.DataFrame(open_items).groupby("owner").agg(open=("id", "count")).reset_index()
    wl["overdue"] = [sum(1 for e in open_items if e["owner"] == o and db.parse_ts(e["deadline"]) < now) for o in wl["owner"]]
    ui.show_df(wl)

st.subheader(f"Resolved ({len(done_items)})")
if done_items:
    ui.show_df(pd.DataFrame(done_items)[["id", "run_id", "invoice_number", "label", "owner", "created_at", "resolved_at", "resolution_note"]])

st.subheader("Outbox (drafted messages, nothing was sent)")
notes = db.list_notifications()
if notes:
    for n in notes[:25]:
        with st.expander(f"{n['created_at']}  |  to {n['to_team']}  |  {n['subject']}"):
            st.code(n["body"], language=None)
else:
    st.caption("Empty.")
