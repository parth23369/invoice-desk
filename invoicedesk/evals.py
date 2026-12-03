"""Run the 15 sample invoices in order and compare with what each is supposed to produce."""
from __future__ import annotations

import json

from . import config, db, pipeline


def manifest() -> list[dict]:
    items = json.loads((config.SAMPLES_DIR / "manifest.json").read_text(encoding="utf-8"))
    return sorted(items, key=lambda m: m["order"])


def run_all(reset: bool = True, mode: str | None = None, client=None, progress=None) -> list[dict]:
    if reset:
        db.reset_demo()
    else:
        db.init_db()
    rows = []
    for i, m in enumerate(manifest()):
        pdf = (config.SAMPLES_DIR / m["file"]).read_bytes()
        res = pipeline.process_invoice(pdf, m["file"], mode=mode, client=client)
        types = {f["type"] for f in res["findings"]}
        exp_dec, exp_prim = m["expected_decision"], m["expected_primary"]
        if res.get("method") == "groq_vision" and m.get("expected_with_vision"):
            exp_dec, exp_prim = m["expected_with_vision"]["decision"], m["expected_with_vision"]["primary"]
        ok = (res["decision"] == exp_dec and res["primary_exception"] == exp_prim and set(m.get("expected_includes", [])) <= types)
        rows.append({"file": m["file"], "title": m["title"], "expected": exp_dec, "expected_primary": exp_prim, "got": res["decision"],
                     "got_primary": res["primary_exception"], "types": sorted(types), "pass": ok, "run_id": res["run_id"], "summary": res["summary"]})
        if progress:
            progress(i + 1, len(manifest()), rows[-1])
    return rows