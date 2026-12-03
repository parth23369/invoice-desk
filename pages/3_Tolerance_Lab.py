"""Tolerance is a finance decision with real money behind it. This page lets finance see the trade-off before changing anything."""
import copy
from decimal import Decimal

import pandas as pd
import streamlit as st

from invoicedesk import config, db, tolerance, ui

ui.setup("Tolerance Lab", "🎚️")
ui.hero("Tolerance Lab", "How far may an invoice price drift from the PO? Compare profiles on real runs and on a synthetic quarter before changing anything.", ["Finance approves", "Percent AND rupee cap", "Cost-based suggestion"], icon="🎚️")
st.markdown(
    "A price on an invoice is allowed to differ from the PO by a small amount. **How small is a finance decision**, because too loose lets "
    "overcharges through and too tight floods people with invoices that are fine. Here the limits are fixed, banded by line value, and "
    "**both the percentage and the rupee cap must hold**. This page shows what each choice would have done *before* anything is changed. "
    "The numbers are assumptions for the case study, not real company policy.")

policy = db.effective_policy()
base = config.base_policy()
profiles = policy["profiles"]
active = policy["active_profile"]


def band_table(p: dict) -> pd.DataFrame:
    return pd.DataFrame([{"Line value up to": ("no limit" if b["max_line_value"] is None else f"Rs {b['max_line_value']:,}"),
                          "Max % difference": b["pct"], "Max Rs difference on the line": b["abs_cap"]} for b in p["price_bands"]])


tab1, tab2, tab3, tab4 = st.tabs(["Profiles", "Test on my runs", "Test on a synthetic quarter", "Change log"])

with tab1:
    cols = st.columns(len(profiles))
    for col, (name, p) in zip(cols, profiles.items()):
        with col:
            st.markdown(f"**{p['label']}**" + ("  ✅ active" if name == active else ""))
            ui.show_df(band_table(p))
            st.caption(f"Quantity over PO allowed: {p['qty_over_pct']}%  |  Extra freight allowed: Rs {p['freight_over_abs']}")
    st.divider()
    st.subheader("Change the active profile")
    choice = st.selectbox("Profile", list(profiles), index=list(profiles).index(active), format_func=lambda n: profiles[n]["label"])
    approver = st.text_input("Approved by (finance)", placeholder="Name of the finance approver")
    st.caption("In a real deployment this is a finance sign-off. Here the name is recorded in the change log.")
    if st.button("Apply profile", disabled=(choice == active or not approver.strip())):
        ov = db.get_setting("policy_overrides", {}) or {}
        ov["active_profile"] = choice
        db.set_setting("policy_overrides", ov)
        db.log_policy_change(f"Active profile changed from {profiles[active]['label']} to {profiles[choice]['label']}. Approved by {approver.strip()}.")
        st.success("Applied. New runs use it. Past runs keep the decision they were made with.")
        st.rerun()

    st.subheader("Edit the custom profile")
    cust = copy.deepcopy(profiles["custom"])
    new_bands = []
    for i, b in enumerate(cust["price_bands"]):
        c = st.columns(3)
        mv = c[0].number_input(f"Band {i + 1}: line value up to (Rs, 0 = no limit)", value=int(b["max_line_value"] or 0), step=1000, key=f"mv{i}")
        pct = c[1].number_input(f"Band {i + 1}: max %", value=float(b["pct"]), step=0.25, key=f"pct{i}")
        cap = c[2].number_input(f"Band {i + 1}: max Rs on the line", value=float(b["abs_cap"]), step=50.0, key=f"cap{i}")
        new_bands.append({"max_line_value": (mv or None), "pct": pct, "abs_cap": cap})
    c = st.columns(2)
    qo = c[0].number_input("Quantity over PO allowed (%)", value=float(cust["qty_over_pct"]), step=0.5)
    fo = c[1].number_input("Extra freight allowed (Rs)", value=float(cust["freight_over_abs"]), step=50.0)
    approver2 = st.text_input("Approved by (finance) ", key="ap2", placeholder="Name of the finance approver")
    if st.button("Save custom profile", disabled=not approver2.strip()):
        ov = db.get_setting("policy_overrides", {}) or {}
        ov["custom_profile"] = {"label": "Custom", "price_bands": new_bands, "qty_over_pct": qo, "freight_over_abs": fo}
        db.set_setting("policy_overrides", ov)
        db.log_policy_change(f"Custom profile edited (bands {[(b['max_line_value'], b['pct'], b['abs_cap']) for b in new_bands]}, qty over {qo}%, freight over Rs {fo}). Approved by {approver2.strip()}.")
        st.success("Saved. Select 'Custom' above and apply it to use it.")
        st.rerun()

