"""Runs the stages in order and produces the decision. Used by the app, the evals and the tests."""
from __future__ import annotations

import hashlib
import time
from typing import Callable

from . import checks, config, db, extract
from .models import DECISION_RANK, ExtractedInvoice, Stage
from .routing import build_routing, route_info

STAGES: list[tuple[str, str, Callable]] = [
    ("intake", "1. Receive the file", checks.st_intake),
    ("extract", "2. Read the invoice", checks.st_extract),
    ("risk", "3. Safety screen", checks.st_risk),
    ("vendor", "4. Who is the vendor?", checks.st_vendor),
    ("dups", "5. Seen this invoice before?", checks.st_duplicates),
    ("document", "6. Is the document complete and consistent?", checks.st_document),
    ("po", "7. Find the purchase order", checks.st_po),
    ("lines", "8. Match invoice lines to PO lines", checks.st_lines),
    ("receipt", "9. Quantity: ordered, received, already billed", checks.st_receipt),
    ("price", "10. Price against the PO (tolerance)", checks.st_price),
    ("tax", "11. Freight and tax", checks.st_tax),
    ("gate", "12. Approval limits", checks.st_gate),
]
DECISION_TITLE = "13. Decision"
ALL_TITLES = [(i, t) for i, t, _ in STAGES] + [("decision", DECISION_TITLE)]

HEADLINES = {
    "APPROVE": "Approved for payment",
    "HOLD": "On hold: waiting for a document",
    "REVIEW": "Needs human review",
    "REJECT": "Rejected: send back to vendor",
    "RISK_HOLD": "Risk flag: do not pay until cleared",
}


def uploads_dir():
    d = config.RUNTIME_DIR / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def decide(findings) -> tuple[str, str | None]:
    if not findings:
        return "APPROVE", None
    worst = max(DECISION_RANK[f.decision] for f in findings)
    decision = next(k for k, v in DECISION_RANK.items() if v == worst)
    pool = [f for f in findings if f.decision == decision]
    primary = min(pool, key=lambda f: route_info(f.type)["priority"])
    return decision, primary.type


def _status_for(types: list[str]) -> str:
    if not types:
        return "ok"
    worst = max(DECISION_RANK[route_info(t)["decision"]] for t in types)
    return "fail" if worst >= DECISION_RANK["REJECT"] else "warn"


