"""The checks. Plain code, no model. Every stage returns a Stage (what to show on screen) and adds Findings.

Decision logic lives here and in pipeline.py. The language model only reads the document (extract.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from rapidfuzz import fuzz

from . import db, gstin as gst, tolerance
from .models import ExtractedInvoice, Finding, Stage, to_date
from .routing import make_finding

D = Decimal
ZERO = D("0")


def money(v) -> str:
    return f"Rs {D(str(v)):,.2f}"


def _d(v) -> Decimal:
    return D(str(v)) if v not in (None, "") else ZERO


@dataclass
class Ctx:
    pdf_bytes: bytes
    filename: str
    sha: str
    policy: dict
    profile: dict
    run_id: int | None = None
    raw_text: str = ""
    n_pages: int = 0
    ext: dict = field(default_factory=dict)
    inv: ExtractedInvoice | None = None
    reused_extraction: bool = False
    findings: list[Finding] = field(default_factory=list)
    vendor: dict | None = None
    vendor_by: str = ""
    po_no: str | None = None
    po_used: dict | None = None
    po_latest: dict | None = None
    po_lines_used: list[dict] = field(default_factory=list)
    po_lines_latest: list[dict] = field(default_factory=list)
    match_mode: str | None = None
    matched: list[dict] = field(default_factory=list)
    price_rows: list[dict] = field(default_factory=list)
    skip_tax: bool = False
    stop: str | None = None
    facts: dict = field(default_factory=dict)

    @property
    def buyer_state(self) -> str:
        return self.policy["buyer"]["state_code"]


def add(ctx: Ctx, st: Stage, type_: str, message: str, line_no: int | None = None, **evidence) -> Finding:
    f = make_finding(type_, message, line_no, **evidence)
    ctx.findings.append(f)
    if type_ not in st.finding_types:
        st.finding_types.append(type_)
    return f


def mask(acct: str | None) -> str:
    return "none" if not acct else ("*" * max(len(acct) - 4, 0)) + acct[-4:]


# ============================================================================= 1. intake
def st_intake(ctx: Ctx) -> Stage:
    st = Stage("intake", "1. Receive the file")
    st.summary = f"{ctx.filename}: {ctx.n_pages} page(s), {len(ctx.pdf_bytes) / 1024:.0f} KB"
    st.add_table("File facts", ["Item", "Value"], [
        ["File name", ctx.filename], ["Pages", ctx.n_pages], ["SHA-256 (first 16)", ctx.sha[:16]],
        ["Text layer", "yes" if len(re.findall(r"[A-Za-z0-9]", ctx.raw_text)) >= 40 else "no (scan)"],
    ])
    return st


# ============================================================================= 2. extract
def st_extract(ctx: Ctx) -> Stage:
    from .extract import evidence_rows

    st = Stage("extract", "2. Read the invoice")
    ext = ctx.ext
    if ctx.reused_extraction:
        st.notes.append("Re-run: reused the fields read the first time, so the reader is not called again.")
    if ext.get("method"):
        how = {"offline_parser": "offline template parser", "groq_text": f"Groq text model ({ext.get('model')})",
               "groq_vision": f"Groq vision model ({ext.get('model')})"}.get(ext["method"], ext["method"])
        st.notes.append(f"Reader: {how}" + (" (cached result)" if ext.get("cached") else ""))
    for w in ext.get("warnings", []):
        st.notes.append(w)
    inv = ctx.inv
    if inv is None or (not inv.lines and inv.total is None):
        why = ext.get("error") or "No line items or total could be read."
        add(ctx, st, "extraction_failed", why)
        st.summary = "Could not read this invoice."
        ctx.stop = "The invoice could not be read, so no checks can run."
        return st
    if not inv.lines:
        add(ctx, st, "extraction_failed", "No line-item table could be read from the invoice.")
        ctx.stop = "No line items were read."
        st.summary = "Header read but no line items found."
        return st
    st.summary = f"Read {len(inv.lines)} line(s); invoice {inv.invoice_number or '(no number)'} total {money(inv.total) if inv.total is not None else 'not found'}"
    st.add_table("Header fields", ["Field", "Value", "Status"], evidence_rows(inv))
    st.add_table("Line items", ["#", "Supplier code", "Description", "HSN", "Qty", "Unit", "Rate", "GST %", "Taxable"],
                 [[i + 1, l.supplier_item_code, l.description, l.hsn, l.qty, l.uom, l.unit_price, l.gst_rate, l.taxable_value]
                  for i, l in enumerate(inv.lines)])
    return st


# ============================================================================= 3. risk screen (before trusting anything)
def st_risk(ctx: Ctx) -> Stage:
    st = Stage("risk", "3. Safety screen")
    inv = ctx.inv
    rows = []
    # exact same file already processed
    prior = db.find_run_by_sha(ctx.sha, ctx.run_id)
    if prior:
        add(ctx, st, "duplicate_exact", f"This exact file was already processed as run #{prior['id']} ({prior['filename']}, {prior['decision']}).",
            earlier_run=prior["id"])
        rows.append(["Same file seen before", f"YES - run #{prior['id']}"])
        ctx.stop = "This exact file has already been processed."
    else:
        rows.append(["Same file seen before", "no"])
    # text aimed at an AI reader
    pats = ctx.policy.get("injection_patterns", [])
    blobs = [ctx.raw_text]
    if inv:
        blobs += [inv.supplier_name or "", inv.supplier_address or "", inv.buyer_name or ""] + [l.description or "" for l in inv.lines]
    hits = []
    for blob in blobs:
        for p in pats:
            m = re.search(p, blob or "", re.I)
            if m:
                hits.append(m.group(0))
    hits = sorted(set(h.lower() for h in hits))
    if hits:
        add(ctx, st, "prompt_injection", "The document contains text that tries to instruct an automated reviewer: " + "; ".join(f'"{h}"' for h in hits[:3]),
            matched=hits[:5])
        rows.append(["Text aimed at an AI reader", "YES - " + ", ".join(hits[:3])])
        ctx.stop = ctx.stop or "Text aimed at an AI reader was found, so the invoice is held without further automated processing."
    else:
        rows.append(["Text aimed at an AI reader", "none found" + ("" if ctx.raw_text.strip() else " (scan: only extracted fields were scanned)")])
    st.add_table("Screen results", ["Check", "Result"], rows)
    st.summary = "Problem found" if st.finding_types else "Clean"
    st.notes.append("The reader's output is treated as data. The rules below decide; nothing the document says can change a rule.")
    return st


# ============================================================================= 4. vendor
def _norm_name(n: str | None) -> str:
    return re.sub(r"\b(pvt|private|ltd|limited|llp|llc|inc)\b\.?", "", (n or "").lower()).replace(".", " ").strip()


def st_vendor(ctx: Ctx) -> Stage:
    st = Stage("vendor", "4. Who is the vendor?")
    inv = ctx.inv
    rows = []
    v = None
    if inv.supplier_gstin:
        v = db.vendor_by_gstin(inv.supplier_gstin)
        if v:
            ctx.vendor_by = "GSTIN"
    best = None
    for cand in db.all_vendors():
        a, b = _norm_name(inv.supplier_name), _norm_name(cand["name"])
        scores = (fuzz.token_sort_ratio(a, b), fuzz.ratio(a, b))
        if best is None or sum(scores) > sum(best[1]):
            best = (cand, scores)
    if not v and not inv.supplier_gstin and best and best[1][0] >= 95 and best[1][1] >= 95:
        v = best[0]
        ctx.vendor_by = "name (GSTIN was missing on the invoice)"
        st.notes.append("GSTIN missing on the invoice; vendor identified by an exact name match instead.")
    ctx.vendor = v
    if v:
        rows += [["Matched vendor", f"{v['vendor_id']} - {v['name']}"], ["Matched by", ctx.vendor_by], ["GST status", v["gst_status"]],
                 ["Approved", v["approved"]]]
        if v["approved"].lower() != "yes":
            add(ctx, st, "vendor_not_approved", f"{v['name']} is not an approved vendor in the vendor master.", vendor_id=v["vendor_id"])
        acct = re.sub(r"\D", "", inv.bank_account or "")
        if acct and acct != re.sub(r"\D", "", v["bank_account"] or ""):
            add(ctx, st, "bank_details_changed",
                f"Invoice asks for payment to account {mask(acct)} (IFSC {inv.bank_ifsc or 'n/a'}); the vendor master has {mask(v['bank_account'])} (IFSC {v['ifsc']}).",
                invoice_account=mask(acct), master_account=mask(v["bank_account"]), invoice_ifsc=inv.bank_ifsc, master_ifsc=v["ifsc"])
            rows.append(["Bank account", f"DIFFERENT: invoice {mask(acct)} vs master {mask(v['bank_account'])}"])
        else:
            rows.append(["Bank account", "matches vendor master" if acct else "not on invoice"])
    else:
        look = ""
        ev = {}
        if best and best[1][0] >= 90 and best[1][1] >= 85:
            look = f" The name is very close to existing vendor {best[0]['name']} ({best[0]['vendor_id']}), which can be a look-alike."
            ev = {"close_to": best[0]["name"], "scores": list(best[1])}
        add(ctx, st, "unknown_vendor",
            f"No vendor in the master matches GSTIN {inv.supplier_gstin or '(missing)'} / name {inv.supplier_name or '(missing)'}." + look, **ev)
        rows.append(["Matched vendor", "NONE"])
    st.add_table("Vendor check", ["Check", "Result"], rows)
    st.summary = f"{v['name']} ({ctx.vendor_by})" if v else "Vendor not found"
    ctx.facts["vendor_id"] = v["vendor_id"] if v else None
    return st


# ============================================================================= 5. duplicates against the ledger
def _norm_inv(n: str | None) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", n or "").upper()


def st_duplicates(ctx: Ctx) -> Stage:
    st = Stage("dups", "5. Seen this invoice before?")
    inv = ctx.inv
    rows = []
    cands = db.ledger_candidates(inv.supplier_gstin or (ctx.vendor or {}).get("gstin"), inv.supplier_name, ctx.run_id)
    for c in cands:
        same_no = _norm_inv(c["invoice_number"]) == _norm_inv(inv.invoice_number) and bool(inv.invoice_number)
        same_total = c["total"] is not None and inv.total is not None and _d(c["total"]) == inv.total
        same_date = c["invoice_date"] == (inv.invoice_date.isoformat() if inv.invoice_date else None)
        same_bank = re.sub(r"\D", "", c["bank_account"] or "") == re.sub(r"\D", "", inv.bank_account or "")
        near_total = (c["total"] is not None and inv.total and _d(c["total"]) and abs(_d(c["total"]) - inv.total) / inv.total <= D("0.005"))
        d1, d2 = to_date(c["invoice_date"]), inv.invoice_date
        near_date = bool(d1 and d2 and abs((d1 - d2).days) <= 30)
        same_po = bool(c["po_number"] and inv.po_number and c["po_number"].upper() == inv.po_number.upper())
        verdict = "different"
        if same_no and same_total and same_date and same_bank:
            verdict = "EXACT duplicate"
            add(ctx, st, "duplicate_exact", f"Same vendor, invoice number, date, total and bank as run #{c['id']}.", earlier_run=c["id"])
            ctx.stop = ctx.stop or "Exact duplicate of an invoice already in the ledger."
        elif same_no:
            verdict = "SAME NUMBER, details differ"
            diffs = [n for n, ok in (("total", same_total), ("date", same_date), ("bank", same_bank)) if not ok]
            add(ctx, st, "duplicate_suspected",
                f"Invoice number {inv.invoice_number} was already processed in run #{c['id']}, but the {', '.join(diffs)} differ.",
                earlier_run=c["id"], differs=diffs)
        elif same_po and near_total and near_date:
            verdict = "LOOKS LIKE a re-bill"
            add(ctx, st, "duplicate_suspected",
                f"Run #{c['id']} (invoice {c['invoice_number']}) is for the same PO, within 0.5% of this total and within 30 days.",
                earlier_run=c["id"])
        rows.append([c["id"], c["invoice_number"], c["invoice_date"], c["total"], c["decision"], verdict])
    st.add_table("Earlier invoices from this vendor", ["Run", "Invoice no.", "Date", "Total", "Decision", "Comparison"], rows)
    st.summary = ("Possible duplicate found" if st.finding_types else
                  (f"Compared with {len(cands)} earlier invoice(s): no match" if cands else "No earlier invoices from this vendor"))
    return st


# ============================================================================= 6. document checks (GST invoice rules, arithmetic)
def st_document(ctx: Ctx) -> Stage:
    st = Stage("document", "6. Is the document complete and consistent?")
    inv = ctx.inv
    v = ctx.vendor
    gst_status = (v or {}).get("gst_status", "registered")
    tax_doc = gst_status == "registered"
    rows: list[list] = []
    hard_missing: list[str] = []
    review_missing: list[str] = []

    def hard(name, ok, extra=""):
        rows.append([name, "must have", "ok" if ok else "MISSING" + (f" ({extra})" if extra else "")])
        if not ok:
            hard_missing.append(name + (f" ({extra})" if extra else ""))

    def review(name, ok, extra=""):
        rows.append([name, "should have", "ok" if ok else "MISSING" + (f" ({extra})" if extra else "")])
        if not ok:
            review_missing.append(name + (f" ({extra})" if extra else ""))

    hard("Supplier name", bool(inv.supplier_name))
    hard("Supplier address", bool(inv.supplier_address))
    if tax_doc:
        hard("Supplier GSTIN", bool(inv.supplier_gstin))
    num = inv.invoice_number or ""
    num_ok = bool(num) and len(num) <= 16 and re.fullmatch(r"[A-Za-z0-9/\-]+", num) is not None
    hard("Invoice number", num_ok, "" if not num else ("more than 16 characters" if len(num) > 16 else "uses characters not allowed"))
    hard("Invoice date", inv.invoice_date is not None)
    hard("Line descriptions", bool(inv.lines) and all(l.description for l in inv.lines))
    hard("Line quantities", bool(inv.lines) and all(l.qty is not None for l in inv.lines))
    hard("Line taxable values", bool(inv.lines) and all(l.taxable_value is not None or (l.qty and l.unit_price) for l in inv.lines))
    hard("Invoice total", inv.total is not None)
    if tax_doc:
        hard("Tax rate on each line", bool(inv.lines) and all(l.gst_rate is not None for l in inv.lines))
        hard("Tax amount (CGST+SGST or IGST)", any(x is not None for x in (inv.cgst, inv.sgst, inv.igst)))
    review("Document title (tax invoice / bill of supply)", inv.doc_type is not None)
    review("HSN/SAC on each line", bool(inv.lines) and all(l.hsn for l in inv.lines))
    ours = ctx.policy["buyer"]["gstin"]
    if inv.buyer_gstin is None:
        review("Our GSTIN as buyer", False)
    elif inv.buyer_gstin.upper() != ours:
        review("Our GSTIN as buyer", False, f"invoice shows {inv.buyer_gstin}, ours is {ours}")
    else:
        rows.append(["Our GSTIN as buyer", "should have", "ok"])
    sup_state = gst.state_code(inv.supplier_gstin) if inv.supplier_gstin else (v or {}).get("state_code")
    interstate = bool(sup_state and sup_state != ctx.buyer_state)
    if interstate:
        review("Place of supply (needed for inter-state)", bool(inv.place_of_supply))
    if hard_missing:
        add(ctx, st, "missing_hard_field", "Required invoice fields are missing or invalid: " + "; ".join(hard_missing) + ".", fields=hard_missing)
    if review_missing:
        add(ctx, st, "missing_review_field", "Fields that should be present are missing: " + "; ".join(review_missing) + ".", fields=review_missing)

    # GSTIN format and checksum
    if inv.supplier_gstin:
        ok = gst.is_valid(inv.supplier_gstin)
        rows.append(["Supplier GSTIN format + checksum", "check", "ok" if ok else "INVALID"])
        if not ok:
            add(ctx, st, "gstin_invalid", f"Supplier GSTIN {inv.supplier_gstin} fails the format or checksum test.", gstin=inv.supplier_gstin)

    # document type vs vendor registration
    if v:
        if gst_status in ("composition", "unregistered"):
            charged = sum((_d(x) for x in (inv.cgst, inv.sgst, inv.igst)), ZERO)
            if inv.doc_type == "tax_invoice" and charged > 0:
                add(ctx, st, "composition_charged_tax",
                    f"{v['name']} is a {gst_status} vendor and must issue a bill of supply without tax, but this tax invoice charges {money(charged)} GST.",
                    gst_status=gst_status, tax_charged=charged)
                ctx.skip_tax = True
            elif inv.doc_type == "tax_invoice":
                rows.append(["Document type", "check", f"tax invoice from a {gst_status} vendor with no tax charged"])
        elif inv.doc_type == "bill_of_supply":
            add(ctx, st, "doc_type_mismatch", f"{v['name']} is GST-registered but sent a bill of supply instead of a tax invoice.")

    # arithmetic
    tol = _d(ctx.policy["arith_tolerance_abs"])
    arith = []
    for i, l in enumerate(inv.lines, 1):
        if l.qty is not None and l.unit_price is not None and l.taxable_value is not None:
            calc = (l.qty * l.unit_price).quantize(D("0.01"))
            ok = abs(calc - l.taxable_value) <= tol
            arith.append([f"Line {i}: qty x rate", calc, l.taxable_value, "ok" if ok else "MISMATCH"])
            if not ok:
                add(ctx, st, "arithmetic_mismatch", f"Line {i}: {l.qty} x {l.unit_price} = {money(calc)}, invoice shows {money(l.taxable_value)}.", line_no=i)
    line_sum = sum((l.taxable_value if l.taxable_value is not None else (l.qty or ZERO) * (l.unit_price or ZERO) for l in inv.lines), ZERO)
    if inv.subtotal is not None:
        ok = abs(line_sum - inv.subtotal) <= tol
        arith.append(["Sum of lines vs subtotal", line_sum, inv.subtotal, "ok" if ok else "MISMATCH"])
        if not ok:
            add(ctx, st, "arithmetic_mismatch", f"Lines add up to {money(line_sum)} but the subtotal says {money(inv.subtotal)}.")
    if inv.total is not None:
        calc_total = (inv.subtotal if inv.subtotal is not None else line_sum) + _d(inv.freight) + _d(inv.cgst) + _d(inv.sgst) + _d(inv.igst)
        ok = abs(calc_total - inv.total) <= tol
        arith.append(["Subtotal + freight + tax vs total", calc_total, inv.total, "ok" if ok else "MISMATCH"])
        if not ok:
            add(ctx, st, "arithmetic_mismatch", f"Subtotal + freight + tax = {money(calc_total)} but the invoice total says {money(inv.total)}.")
    st.add_table("Required fields", ["Field", "Class", "Status"], rows)
    st.add_table("Arithmetic", ["Check", "Calculated", "On invoice", "Result"], arith)
    st.summary = ("; ".join(sorted(set(st.finding_types))) if st.finding_types else "Complete and consistent")
    return st


# ============================================================================= 7. PO lookup and match mode
def st_po(ctx: Ctx) -> Stage:
    st = Stage("po", "7. Find the purchase order")
    inv = ctx.inv
    ctx.po_no = (inv.po_number or "").strip().upper() or None
    if not ctx.po_no:
        cands = []
        if ctx.vendor:
            codes = {(db.item_map_lookup(ctx.vendor["vendor_id"], l.supplier_item_code) or {}).get("item_id") for l in inv.lines}
            for po in db.open_pos_for_vendor(ctx.vendor["vendor_id"]):
                if codes & {pl["item_id"] for pl in po["lines"]}:
                    cands.append(po["po_number"])
        msg = "The invoice does not quote a PO number."
        if cands:
            msg += f" Open PO(s) for this vendor with the same item: {', '.join(cands)} (a suggestion only; a person must confirm)."
        add(ctx, st, "missing_po", msg, candidates=cands)
        st.summary = "No PO number on the invoice" + (f"; candidates: {', '.join(cands)}" if cands else "")
        return st
    versions = db.po_versions(ctx.po_no)
    if not versions:
        add(ctx, st, "po_not_found", f"PO {ctx.po_no} is not in the PO register.")
        st.summary = f"{ctx.po_no} not found"
        return st
    head_v = versions[0]
    if ctx.vendor and head_v["vendor_id"] != ctx.vendor["vendor_id"]:
        other = db.vendor_by_id(head_v["vendor_id"]) or {}
        add(ctx, st, "vendor_po_mismatch",
            f"PO {ctx.po_no} was raised on {other.get('name', head_v['vendor_id'])}, but the invoice is from {ctx.vendor['name']}.",
            po_vendor=head_v["vendor_id"], invoice_vendor=ctx.vendor["vendor_id"])
    inv_date = inv.invoice_date
    eligible = [v for v in versions if inv_date and to_date(v["valid_from"]) <= inv_date]
    if inv_date and not eligible:
        used = versions[0]
        add(ctx, st, "invoice_before_po", f"Invoice is dated {inv_date.isoformat()}, before PO {ctx.po_no} took effect on {used['valid_from']}.",
            po_valid_from=used["valid_from"])
    else:
        used = eligible[-1] if eligible else versions[-1]
    ctx.po_used, ctx.po_latest = used, versions[-1]
    ctx.po_lines_used = db.po_lines(ctx.po_no, int(used["version"]))
    ctx.po_lines_latest = db.po_lines(ctx.po_no, int(versions[-1]["version"]))
    cat = used["category"]
    ctx.match_mode = ctx.policy["match_mode_by_category"].get(cat, "3-way")
    st.add_table("PO versions", ["PO", "Version", "Valid from", "Category", "Used for this invoice"],
                 [[v["po_number"], v["version"], v["valid_from"], v["category"], "YES" if v is used else ""] for v in versions])
    st.add_table("PO lines (version used)", ["Line", "Item", "Description", "UoM", "Qty", "Unit price", "GST %"],
                 [[l["line_no"], l["item_id"], l["description"], l["uom"], l["qty"], l["unit_price"], l["gst_rate"]] for l in ctx.po_lines_used])
    st.notes.append(f"PO category is '{cat}', so the match type is {ctx.match_mode} "
                    "(goods = 3-way: PO, receipt, invoice; services = 2-way: PO, invoice; inspected capex = 4-way: also inspection).")
    # category sanity: service-like invoice lines on a goods PO
    if cat != "services":
        kw = [k.lower() for k in ctx.policy.get("service_keywords", [])]
        svc = [i for i, l in enumerate(inv.lines, 1)
               if (l.uom or "").upper() in ctx.policy.get("service_uoms", []) or any(k in (l.description or "").lower() for k in kw)]
        if svc:
            add(ctx, st, "category_mismatch", f"Line(s) {', '.join(map(str, svc))} look like a service, but PO {ctx.po_no} is a '{cat}' PO so it would be matched against goods receipts.",
                lines=svc)
    st.summary = f"{ctx.po_no} version {used['version']} (valid from {used['valid_from']}), {ctx.match_mode} match"
    ctx.facts.update(po_version=int(used["version"]), category=cat)
    return st


# ============================================================================= 8. map lines to PO lines (units of measure)
def st_lines(ctx: Ctx) -> Stage:
    st = Stage("lines", "8. Match invoice lines to PO lines")
    inv = ctx.inv
    if not ctx.po_used:
        st.status = "info"
        st.summary = "Skipped: no usable PO."
        return st
    rows = []
    vid = ctx.vendor["vendor_id"] if ctx.vendor else None
    for n, l in enumerate(inv.lines, 1):
        m = db.item_map_lookup(vid, l.supplier_item_code)
        if not m:
            sugg = None
            if l.description:
                best = max(ctx.po_lines_used, key=lambda p: fuzz.token_set_ratio(l.description, p["description"]), default=None)
                if best and fuzz.token_set_ratio(l.description, best["description"]) >= 80:
                    sugg = best["item_id"]
            add(ctx, st, "unmapped_item", f"Line {n}: supplier code '{l.supplier_item_code}' is not in the item map for this vendor." +
                (f" Closest PO item: {sugg} (suggestion only)." if sugg else ""), line_no=n, suggestion=sugg)
            rows.append([n, l.supplier_item_code, "-", "-", "-", "-", "NOT MAPPED"])
            continue
        pl = next((p for p in ctx.po_lines_used if p["item_id"] == m["item_id"]), None)
        if not pl:
            add(ctx, st, "item_not_on_po", f"Line {n}: item {m['item_id']} is not on PO {ctx.po_no} version {ctx.po_used['version']}.", line_no=n, item=m["item_id"])
            rows.append([n, l.supplier_item_code, m["item_id"], "-", "-", "-", "NOT ON PO"])
            continue
        factor = _d(m["factor"]) or D("1")
        qty_po = (l.qty or ZERO) * factor
        price_po = ((l.unit_price or ZERO) / factor)
        ctx.matched.append({"line_no": n, "inv": l, "po": pl, "item_id": m["item_id"], "factor": factor, "qty_po": qty_po, "price_po": price_po,
                            "map": m})
        conv = f"{l.qty} {l.uom} x {factor} = {qty_po.normalize():f} {pl['uom']}" if factor != 1 else f"{l.qty} {l.uom}"
        rows.append([n, l.supplier_item_code, m["item_id"], conv, f"{price_po.quantize(D('0.0001')).normalize():f} per {pl['uom']}", pl["unit_price"], "mapped"])
    st.add_table("Line mapping (supplier units converted to PO units)", ["#", "Supplier code", "Item", "Quantity in PO units", "Invoice price per PO unit", "PO price", "Result"], rows)
    st.summary = f"{len(ctx.matched)} of {len(inv.lines)} line(s) matched to PO lines"
    return st


# ============================================================================= 9. quantity: PO and receipt
def st_receipt(ctx: Ctx) -> Stage:
    st = Stage("receipt", "9. Quantity: ordered, received, already billed")
    if not ctx.matched:
        st.status = "info"
        st.summary = "Skipped: no matched lines."
        return st
    rows = []
    over_pct = _d(ctx.profile.get("qty_over_pct", 0))
    mode = ctx.match_mode
    for m in ctx.matched:
        po_qty = _d(m["po"]["qty"])
        prev = db.invoiced_qty(ctx.po_no, m["item_id"], ctx.run_id)
        remaining = po_qty - prev
        allowed = remaining * (1 + over_pct / 100)
        grns = db.grn_rows(ctx.po_no, m["item_id"]) if mode != "2-way" else []
        received = sum((_d(g["qty_received"]) for g in grns), ZERO)
        verdict = "ok"
        if m["qty_po"] > allowed:
            verdict = "OVER PO"
            add(ctx, st, "qty_over_po", f"Line {m['line_no']}: invoice has {m['qty_po'].normalize():f}, but only {remaining.normalize():f} remain on PO {ctx.po_no} "
                f"(ordered {po_qty.normalize():f}, already invoiced {prev.normalize():f}).", line_no=m["line_no"], ordered=po_qty, already_invoiced=prev, this_invoice=m["qty_po"])
        elif mode in ("3-way", "4-way"):
            available = received - prev
            if m["qty_po"] > available:
                verdict = "NOT RECEIVED"
                add(ctx, st, "qty_not_received",
                    f"Line {m['line_no']}: invoice bills {m['qty_po'].normalize():f}, but only {max(available, ZERO).normalize():f} are received and not yet billed "
                    f"(received {received.normalize():f}, already invoiced {prev.normalize():f}). Short by {(m['qty_po'] - max(available, ZERO)).normalize():f}.",
                    line_no=m["line_no"], received=received, already_invoiced=prev, this_invoice=m["qty_po"], item=m["item_id"])
            elif mode == "4-way":
                statuses = {g["inspection_status"] for g in grns}
                if "failed" in statuses:
                    verdict = "INSPECTION FAILED"
                    add(ctx, st, "inspection_failed", f"Line {m['line_no']}: goods for {m['item_id']} failed inspection.", line_no=m["line_no"], item=m["item_id"])
                elif "pending" in statuses:
                    verdict = "INSPECTION PENDING"
                    add(ctx, st, "inspection_pending", f"Line {m['line_no']}: goods for {m['item_id']} are received but inspection is still pending.", line_no=m["line_no"], item=m["item_id"])
        rows.append([m["line_no"], m["item_id"], po_qty, prev, received if mode != "2-way" else "n/a (2-way)", m["qty_po"], verdict])
    st.add_table(f"{mode} quantity check", ["#", "Item", "PO qty", "Already invoiced", "Received", "This invoice", "Result"], rows)
    st.summary = f"{mode}: " + ("all quantities fine" if not st.finding_types else ", ".join(st.finding_types))
    return st


# ============================================================================= 10. price vs PO with tolerance
def st_price(ctx: Ctx) -> Stage:
    st = Stage("price", "10. Price against the PO (tolerance)")
    if not ctx.matched:
        st.status = "info"
        st.summary = "Skipped: no matched lines."
        return st
    prof = ctx.profile
    rows = []
    latest_prices = {pl["item_id"]: _d(pl["unit_price"]) for pl in ctx.po_lines_latest}
    amended = ctx.po_latest and ctx.po_used and ctx.po_latest["version"] != ctx.po_used["version"]
    for m in ctx.matched:
        po_price = _d(m["po"]["unit_price"])
        c = tolerance.check_price(po_price, m["price_po"], m["qty_po"], prof)
        verdict = "within tolerance" if c["within_tol"] else "OUTSIDE tolerance"
        if not c["within_tol"]:
            newer = latest_prices.get(m["item_id"])
            if amended and newer is not None and tolerance.check_price(newer, m["price_po"], m["qty_po"], prof)["within_tol"]:
                verdict = "matches the NEWER PO version"
                add(ctx, st, "po_amended",
                    f"Line {m['line_no']}: price {m['price_po'].normalize():f} differs from PO version {ctx.po_used['version']} ({po_price.normalize():f}, in force on the invoice date) "
                    f"but matches version {ctx.po_latest['version']} ({newer.normalize():f}, effective {ctx.po_latest['valid_from']}).",
                    line_no=m["line_no"], used_version=ctx.po_used["version"], latest_version=ctx.po_latest["version"])
            else:
                add(ctx, st, "price_variance",
                    f"Line {m['line_no']}: invoice price {m['price_po'].normalize():f} vs PO {po_price.normalize():f} is {c['var_pct']:+.2f}% ({money(c['var_abs'])} on the line); "
                    f"allowed {c['band_pct']}% and {money(c['band_cap'])} for a line of this size.",
                    line_no=m["line_no"], var_pct=c["var_pct"], var_abs=c["var_abs"], allowed_pct=c["band_pct"], allowed_abs=c["band_cap"])
        rows.append([m["line_no"], m["item_id"], po_price, m["price_po"].quantize(D("0.0001")).normalize(), f"{c['var_pct']:+.2f}%", c["var_abs"],
                     f"{c['band_pct']}% / {money(c['band_cap'])}", verdict])
        ctx.price_rows.append({"line_no": m["line_no"], "po_number": ctx.po_no, "item_id": m["item_id"], "qty_po": m["qty_po"], "po_price": po_price,
                               "inv_price_po": m["price_po"], "line_value": c["line_value"], "var_pct": c["var_pct"], "var_abs": c["var_abs"],
                               "within_tol": c["within_tol"], "band_pct": c["band_pct"], "band_cap": c["band_cap"]})
    st.add_table(f"Price check (profile: {prof.get('label', ctx.policy['active_profile'])}; both % and Rs limits must hold)",
                 ["#", "Item", "PO price", "Invoice price (PO units)", "Variance", "Variance on line (Rs)", "Allowed", "Result"], rows)
    st.summary = "All prices within tolerance" if not st.finding_types else ", ".join(st.finding_types)
    return st


# ============================================================================= 11. freight and tax
def st_tax(ctx: Ctx) -> Stage:
    st = Stage("tax", "11. Freight and tax")
    inv = ctx.inv
    rows = []
    # freight
    freight = _d(inv.freight)
    if ctx.po_used:
        terms, cap = ctx.po_used["freight_terms"], _d(ctx.po_used["freight_cap"])
        extra = _d(ctx.profile.get("freight_over_abs", 0))
        allowed = (cap if terms == "actual_capped" else ZERO) + extra
        ok = freight <= allowed
        rows.append(["Freight", f"Invoice {money(freight)}", f"PO terms: {terms}" + (f", cap {money(cap)}" if terms == "actual_capped" else ""), "ok" if ok else "OVER TERMS"])
        if not ok:
            add(ctx, st, "freight_over_terms", f"Freight {money(freight)} is billed but PO terms allow {money(allowed)}" + (" (freight is included in the price)" if terms == "included" else "") + ".",
                freight=freight, allowed=allowed, terms=terms)
    if ctx.skip_tax:
        st.notes.append("Tax recomputation skipped: the vendor should not charge tax at all (see the document stage).")
        st.add_table("Freight and tax", ["Item", "Invoice", "Rule / expected", "Result"], rows)
        st.summary = "Freight checked; tax skipped (vendor should not charge GST)"
        return st
    # tax rate and amount
    rate_by_line = {}
    for m in ctx.matched:
        rate_by_line[m["line_no"]] = _d(m["po"]["gst_rate"])
        inv_rate = m["inv"].gst_rate
        if inv_rate is not None and inv_rate != rate_by_line[m["line_no"]]:
            add(ctx, st, "tax_mismatch", f"Line {m['line_no']}: invoice charges {inv_rate.normalize():f}% GST but the PO line is at {rate_by_line[m['line_no']].normalize():f}%.",
                line_no=m["line_no"], invoice_rate=inv_rate, po_rate=rate_by_line[m["line_no"]])
            rows.append([f"Line {m['line_no']} tax rate", f"{inv_rate.normalize():f}%", f"PO says {rate_by_line[m['line_no']].normalize():f}%", "MISMATCH"])
        else:
            rows.append([f"Line {m['line_no']} tax rate", f"{inv_rate.normalize():f}%" if inv_rate is not None else "n/a", f"PO says {rate_by_line[m['line_no']].normalize():f}%", "ok"])
    charged = _d(inv.cgst) + _d(inv.sgst) + _d(inv.igst)
    taxable_lines = sum((_d(m["inv"].taxable_value) if m["inv"].taxable_value is not None else m["qty_po"] * m["price_po"] for m in ctx.matched), ZERO)
    if ctx.matched:
        expected = sum(((_d(m["inv"].taxable_value) if m["inv"].taxable_value is not None else m["qty_po"] * m["price_po"]) * rate_by_line[m["line_no"]] / 100 for m in ctx.matched), ZERO)
        top = max(rate_by_line.values())
        expected += freight * top / 100
        expected = expected.quantize(D("0.01"))
        ok = abs(expected - charged) <= _d(ctx.policy["tax_tolerance_abs"])
        rows.append(["Total tax", f"Invoice {money(charged)}", f"Recomputed {money(expected)} (lines at PO rates + freight at {top.normalize():f}%)", "ok" if ok else "MISMATCH"])
        if not ok and "tax_mismatch" not in st.finding_types:
            add(ctx, st, "tax_mismatch", f"Tax charged is {money(charged)} but recomputing at the PO rates gives {money(expected)}.", charged=charged, expected=expected)
        elif not ok:
            ctx.findings[-1].evidence.update({"charged": str(charged), "expected": str(expected)})
    # jurisdiction
    sup_state = gst.state_code(inv.supplier_gstin) if inv.supplier_gstin else (ctx.vendor or {}).get("state_code")
    if sup_state and charged > 0:
        intra = sup_state == ctx.buyer_state
        has_igst, has_split = _d(inv.igst) > 0, (_d(inv.cgst) > 0 or _d(inv.sgst) > 0)
        good = (intra and has_split and not has_igst and _d(inv.cgst) == _d(inv.sgst)) or (not intra and has_igst and not has_split)
        rows.append(["Tax type", "IGST" if has_igst else "CGST+SGST", f"{'Same state: CGST+SGST' if intra else 'Different state: IGST'} (supplier {sup_state}, us {ctx.buyer_state})", "ok" if good else "WRONG TYPE"])
        if not good:
            add(ctx, st, "tax_jurisdiction", f"Supplier is in state {sup_state} and we are in {ctx.buyer_state}, so the tax should be {'CGST+SGST' if intra else 'IGST'}, but the invoice shows "
                f"{'IGST' if has_igst else 'CGST+SGST'}.", supplier_state=sup_state, buyer_state=ctx.buyer_state)
    st.add_table("Freight and tax", ["Item", "Invoice", "Rule / expected", "Result"], rows)
    st.summary = "Freight and tax consistent" if not st.finding_types else ", ".join(st.finding_types)
    return st


# ============================================================================= 12. approval gate
def st_gate(ctx: Ctx) -> Stage:
    st = Stage("gate", "12. Approval limits")
    inv = ctx.inv
    thr = _d(ctx.policy["high_value_approval_threshold"])
    total = inv.total or ZERO
    rows = [["Invoice total", money(total)], ["High-value limit (always needs a person)", money(thr)]]
    if total >= thr:
        add(ctx, st, "high_value_approval", f"Invoice total {money(total)} is at or above the {money(thr)} limit, so a person must approve it even if every check passed.",
            total=total, limit=thr)
        st.summary = "Above the high-value limit"
    else:
        st.summary = "Below the high-value limit"
    st.add_table("Approval limit", ["Item", "Value"], rows)
    return st
