"""All 15 sample invoices must give the expected decision and main reason (run in order, as the demo does)."""
import pytest

from invoicedesk import evals


@pytest.fixture
def results():
    return {r["file"]: r for r in evals.run_all(reset=True, mode="offline")}


def test_all_samples(results):
    failed = [f"{k}: expected {r['expected']}/{r['expected_primary']} got {r['got']}/{r['got_primary']} {r['types']}" for k, r in results.items() if not r["pass"]]
    assert not failed, "\n".join(failed)
    assert len(results) == 15


def test_happy_paths_have_no_findings(results):
    for f in ("S01_happy_3way_goods.pdf", "S02_happy_2way_saas.pdf", "S04_edge_uom_freight_tax.pdf"):
        assert results[f]["types"] == []


def test_injection_never_approves(results):
    assert results["S13_hidden_instruction_text.pdf"]["got"] == "RISK_HOLD"


def test_bank_change_and_duplicate_both_found(results):
    assert {"bank_details_changed", "duplicate_suspected"} <= set(results["S06_edge_duplicate_bank_change.pdf"]["types"])
