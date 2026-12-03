from decimal import Decimal as D

from invoicedesk import config, gstin, tolerance
from invoicedesk.models import ExtractedInvoice, to_date, to_decimal

STD = config.base_policy()["profiles"]["standard"]


def test_gstin_checksum_and_state():
    assert gstin.is_valid("07AAFFS4321K1Z6")
    assert not gstin.is_valid("07AAFFS4321K1Z7")  # wrong check character
    assert not gstin.is_valid("7AAFFS4321K1Z6")  # wrong length
    assert gstin.state_code("27AAHFM5566D1Z6") == "27"


def test_money_and_dates_parse():
    assert to_decimal("Rs. 1,20,000.50") == D("120000.50")
    assert to_date("15-Nov-2026").isoformat() == "2026-11-15"
    assert to_date("2026-11-19").isoformat() == "2026-11-19"
    assert to_decimal("") is None


def test_missing_values_stay_none():
    inv = ExtractedInvoice.model_validate({"supplier_name": " X ", "invoice_date": "not a date"})
    assert inv.supplier_name == "X" and inv.invoice_date is None and inv.total is None


def test_both_percent_and_rupee_cap_must_hold():
    # Rs 5,000 line, standard band is 3% / Rs 250. 3% of 5000 = 150 -> pass; 5% = 250 but pct fails
    assert tolerance.check_price(D("50"), D("51.5"), D("100"), STD)["within_tol"]
    assert not tolerance.check_price(D("50"), D("52.6"), D("100"), STD)["within_tol"]
    # Rs 10 lakh line: 1% would be Rs 10,000 but the cap is Rs 2,500 -> must fail
    c = tolerance.check_price(D("1000"), D("1005"), D("1000"), STD)
    assert c["pct_ok"] and not c["abs_ok"] and not c["within_tol"]


def test_band_edges():
    assert tolerance.band_for(STD, D("10000"))["pct"] == 3.0
    assert tolerance.band_for(STD, D("10000.01"))["pct"] == 2.0
    assert tolerance.band_for(STD, D("100001"))["pct"] == 1.0


def test_profiles_order_by_strictness_on_synthetic_quarter():
    pol = config.base_policy()
    pop = tolerance.synthetic_population(300, 7)
    sc = {k: tolerance.evaluate_population(pop, v) for k, v in pol["profiles"].items()}
    assert sc["tight"]["sent_to_human"] >= sc["standard"]["sent_to_human"] >= sc["loose"]["sent_to_human"]
    assert sc["tight"]["overbilling_passed"] <= sc["standard"]["overbilling_passed"] <= sc["loose"]["overbilling_passed"]
    assert tolerance.recommend(pol, pop)["profile"] in pol["profiles"]


def test_synthetic_population_is_reproducible():
    a = tolerance.synthetic_population(50, 3)
    b = tolerance.synthetic_population(50, 3)
    assert [r["inv_price_po"] for r in a] == [r["inv_price_po"] for r in b]
