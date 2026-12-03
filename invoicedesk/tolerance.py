"""Price tolerance: banded by line value, both a percentage AND an absolute cap must hold.

Why both: a flat 2% is fine on a Rs 5,000 line but lets Rs 20,000 leak on a Rs 10 lakh line; a flat Rs 500 cap is
too strict on a Rs 5,000 line and meaningless on a Rs 10 lakh line. Using the stricter of the two per band covers both.
Finance owns the numbers. They live in config/policy.json and can be edited on the Tolerance Lab page.
"""
from __future__ import annotations

import random
from decimal import Decimal

D = Decimal


def band_for(profile: dict, line_value: Decimal) -> dict:
    for band in profile["price_bands"]:
        cap = band.get("max_line_value")
        if cap is None or line_value <= D(str(cap)):
            return band
    return profile["price_bands"][-1]


def check_price(po_price: Decimal, inv_price: Decimal, qty: Decimal, profile: dict) -> dict:
    """Compare the invoice unit price (in PO units) to the PO unit price for `qty` units."""
    line_value = (po_price * qty).quantize(D("0.01"))
    band = band_for(profile, line_value)
    var_unit = inv_price - po_price
    var_abs = (var_unit * qty).quantize(D("0.01"))
    var_pct = (var_unit / po_price * 100).quantize(D("0.0001")) if po_price else D("0")
    pct_ok = abs(var_pct) <= D(str(band["pct"]))
    abs_ok = abs(var_abs) <= D(str(band["abs_cap"]))
    return {
        "line_value": line_value, "var_pct": var_pct, "var_abs": var_abs,
        "band_pct": D(str(band["pct"])), "band_cap": D(str(band["abs_cap"])),
        "within_tol": pct_ok and abs_ok, "pct_ok": pct_ok, "abs_ok": abs_ok,
    }


def recheck_row(row: dict, profile: dict) -> dict:
    """Re-judge one stored run line under another profile (used by the simulator)."""
    return check_price(D(str(row["po_price"])), D(str(row["inv_price_po"])), D(str(row["qty_po"])), profile)


def simulate(rows: list[dict], profile: dict) -> dict:
    """Run stored price lines through a profile. Returns counts and the money passed through."""
    passed = flagged = 0
    leak = D("0")
    detail = []
    for r in rows:
        c = recheck_row(r, profile)
        over = max(c["var_abs"], D("0"))
        if c["within_tol"]:
            passed += 1
            leak += over
        else:
            flagged += 1
        detail.append({**r, "within_tol_new": c["within_tol"], "var_pct": c["var_pct"], "var_abs": c["var_abs"],
                       "band_pct": c["band_pct"], "band_cap": c["band_cap"]})
    return {"lines": len(rows), "auto_pass": passed, "sent_to_human": flagged, "overbilling_passed": leak, "detail": detail}


# ----------------------------------------------------------------------------- synthetic quarter
TRUTH_LABELS = {
    "exact": "Price equals the PO",
    "noise": "Rounding or conversion noise (up to 0.3%)",
    "moderate": "Real overcharge of 1% to 4%",
    "large": "Large overcharge of 6% to 20%",
}


def synthetic_population(n: int = 200, seed: int = 7) -> list[dict]:
    """A made-up quarter of price lines with a known ground truth, so profiles can be compared honestly.

    Mix and line values are ASSUMPTIONS (60% exact, 20% noise, 12% moderate, 8% large; line values from Rs 2k to Rs 12 lakh).
    The point is to show the trade-off between invoices sent to humans and money let through, not to claim real rates.
    """
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        u = rng.random()
        truth = "exact" if u < 0.60 else "noise" if u < 0.80 else "moderate" if u < 0.92 else "large"
        value = D(str(round(10 ** rng.uniform(3.3, 6.1), -1)))
        qty = D(str(rng.choice([1, 10, 50, 100, 500, 1000])))
        po_price = (value / qty).quantize(D("0.01"))
        if po_price <= 0:
            po_price = D("1.00")
        if truth == "exact":
            pct = D("0")
        elif truth == "noise":
            pct = D(str(round(rng.uniform(-0.3, 0.3), 3)))
        elif truth == "moderate":
            pct = D(str(round(rng.uniform(1.0, 4.0), 2)))
        else:
            pct = D(str(round(rng.uniform(6.0, 20.0), 2)))
        inv_price = (po_price * (1 + pct / 100)).quantize(D("0.01"))
        rows.append({"id": i + 1, "truth": truth, "qty_po": qty, "po_price": po_price, "inv_price_po": inv_price})
    return rows


def evaluate_population(pop: list[dict], profile: dict) -> dict:
    """Score a profile on the synthetic quarter against ground truth."""
    counts = {t: {"pass": 0, "flag": 0} for t in TRUTH_LABELS}
    leak = D("0")
    leak_large = D("0")
    spend = D("0")
    for r in pop:
        c = recheck_row(r, profile)
        spend += c["line_value"]
        key = "pass" if c["within_tol"] else "flag"
        counts[r["truth"]][key] += 1
        if c["within_tol"] and c["var_abs"] > 0:
            leak += c["var_abs"]
            if r["truth"] == "large":
                leak_large += c["var_abs"]
    total = len(pop)
    flagged = sum(v["flag"] for v in counts.values())
    clean = counts["exact"]["pass"] + counts["noise"]["pass"] + counts["exact"]["flag"] + counts["noise"]["flag"]
    return {
        "lines": total, "auto_pass": total - flagged, "sent_to_human": flagged,
        "touchless_pct": round((total - flagged) / total * 100, 1),
        "false_flags": counts["exact"]["flag"] + counts["noise"]["flag"],
        "clean_lines": clean, "counts": counts,
        "overbilling_passed": leak, "large_overcharges_passed": counts["large"]["pass"],
        "large_overbilling_passed": leak_large,
        "overbilling_pct_of_spend": round(float(leak / spend * 100), 4) if spend else 0.0, "spend": spend,
    }


def total_cost(score: dict, review_cost: Decimal) -> Decimal:
    """Rupee cost of a profile on the quarter: people's time on flagged lines + overbilling that slipped through."""
    return score["sent_to_human"] * review_cost + score["overbilling_passed"]


def recommend(policy: dict, pop: list[dict], review_cost: Decimal | float = 150) -> dict:
    """Suggest a profile. Rule: never let a large overcharge through; among those, the lowest total cost.

    Total cost = (invoices sent to a person x cost of a person's time) + overbilling that passed. The cost of a person's
    time per flagged line is an ASSUMPTION (default Rs 150) that finance should replace with their real figure.
    This is a suggestion for finance to approve. Nothing changes until a person saves it.
    """
    rc = D(str(review_cost))
    scored = {}
    for name, prof in policy["profiles"].items():
        sc = evaluate_population(pop, prof)
        sc["total_cost"] = total_cost(sc, rc)
        scored[name] = sc
    safe = {k: v for k, v in scored.items() if v["large_overcharges_passed"] == 0}
    pool = safe or scored
    best = min(pool, key=lambda k: pool[k]["total_cost"])
    reason = ("lets no large overcharge through and has the lowest total cost (people's time plus overbilling that slipped through)"
              if safe else "every profile lets a large overcharge through; this one costs least")
    return {"profile": best, "reason": reason, "scores": scored, "review_cost": rc}
