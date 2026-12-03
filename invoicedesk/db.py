"""SQLite storage: reference data (vendors, POs, receipts, item map) and run history."""
from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors(vendor_id TEXT PRIMARY KEY, name TEXT, gstin TEXT, state_code TEXT, gst_status TEXT,
    bank_account TEXT, ifsc TEXT, approved TEXT, address TEXT);
CREATE TABLE IF NOT EXISTS po_headers(po_number TEXT, version INTEGER, valid_from TEXT, vendor_id TEXT, category TEXT,
    requisitioner TEXT, freight_terms TEXT, freight_cap TEXT, PRIMARY KEY(po_number, version));
CREATE TABLE IF NOT EXISTS po_lines(po_number TEXT, version INTEGER, line_no INTEGER, item_id TEXT, description TEXT,
    uom TEXT, qty TEXT, unit_price TEXT, gst_rate TEXT, hsn TEXT);
CREATE TABLE IF NOT EXISTS grn(grn_no TEXT PRIMARY KEY, po_number TEXT, item_id TEXT, qty_received TEXT,
    received_date TEXT, inspection_status TEXT);
CREATE TABLE IF NOT EXISTS item_map(vendor_id TEXT, supplier_item_code TEXT, item_id TEXT, supplier_uom TEXT,
    po_uom TEXT, factor TEXT);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, updated_at TEXT, filename TEXT,
    sha256 TEXT, vendor TEXT, supplier_gstin TEXT, invoice_number TEXT, invoice_date TEXT, po_number TEXT, total TEXT,
    bank_account TEXT, match_mode TEXT, decision TEXT, primary_exception TEXT, summary TEXT, ledger INTEGER DEFAULT 1,
    reruns INTEGER DEFAULT 0, method TEXT, extraction_json TEXT, stages_json TEXT, findings_json TEXT, result_json TEXT);
CREATE TABLE IF NOT EXISTS run_lines(run_id INTEGER, line_no INTEGER, po_number TEXT, item_id TEXT, qty_po TEXT,
    po_price TEXT, inv_price_po TEXT, line_value TEXT, var_pct TEXT, var_abs TEXT, within_tol INTEGER, band_pct TEXT, band_cap TEXT);
