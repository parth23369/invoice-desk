"""Turn findings into owners, deadlines and a drafted message. Drafts are templates only; nothing is sent."""
from __future__ import annotations

import re
from datetime import timedelta

from . import config, db

DECISION_TEXT = {
    "APPROVE": "approved for payment",
    "HOLD": "put on hold (it will be released automatically when the missing document arrives)",
    "REVIEW": "sent for human review (not approved, not paid)",
    "REJECT": "rejected (not paid; the vendor must send a corrected invoice)",
    "RISK_HOLD": "held as a risk flag (do NOT pay until the checks below are cleared)",
}


def route_info(type_: str) -> dict:
    return config.routing()["types"][type_]


def team(name: str) -> dict:
    teams = config.routing()["teams"]
    if name in teams:
        return teams[name]
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return {"name": name, "contact": f"{slug}@acme-demo.example"}


def make_finding(type_: str, message: str, line_no: int | None = None, **evidence):
    from .models import Finding

    info = route_info(type_)
    return Finding(type=type_, message=message, decision=info["decision"], label=info["label"], line_no=line_no,
                   evidence={k: _plain(v) for k, v in evidence.items()})


def _plain(v):
    from decimal import Decimal
    from datetime import date

    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return v


def build_routing(findings: list, facts: dict) -> list[dict]:
    """One entry per exception type: owner, deadline, escalation, drafted message. Sorted by priority."""
    by_type: dict[str, list] = {}
    for f in findings:
        by_type.setdefault(f.type if not isinstance(f, dict) else f["type"], []).append(f)
    out = []
    now = db.now()
    for t, items in by_type.items():
        info = route_info(t)
        owner = team(info["owner"])
        esc = team(info["escalate_to"])
        deadline = now + timedelta(hours=info["sla_hours"])
        messages = [(i.message if not isinstance(i, dict) else i["message"]) for i in items]
        evidence = {}
        for i in items:
            evidence.update(i.evidence if not isinstance(i, dict) else i["evidence"])
        subject = f"[Acme AP] {info['label']} - {facts.get('vendor') or 'unknown vendor'} - invoice {facts.get('invoice_number') or 'n/a'}"
        out.append({
            "type": t, "label": info["label"], "decision": info["decision"], "owner": info["owner"],
            "owner_name": owner["name"], "contact": owner["contact"], "deadline": db.iso(deadline),
            "sla_hours": info["sla_hours"], "escalate_to": info["escalate_to"], "escalate_contact": esc["contact"],
            "priority": info["priority"], "why_owner": info["why_owner"], "next_steps": info["next_steps"],
            "messages": messages, "subject": subject,
            "draft": draft_message(t, info, owner, esc, deadline, messages, evidence, facts),
        })
    out.sort(key=lambda r: r["priority"])
    return out


def draft_message(t, info, owner, esc, deadline, messages, evidence, facts) -> str:
    ev = "\n".join(f"  - {k}: {v}" for k, v in evidence.items() if v not in (None, "", [], {})) or "  - (see message above)"
    steps = "\n".join(f"  {n}. {s}" for n, s in enumerate(info["next_steps"], 1))
    what = "\n".join(f"  - {m}" for m in messages)
    return (
        f"To: {owner['name']} <{owner['contact']}>\n"
        f"Hello team,\n\n"
        f"WHAT HAPPENED\n{what}\n\n"
        f"INVOICE\n  Vendor: {facts.get('vendor') or 'unknown'}   Invoice: {facts.get('invoice_number') or 'n/a'}   "
        f"PO: {facts.get('po_number') or 'none'}   Amount: {facts.get('total') or 'n/a'}\n\n"
        f"EVIDENCE\n{ev}\n\n"
        f"WHAT THE SYSTEM DID\n  The invoice was {DECISION_TEXT[info['decision']]}.\n\n"
        f"WHAT WE NEED FROM YOU\n{steps}\n\n"
        f"WHY YOU\n  {info['why_owner']}\n\n"
        f"DEADLINE\n  {db.iso(deadline).replace('T', ' ')} (about {info['sla_hours']} hours). "
        f"If there is no response by then this goes to {esc['name']} <{esc['contact']}>.\n\n"
        f"Accounts Payable (automated draft - nothing has been sent)"
    )