with tab2:
    rows = db.run_lines_all()
    if not rows:
        st.info("No priced invoice lines stored yet. Process some invoices first.")
    else:
        st.write(f"{len(rows)} real price line(s) from past runs. Choose a profile to re-judge them.")
        pick = st.selectbox("Profile to test", list(profiles), format_func=lambda n: profiles[n]["label"], key="simp")
        res = tolerance.simulate(rows, profiles[pick])
        c = st.columns(3)
        c[0].metric("Lines passed", res["auto_pass"])
        c[1].metric("Lines sent to a person", res["sent_to_human"])
        c[2].metric("Overbilling that would pass", f"Rs {res['overbilling_passed']:,.2f}")
        show = [{"Run": r["run_id"], "Invoice": r["invoice_number"], "Item": r["item_id"], "Line value": f"{float(r['line_value']):,.2f}",
                 "Variance %": f"{float(r['var_pct']):+.2f}", "Variance Rs": f"{float(r['var_abs']):+.2f}",
                 "Allowed": f"{r['band_pct']}% / Rs {r['band_cap']}", "Decision under this profile": "pass" if r["within_tol_new"] else "FLAG",
                 "Decision when it ran": "pass" if int(r["within_tol"]) else "FLAG"} for r in res["detail"]]
        ui.show_df(pd.DataFrame(show))
        st.caption("Only a handful of demo lines exist, so this is an illustration. The synthetic quarter next to it has enough lines to compare profiles.")

with tab3:
    st.write("A made-up quarter of price lines where we *know* which ones are really overcharged, so profiles can be compared fairly. "
             "Mix: 60% exact, 20% rounding noise, 12% real small overcharge (1-4%), 8% large overcharge (6-20%). These shares are assumptions.")
    c = st.columns(2)
    n = c[0].slider("Lines in the quarter", 50, 1000, 300, 50)
    seed = c[1].number_input("Random seed", value=7, step=1)
    review_cost = st.number_input("Cost of a person handling one flagged line (Rs)", value=150, step=25,
                                  help="Assumption. Finance should replace it with the real cost of AP time per exception.")
    pop = tolerance.synthetic_population(n, int(seed))
    rec = tolerance.recommend(policy, pop, review_cost)
    table = []
    for name, p in profiles.items():
        s = tolerance.evaluate_population(pop, p)
        table.append({"Profile": p["label"], "Sent to a person": f"{s['sent_to_human']} ({100 - s['touchless_pct']:.0f}%)",
                      "Clean lines flagged by mistake": s["false_flags"], "Large overcharges let through": s["large_overcharges_passed"],
                      "Overbilling let through (Rs)": f"{float(s['overbilling_passed']):,.0f}", "...as % of spend": f"{s['overbilling_pct_of_spend']:.3f}%",
                      "Total cost (Rs)": f"{float(rec['scores'][name]['total_cost']):,.0f}"})
    ui.show_df(pd.DataFrame(table))
    st.info(f"**Suggestion: {profiles[rec['profile']]['label']}.** It {rec['reason']}. "
            "This is a recommendation only. **Finance must approve any change**; the system never changes a tolerance by itself.")
    with st.expander("Why not learn the tolerance from history automatically?"):
        st.write("Because the history contains the very mistakes you are trying to catch. A system that learns 'what gets approved' will slowly learn to approve "
                 "overcharges. So the limits stay fixed and visible, and the system only *recommends* with evidence, as above.")

with tab4:
    log = db.policy_log()
    if log:
        ui.show_df(pd.DataFrame(log).rename(columns={"ts": "When", "note": "Change"}))
    else:
        st.caption("No changes yet.")
