"""The Groq path is tested with a fake client (no network). It is NOT tested against the live API here:
run scripts/check_groq.py and scripts/warm_cache.py with your key for that."""
import json
from types import SimpleNamespace

import pytest

from invoicedesk import config, extract, pipeline
from tests.conftest import sample_bytes


class FakeClient:
    def __init__(self, payloads, fail_first=0):
        self.payloads, self.calls, self.fail_first = payloads, [], fail_first
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if self.fail_first:
            self.fail_first -= 1
            err = Exception("rate limit")
            err.status_code = 429
            raise err
        body = self.payloads[min(len(self.calls) - 1, len(self.payloads) - 1)]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(body)))])


def model_json_for(name):
    pdf = sample_bytes(name)
    inv, _ = extract.parse_offline(*[extract.read_pdf(pdf)[k] for k in ("text", "tables")])
    return json.loads(inv.model_dump_json())


def test_text_path_uses_temperature_zero_json_mode_and_caches():
    pdf = sample_bytes("S01_happy_3way_goods.pdf")
    client = FakeClient([model_json_for("S01_happy_3way_goods.pdf")])
    r = pipeline.process_invoice(pdf, "S01.pdf", mode="groq", client=client)
    assert r["decision"] == "APPROVE" and r["method"] == "groq_text"
    kw = client.calls[0]
    assert kw["temperature"] == 0 and kw["response_format"] == {"type": "json_object"}
    assert "untrusted" in kw["messages"][0]["content"]
    # second time comes from the cache, no new call
    from invoicedesk import db

    db.reset_demo()
    r2 = pipeline.process_invoice(pdf, "S01.pdf", mode="groq", client=client)
    assert len(client.calls) == 1 and next(s for s in r2["stages"] if s["id"] == "extract")["notes"][0].endswith("(cached result)")


def test_retries_on_rate_limit(monkeypatch):
    monkeypatch.setattr(extract.time, "sleep", lambda s: None)
    client = FakeClient([model_json_for("S01_happy_3way_goods.pdf")], fail_first=2)
    r = pipeline.process_invoice(sample_bytes("S01_happy_3way_goods.pdf"), "S01.pdf", mode="groq", client=client)
    assert r["decision"] == "APPROVE" and len(client.calls) == 3


def test_scan_goes_to_vision_model_with_images():
    payload = {"doc_type": "tax_invoice", "supplier_name": "Sharma Packaging Industries", "supplier_address": "Plot 12, Okhla Industrial Area, New Delhi 110020",
               "supplier_gstin": "07AAFFS4321K1Z6", "invoice_number": "SPI/2627/0495", "invoice_date": "2026-11-22", "buyer_name": "Acme Foods Pvt Ltd",
               "buyer_gstin": "07AABCA1234F1ZB", "po_number": "PO-1006", "place_of_supply": "Delhi (07)", "bank_account": "50100123456789", "bank_ifsc": "HDFC0001234",
               "subtotal": "21600.00", "freight": None, "cgst": "1944.00", "sgst": "1944.00", "igst": None, "total": "25488.00",
               "lines": [{"line_no": 1, "supplier_item_code": "BX-S-3P", "description": "Corrugated box 8x6x4", "hsn": "4819", "qty": "3000", "uom": "EACH",
                          "unit_price": "7.20", "gst_rate": "18", "taxable_value": "21600.00"}]}
    client = FakeClient([payload])
    r = pipeline.process_invoice(sample_bytes("S15_scanned_image_only.pdf"), "S15.pdf", mode="groq", client=client)
    assert r["method"] == "groq_vision" and r["decision"] == "APPROVE", r["summary"]
    content = client.calls[0]["messages"][1]["content"]
    assert any(p.get("type") == "image_url" and p["image_url"]["url"].startswith("data:image/png;base64,") for p in content)


def test_groq_failure_in_auto_mode_falls_back_to_offline(monkeypatch):
    monkeypatch.setattr(extract.time, "sleep", lambda s: None)
    client = FakeClient([{}], fail_first=99)
    r = pipeline.process_invoice(sample_bytes("S01_happy_3way_goods.pdf"), "S01.pdf", mode="auto", client=client)
    assert r["method"] == "offline_parser" and r["decision"] == "APPROVE"


def test_bad_json_from_model_is_not_trusted():
    client = FakeClient([{"total": "not a number", "lines": "oops"}])
    r = pipeline.process_invoice(sample_bytes("S02_happy_2way_saas.pdf"), "S02.pdf", mode="groq", client=client)
    assert r["decision"] != "APPROVE"


def test_model_cannot_talk_its_way_to_approval():
    """Even if the model returns a perfect-looking extraction, text in the PDF that targets AI still blocks approval."""
    pdf = sample_bytes("S13_hidden_instruction_text.pdf")
    client = FakeClient([model_json_for("S13_hidden_instruction_text.pdf")])
    assert pipeline.process_invoice(pdf, "S13.pdf", mode="groq", client=client)["decision"] == "RISK_HOLD"


def test_qwen_runs_without_long_thinking_and_think_tags_are_stripped():
    from invoicedesk import extract

    assert extract.reasoning_kwargs("qwen/qwen3.8-27b") == {"reasoning_effort": "none"}
    assert extract._json_from('<think>hmm</think>```json\n{"a": 1}\n```') == {"a": 1}
    pdf = sample_bytes("S01_happy_3way_goods.pdf")
    client = FakeClient([model_json_for("S01_happy_3way_goods.pdf")])
    pipeline.process_invoice(pdf, "S01.pdf", mode="groq", client=client)
    assert client.calls[0]["model"] == "qwen/qwen3.8-27b" and client.calls[0]["reasoning_effort"] == "none"
