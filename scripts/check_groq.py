"""Check that your Groq key works and see which models your account can use.

    python scripts/check_groq.py
The key is read from the GROQ_API_KEY environment variable or the .env file. It is never printed.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from invoicedesk import extract  # noqa: E402

gs = extract.groq_settings()
if not gs["api_key"]:
    sys.exit("GROQ_API_KEY is not set. Copy .env.example to .env and paste your key there.")
client = extract.make_groq_client(gs["api_key"])
try:
    ids = sorted(m.id for m in client.models.list().data)
except Exception as e:
    sys.exit(f"Could not list models: {e}")
print("Models available to your key:")
for i in ids:
    print("  ", i)
for label, model in (("text", gs["text_model"]), ("vision", gs["vision_model"])):
    status = "available" if model in ids else "NOT in your list: set GROQ_%s_MODEL in .env to one of the names above" % label.upper()
    print(f"{label} model {model}: {status}")
try:
    r = client.chat.completions.create(model=gs["text_model"], temperature=0, max_tokens=60, **extract.reasoning_kwargs(gs["text_model"]),
                                       messages=[{"role": "user", "content": 'Reply with the JSON {"ok": true}'}],
                                       response_format={"type": "json_object"})
    print("Test call OK:", r.choices[0].message.content)
except Exception as e:
    print("Test call failed:", e)
