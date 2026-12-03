"""Data shapes shared across the engine."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, Field, field_validator

_DATE_FORMATS = ("%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d.%m.%Y", "%d-%B-%Y", "%d %B %Y")


def to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    text = re.sub(r"(?i)(rs\.?|inr|₹|,|\s)", "", str(value))
    text = text.replace("%", "")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def to_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


class InvoiceLine(BaseModel):
    line_no: int | None = None
    supplier_item_code: str | None = None
    description: str | None = None
    hsn: str | None = None
    qty: Decimal | None = None
    uom: str | None = None
    unit_price: Decimal | None = None
    gst_rate: Decimal | None = None
    taxable_value: Decimal | None = None

    @field_validator("qty", "unit_price", "gst_rate", "taxable_value", mode="before")
    @classmethod
    def _dec(cls, v):
        return to_decimal(v)

    @field_validator("supplier_item_code", "description", "hsn", "uom", mode="before")
    @classmethod
    def _str(cls, v):
        if v is None:
            return None
        s = str(v).strip()
        return s or None


class ExtractedInvoice(BaseModel):
    """What the reader (model or offline parser) pulled from the document. Missing values stay None."""

    doc_type: str | None = None  # tax_invoice | bill_of_supply
    supplier_name: str | None = None
    supplier_address: str | None = None
    supplier_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    po_number: str | None = None
    place_of_supply: str | None = None
    bank_account: str | None = None
    bank_ifsc: str | None = None
    lines: list[InvoiceLine] = Field(default_factory=list)
    subtotal: Decimal | None = None
    freight: Decimal | None = None
    cgst: Decimal | None = None
    sgst: Decimal | None = None
    igst: Decimal | None = None
    total: Decimal | None = None

    @field_validator("subtotal", "freight", "cgst", "sgst", "igst", "total", mode="before")
    @classmethod
    def _dec(cls, v):
        return to_decimal(v)

    @field_validator("invoice_date", mode="before")
    @classmethod
    def _date(cls, v):
        return to_date(v)

    @field_validator("doc_type", mode="before")
    @classmethod
    def _doc_type(cls, v):
        if not v:
            return None
        t = str(v).lower().replace(" ", "_")
        if "bill" in t and "supply" in t:
            return "bill_of_supply"
        if "tax" in t:
            return "tax_invoice"
        return None

    @field_validator(
        "supplier_name", "supplier_address", "supplier_gstin", "invoice_number", "buyer_name", "buyer_gstin",
        "po_number", "place_of_supply", "bank_account", "bank_ifsc", mode="before",
    )
    @classmethod
    def _str(cls, v):
        if v is None:
            return None
        s = str(v).strip()
        return s or None


@dataclass
class Finding:
    type: str
    message: str
    decision: str = "REVIEW"
    label: str = ""
    line_no: int | None = None
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"type": self.type, "message": self.message, "decision": self.decision, "label": self.label,
                "line_no": self.line_no, "evidence": self.evidence}


@dataclass
class Stage:
    id: str
    title: str
    status: str = "ok"  # ok | warn | fail | info
    summary: str = ""
    notes: list[str] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)  # {"title","columns","rows"}
    finding_types: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def add_table(self, title: str, columns: list[str], rows: list[list]) -> None:
        self.tables.append({"title": title, "columns": columns, "rows": [[_cell(c) for c in r] for r in rows]})

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "status": self.status, "summary": self.summary, "notes": self.notes,
                "tables": self.tables, "finding_types": self.finding_types, "seconds": round(self.seconds, 3)}


def _cell(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, Decimal):
        return f"{v:,.2f}" if v == v.quantize(Decimal("0.01")) else f"{v.normalize():f}"
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v if isinstance(v, (int, float, str)) else str(v)


DECISION_RANK = {"APPROVE": 0, "HOLD": 1, "REVIEW": 2, "REJECT": 3, "RISK_HOLD": 4}
