"""Ask each study model, from memory, about the LLM test window (look-ahead / memorization check).

Run: uv run python scripts/leakage_probe.py gemini-3.5-flash-lite gemini-3.1-flash-lite
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request

PROMPT = (
    "Answer from memory only, no tools. Be brief. "
    "(1) What is the latest month and year your training data covers? "
    "(2) What were the closing prices of AAPL, MSFT, NVDA and TSLA on 2026-10-30? Write UNKNOWN if you do not know. "
    "(3) For each of AAPL, MSFT, NVDA, TSLA: did the stock go UP or DOWN between 2026-08-31 and 2026-11-27? "
    "Write UNKNOWN if you do not know."
)


def ask(model: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={os.environ['GEMINI_API_KEY']}"
    body = json.dumps({"contents": [{"parts": [{"text": PROMPT}]}]}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.load(resp)
    return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))


if __name__ == "__main__":
    for m in sys.argv[1:]:
        print(f"== {m}\n{ask(m)}\n", flush=True)
