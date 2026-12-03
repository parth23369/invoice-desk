"""Read all 15 sample invoices with Groq once and cache the results (cache/groq/).

Do this once before the demo or before deploying. Afterwards the demo runs from the cache, so it does not depend on
Groq being fast or on rate limits. Commit the cache/groq folder if you deploy to Streamlit Community Cloud.

    python scripts/warm_cache.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from invoicedesk import config, evals, extract, pipeline  # noqa: E402

if not extract.groq_settings()["api_key"]:
    sys.exit("GROQ_API_KEY is not set. Copy .env.example to .env and paste your key there.")
for m in evals.manifest():
    pdf = (config.SAMPLES_DIR / m["file"]).read_bytes()
    r = extract.extract_invoice(pdf, pipeline.sha256(pdf), mode="groq")
    state = "cached" if r["cached"] else ("read" if r["invoice"] else "FAILED")
    print(f"{m['file']:<42} {state}  {r.get('error') or ''}")
    if not r["cached"]:
        time.sleep(2)  # be gentle with free-tier rate limits
