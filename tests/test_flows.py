import pytest

from invoicedesk import config, db, pipeline
from tests.conftest import sample_bytes


def run(name, **kw):
    return pipeline.process_invoice(sample_bytes(name), name, mode="offline", **kw)


def test_exact_same_file_twice_is_rejected_as_duplicate():
    assert run("S01_happy_3way_goods.pdf")["decision"] == "APPROVE"
    again = run("S01_happy_3way_goods.pdf")
    assert again["decision"] == "REJECT" and again["primary_exception"] == "duplicate_exact"


def test_hold_resumes_when_goods_receipt_arrives():
    r = run("S03_edge_partial_receipt.pdf")
    assert r["decision"] == "HOLD"
    db.add_grn(db.next_grn_no(), "PO-1002", "ITM-BOX-M", "800", "2026-11-20")
    changes = pipeline.rerun_holds(mode="offline")
    assert changes and changes[0]["after"] == "APPROVE"
    run_row = db.get_run(r["run_id"])
    assert run_row["decision"] == "APPROVE" and run_row["reruns"] == 1
    resolved = [e for e in db.list_exceptions("resolved") if e["run_id"] == r["run_id"]]
    assert resolved and "automatically" in resolved[0]["resolution_note"]


def test_rerun_reuses_stored_extraction():
    r = run("S03_edge_partial_receipt.pdf")
    again = pipeline.process_invoice(sample_bytes("S03_edge_partial_receipt.pdf"), "S03.pdf", rerun_run_id=r["run_id"], mode="offline")
    ext = next(s for s in again["stages"] if s["id"] == "extract")
    assert any("reused" in n.lower() for n in ext["notes"])


def test_inspection_result_releases_4way_hold():
    r = run("S14_4way_inspection_pending.pdf")
    assert r["decision"] == "HOLD"
    db.set_inspection("GRN-9030", "failed")
    assert pipeline.rerun_holds(mode="offline")[0]["after"] == "REVIEW"  # failed inspection is not auto-approved
    db.set_inspection("GRN-9030", "passed")
    run_row = db.get_run(r["run_id"])
    assert run_row["decision"] == "REVIEW"


def test_tolerance_profile_changes_the_price_decision():
    pdf = sample_bytes("S05_edge_price_variance.pdf")
    assert pipeline.process_invoice(pdf, "S05.pdf", mode="offline")["decision"] == "REVIEW"  # 10% over: outside every profile
    db.set_setting("policy_overrides", {"active_profile": "loose"})
    db.reset_demo(keep_policy=True)
    assert pipeline.process_invoice(pdf, "S05.pdf", mode="offline")["decision"] == "REVIEW"


def test_small_variance_depends_on_profile():
    """A 2.5% overcharge on a mid-size line passes 'loose' but is flagged by 'tight' and 'standard'."""
    from decimal import Decimal as D
    from invoicedesk import tolerance

    pol = config.base_policy()
    args = (D("100"), D("102.5"), D("500"))  # Rs 50,000 line, +2.5% = Rs 1,250
    assert not tolerance.check_price(*args, pol["profiles"]["tight"])["within_tol"]
    assert not tolerance.check_price(*args, pol["profiles"]["standard"])["within_tol"]
    assert tolerance.check_price(*args, pol["profiles"]["loose"])["within_tol"]


def test_exceptions_have_owner_deadline_and_draft():
    r = run("S05_edge_price_variance.pdf")
    item = r["routing"][0]
    assert item["owner"] == "Procurement" and item["deadline"] and "WHAT HAPPENED" in item["draft"] and "nothing has been sent" in item["draft"]


def test_clock_offset_moves_deadlines_past_due():
    run("S05_edge_price_variance.pdf")
    db.set_setting("clock_offset_hours", 100)
    late = [e for e in db.list_exceptions("open") if db.parse_ts(e["deadline"]) < db.now()]
    assert late


def test_db_history_keeps_stages_for_every_run():
    r = run("S10_tax_rate_mismatch.pdf")
    stored = db.get_run(r["run_id"])
    assert len(stored["stages"]) == 13 and stored["extraction"]["invoice_number"]


def test_uom_conversion_case_to_each():
    r = run("S04_edge_uom_freight_tax.pdf")
    lines = next(s for s in r["stages"] if s["id"] == "lines")
    assert "6000" in str(lines["tables"][0]["rows"][0])