def run_pipeline(pdf_bytes: bytes, filename: str, *, mode: str | None = None, client=None, on_start=None, on_end=None,
                 rerun_run_id: int | None = None, pace: float = 0.0, use_cache: bool = True) -> dict:
    db.init_db()
    sha = sha256(pdf_bytes)
    policy = db.effective_policy()
    ctx = checks.Ctx(pdf_bytes=pdf_bytes, filename=filename, sha=sha, policy=policy, profile=config.active_profile(policy), run_id=rerun_run_id)
    pdf = extract.read_pdf(pdf_bytes)
    ctx.raw_text, ctx.n_pages = pdf["text"], pdf["n_pages"]
    t0 = time.perf_counter()

    stored = db.get_run(rerun_run_id) if rerun_run_id else None
    stages: list[Stage] = []

    def run_stage(sid: str, title: str, fn: Callable) -> Stage:
        if on_start:
            on_start(sid, title)
        t = time.perf_counter()
        if ctx.stop and sid not in ("intake", "extract"):
            st = Stage(sid, title, status="skip", summary=f"Skipped. {ctx.stop}")
        else:
            st = fn(ctx)
            st.title = title
            if st.status == "ok":
                st.status = _status_for(st.finding_types)
        st.seconds = time.perf_counter() - t
        if pace and st.status != "skip":
            time.sleep(pace)
        stages.append(st)
        if on_end:
            on_end(st.to_dict())
        return st

    for sid, title, fn in STAGES:
        if sid == "extract":
            if on_start:
                on_start(sid, title)
            t = time.perf_counter()
            if stored and stored.get("extraction"):
                ctx.inv = ExtractedInvoice.model_validate(stored["extraction"])
                ctx.reused_extraction = True
                ctx.ext = {"method": stored.get("method"), "warnings": [], "cached": True}
            else:
                ctx.ext = extract.extract_invoice(pdf_bytes, sha, mode=mode, client=client, use_cache=use_cache)
                ctx.inv = ctx.ext["invoice"]
            st = checks.st_extract(ctx)
            st.title = title
            st.status = _status_for(st.finding_types)
            st.seconds = time.perf_counter() - t
            if pace:
                time.sleep(pace)
            stages.append(st)
            if on_end:
                on_end(st.to_dict())
            continue
        run_stage(sid, title, fn)

    # decision
    if on_start:
        on_start("decision", DECISION_TITLE)
    decision, primary = decide(ctx.findings)
    inv = ctx.inv
    facts = {
        "vendor": (ctx.vendor or {}).get("name") or (inv.supplier_name if inv else None),
        "invoice_number": inv.invoice_number if inv else None,
        "po_number": ctx.po_no or (inv.po_number if inv else None),
        "total": str(inv.total) if inv and inv.total is not None else None,
        "profile": ctx.policy["active_profile"], "match_mode": ctx.match_mode, **ctx.facts,
    }
    routing = build_routing(ctx.findings, facts)
    if decision == "APPROVE":
        summary = "All checks passed. Approved for payment with no human touch."
    else:
        prim = next(f for f in ctx.findings if f.type == primary)
        others = sorted({f.type for f in ctx.findings} - {primary})
        summary = f"{prim.label}: {prim.message}" + (f" (also: {', '.join(others)})" if others else "")
    dst = Stage("decision", DECISION_TITLE, status="ok" if decision == "APPROVE" else _status_for([f.type for f in ctx.findings]),
                summary=f"{HEADLINES[decision]}")
    if ctx.findings:
        dst.add_table("Findings, highest priority first", ["Exception", "Decision", "Owner", "Deadline", "Escalates to"],
                      [[r["label"], r["decision"], r["owner"], r["deadline"], r["escalate_to"]] for r in routing])
    else:
        dst.notes.append("No exceptions. The payment instruction can be released.")
    dst.notes.append("Decision rule: the most serious finding wins (risk flag > reject > review > hold > approve).")
    dst.seconds = time.perf_counter() - t0
    stages.append(dst)
    if on_end:
        on_end(dst.to_dict())

    return {
        "filename": filename, "sha256": sha, "vendor": facts["vendor"], "extraction": inv.model_dump(mode="json") if inv else {},
        "match_mode": ctx.match_mode, "decision": decision, "primary_exception": primary, "summary": summary,
        "method": ctx.ext.get("method"), "stages": [s.to_dict() for s in stages], "findings": [f.to_dict() for f in ctx.findings],
        "routing": routing, "facts": facts, "price_rows": ctx.price_rows, "headline": HEADLINES[decision],
        "seconds": round(time.perf_counter() - t0, 2), "run_id": rerun_run_id,
    }


def process_invoice(pdf_bytes: bytes, filename: str, save: bool = True, **kw) -> dict:
    """Run and store. A re-run (rerun_run_id) replaces the same run row."""
    result = run_pipeline(pdf_bytes, filename, **kw)
    if save:
        (uploads_dir() / f"{result['sha256']}.pdf").write_bytes(pdf_bytes)
        result["run_id"] = db.save_run(result, kw.get("rerun_run_id"))
    return result


def stored_pdf(sha: str) -> bytes | None:
    p = uploads_dir() / f"{sha}.pdf"
    return p.read_bytes() if p.exists() else None


def rerun_holds(**kw) -> list[dict]:
    """Re-run every HOLD run (e.g. after a goods receipt or inspection result arrived). Returns what changed."""
    changes = []
    for rid in db.hold_run_ids():
        run = db.get_run(rid)
        pdf = stored_pdf(run["sha256"])
        if not pdf:
            continue
        before = run["decision"]
        res = process_invoice(pdf, run["filename"], rerun_run_id=rid, **kw)
        changes.append({"run_id": rid, "filename": run["filename"], "before": before, "after": res["decision"], "summary": res["summary"]})
    return changes