CREATE TABLE IF NOT EXISTS exceptions(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, type TEXT, label TEXT,
    decision TEXT, owner TEXT, contact TEXT, created_at TEXT, deadline TEXT, escalate_to TEXT, status TEXT DEFAULT 'open',
    resolved_at TEXT, resolution_note TEXT);
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, exception_type TEXT,
    to_team TEXT, to_contact TEXT, subject TEXT, body TEXT, created_at TEXT, kind TEXT DEFAULT 'draft');
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS policy_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, note TEXT);
"""

REF_TABLES = {
    "vendors": "vendors.csv", "po_headers": "po_headers.csv", "po_lines": "po_lines.csv",
    "grn": "grn.csv", "item_map": "item_map.csv",
}


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def D(value: Any) -> Decimal:
    return Decimal(str(value)) if value not in (None, "") else Decimal("0")


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM vendors").fetchone()[0] == 0:
            _load_reference(conn)


def _load_reference(conn: sqlite3.Connection) -> None:
    for table, fname in REF_TABLES.items():
        conn.execute(f"DELETE FROM {table}")
        with open(config.DATA_DIR / fname, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue
        cols = list(rows[0].keys())
        conn.executemany(
            f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
            [[r[c] for c in cols] for r in rows],
        )


def reset_demo(keep_policy: bool = True) -> None:
    """Clear all runs and put the reference data back to the CSV originals."""
    init_db()
    with connect() as conn:
        for t in ("runs", "run_lines", "exceptions", "notifications"):
            conn.execute(f"DELETE FROM {t}")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('runs','exceptions','notifications')")
        conn.execute("DELETE FROM settings WHERE key='clock_offset_hours'")
        if not keep_policy:
            conn.execute("DELETE FROM settings WHERE key='policy_overrides'")
            conn.execute("DELETE FROM policy_log")
        _load_reference(conn)


# ----------------------------------------------------------------------------- settings / clock
def get_setting(key: str, default: Any = None) -> Any:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_setting(key: str, value: Any) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, json.dumps(value)))


def now() -> datetime:
    """Current time plus the demo clock offset (used to show deadlines passing)."""
    offset = float(get_setting("clock_offset_hours", 0) or 0)
    return datetime.now().replace(microsecond=0) + timedelta(hours=offset)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def parse_ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def log_policy_change(note: str) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO policy_log(ts,note) VALUES(?,?)", (iso(now()), note))


def policy_log() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT ts, note FROM policy_log ORDER BY id DESC")]


def effective_policy() -> dict:
    return config.merge_policy(config.base_policy(), get_setting("policy_overrides"))


# ----------------------------------------------------------------------------- reference reads
def table_rows(table: str) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table}")]


def vendor_by_gstin(gstin: str | None) -> dict | None:
    if not gstin:
        return None
    with connect() as conn:
        r = conn.execute("SELECT * FROM vendors WHERE UPPER(gstin)=UPPER(?)", (gstin,)).fetchone()
    return dict(r) if r else None


def vendor_by_id(vendor_id: str | None) -> dict | None:
    if not vendor_id:
        return None
    with connect() as conn:
        r = conn.execute("SELECT * FROM vendors WHERE vendor_id=?", (vendor_id,)).fetchone()
    return dict(r) if r else None


def all_vendors() -> list[dict]:
    return table_rows("vendors")


def po_versions(po_number: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM po_headers WHERE UPPER(po_number)=UPPER(?) ORDER BY version", (po_number,)).fetchall()
    return [dict(r) for r in rows]


def po_lines(po_number: str, version: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM po_lines WHERE UPPER(po_number)=UPPER(?) AND version=? ORDER BY line_no",
                            (po_number, version)).fetchall()
    return [dict(r) for r in rows]


def open_pos_for_vendor(vendor_id: str) -> list[dict]:
    """Latest version of each PO for a vendor, with its lines."""
    with connect() as conn:
        heads = conn.execute(
            "SELECT h.* FROM po_headers h WHERE h.vendor_id=? AND h.version=(SELECT MAX(version) FROM po_headers x WHERE x.po_number=h.po_number)",
            (vendor_id,)).fetchall()
    out = []
    for h in heads:
        d = dict(h)
        d["lines"] = po_lines(d["po_number"], d["version"])
        out.append(d)
    return out


def grn_rows(po_number: str, item_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM grn WHERE UPPER(po_number)=UPPER(?) AND item_id=? ORDER BY received_date, grn_no",
                            (po_number, item_id)).fetchall()
    return [dict(r) for r in rows]


def item_map_lookup(vendor_id: str | None, code: str | None) -> dict | None:
    if not vendor_id or not code:
        return None
    with connect() as conn:
        r = conn.execute("SELECT * FROM item_map WHERE vendor_id=? AND UPPER(supplier_item_code)=UPPER(?)", (vendor_id, code)).fetchone()
    return dict(r) if r else None


def add_grn(grn_no: str, po_number: str, item_id: str, qty: str, received_date: str, inspection_status: str = "n/a") -> None:
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO grn VALUES(?,?,?,?,?,?)", (grn_no, po_number, item_id, str(qty), received_date, inspection_status))


def set_inspection(grn_no: str, status: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE grn SET inspection_status=? WHERE grn_no=?", (status, grn_no))


def next_grn_no() -> str:
    with connect() as conn:
        rows = conn.execute("SELECT grn_no FROM grn").fetchall()
    nums = [int(r["grn_no"].split("-")[-1]) for r in rows if r["grn_no"].split("-")[-1].isdigit()]
    return f"GRN-{(max(nums) if nums else 9000) + 1}"


# ----------------------------------------------------------------------------- ledger queries
def find_run_by_sha(sha: str, exclude_run_id: int | None = None) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM runs WHERE sha256=? AND ledger=1 AND id != ? ORDER BY id LIMIT 1",
                         (sha, exclude_run_id or -1)).fetchone()
    return dict(r) if r else None


def ledger_candidates(supplier_gstin: str | None, vendor_name: str | None, exclude_run_id: int | None = None) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM runs WHERE ledger=1 AND id != ? AND ((supplier_gstin IS NOT NULL AND UPPER(supplier_gstin)=UPPER(?)) OR LOWER(vendor)=LOWER(?))",
            (exclude_run_id or -1, supplier_gstin or "", vendor_name or "")).fetchall()
    return [dict(r) for r in rows]


def invoiced_qty(po_number: str, item_id: str, exclude_run_id: int | None = None) -> Decimal:
    with connect() as conn:
        rows = conn.execute(
            "SELECT rl.qty_po FROM run_lines rl JOIN runs r ON r.id=rl.run_id WHERE r.ledger=1 AND r.id != ? AND UPPER(rl.po_number)=UPPER(?) AND rl.item_id=?",
            (exclude_run_id or -1, po_number, item_id)).fetchall()
    return sum((D(r["qty_po"]) for r in rows), Decimal("0"))


# ----------------------------------------------------------------------------- runs
def save_run(result: dict, run_id: int | None = None) -> int:
    """Insert or replace a run (a re-run replaces the same row). Returns the run id."""
    ex = result["extraction"] or {}
    ts = iso(now())
    cols = dict(
        updated_at=ts, filename=result["filename"], sha256=result["sha256"], vendor=result.get("vendor"),
        supplier_gstin=ex.get("supplier_gstin"), invoice_number=ex.get("invoice_number"), invoice_date=ex.get("invoice_date"),
        po_number=ex.get("po_number"), total=ex.get("total"), bank_account=ex.get("bank_account"),
        match_mode=result.get("match_mode"), decision=result["decision"], primary_exception=result.get("primary_exception"),
        summary=result.get("summary"), ledger=1 if result["decision"] in ("APPROVE", "HOLD", "REVIEW", "RISK_HOLD") else 0,
        method=result.get("method"), extraction_json=json.dumps(ex), stages_json=json.dumps(result["stages"]),
        findings_json=json.dumps(result["findings"]), result_json=json.dumps({k: result[k] for k in ("routing", "facts") if k in result}),
    )
    with connect() as conn:
        if run_id is None:
            cols["created_at"] = ts
            cur = conn.execute(f"INSERT INTO runs({','.join(cols)}) VALUES({','.join('?' * len(cols))})", list(cols.values()))
            run_id = cur.lastrowid
        else:
            sets = ",".join(f"{k}=?" for k in cols)
            conn.execute(f"UPDATE runs SET {sets}, reruns=reruns+1 WHERE id=?", [*cols.values(), run_id])
            conn.execute("DELETE FROM run_lines WHERE run_id=?", (run_id,))
        for ln in result.get("price_rows", []):
            conn.execute("INSERT INTO run_lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                run_id, ln["line_no"], ln["po_number"], ln["item_id"], str(ln["qty_po"]), str(ln["po_price"]), str(ln["inv_price_po"]),
                str(ln["line_value"]), str(ln["var_pct"]), str(ln["var_abs"]), 1 if ln["within_tol"] else 0,
                str(ln["band_pct"]), str(ln["band_cap"])))
        # Exceptions: keep still-open ones, auto-resolve ones that no longer apply, add new ones.
        existing = {r["type"]: r for r in conn.execute("SELECT * FROM exceptions WHERE run_id=? AND status='open'", (run_id,)).fetchall()}
        new_types = {e["type"] for e in result.get("routing", [])}
        for t, row in existing.items():
            if t not in new_types:
                conn.execute("UPDATE exceptions SET status='resolved', resolved_at=?, resolution_note=? WHERE id=?",
                             (ts, "Cleared automatically on re-run (condition no longer applies)", row["id"]))
        for exc in result.get("routing", []):
            if exc["type"] in existing:
                continue
            conn.execute(
                "INSERT INTO exceptions(run_id,type,label,decision,owner,contact,created_at,deadline,escalate_to) VALUES(?,?,?,?,?,?,?,?,?)",
                (run_id, exc["type"], exc["label"], exc["decision"], exc["owner"], exc["contact"], ts, exc["deadline"], exc["escalate_to"]))
            conn.execute(
                "INSERT INTO notifications(run_id,exception_type,to_team,to_contact,subject,body,created_at) VALUES(?,?,?,?,?,?,?)",
                (run_id, exc["type"], exc["owner"], exc["contact"], exc["subject"], exc["draft"], ts))
    return run_id


def get_run(run_id: int) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    for k in ("extraction_json", "stages_json", "findings_json", "result_json"):
        d[k.replace("_json", "")] = json.loads(d[k]) if d.get(k) else None
    return d


def list_runs() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, created_at, updated_at, filename, vendor, invoice_number, po_number, total, match_mode, decision, "
            "primary_exception, summary, reruns, method FROM runs ORDER BY id DESC")]


def run_lines_all() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT rl.*, r.invoice_number, r.vendor FROM run_lines rl JOIN runs r ON r.id=rl.run_id WHERE r.ledger=1")]


def hold_run_ids() -> list[int]:
    with connect() as conn:
        return [r["id"] for r in conn.execute("SELECT id FROM runs WHERE decision='HOLD' ORDER BY id")]


# ----------------------------------------------------------------------------- exceptions / notifications
def list_exceptions(status: str | None = None) -> list[dict]:
    q = ("SELECT e.*, r.invoice_number, r.vendor, r.filename FROM exceptions e JOIN runs r ON r.id=e.run_id")
    args: list = []
    if status:
        q += " WHERE e.status=?"
        args.append(status)
    q += " ORDER BY e.deadline"
    with connect() as conn:
        return [dict(r) for r in conn.execute(q, args)]


def resolve_exception(exc_id: int, note: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE exceptions SET status='resolved', resolved_at=?, resolution_note=? WHERE id=?", (iso(now()), note, exc_id))


def list_notifications(run_id: int | None = None) -> list[dict]:
    q = "SELECT n.*, r.invoice_number, r.vendor FROM notifications n JOIN runs r ON r.id=n.run_id"
    args: list = []
    if run_id:
        q += " WHERE n.run_id=?"
        args.append(run_id)
    q += " ORDER BY n.id DESC"
    with connect() as conn:
        return [dict(r) for r in conn.execute(q, args)]
