"""Verify Live LLM mode against the real Anthropic API.

    venv/bin/python scripts/check_live.py

1. loads .env (never prints the key)
2. makes one tiny call to check the key and the model
3. runs the demo analysis and reports which text readers actually used the LLM

Exit code 0 = live mode fully working, 1 = API problem, 2 = no key configured.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from app import ai, calc
from app.pipeline import run_analysis


def main() -> int:
    if ai.mode() == "offline":
        print("OFFLINE - no ANTHROPIC_API_KEY found.")
        print("Copy .env.example to .env and paste your key on the ANTHROPIC_API_KEY line.")
        return 2

    print(f"Configured model: {ai.model_name()}")
    print("Checking the real connection (one short API call)...")
    health = ai.llm_health(force=True)
    print(f"Connection: {health['status']}")
    if health["status"] != "ok":
        print(f"Error: {health['error']}")
        return 1

    print("Running the demo analysis with live text reading (3 more API calls)...")
    result = run_analysis(calc.load_csv(ROOT / "data" / "artisana.csv"))
    signal = result["outside"]["competitors"][0]["signal"]
    methods = {
        "competitor signal": signal["method"] if signal else "none",
        "comments": result["outside"]["comments"]["method"],
        "explanation": result["explanation"]["method"],
    }
    for name, method in methods.items():
        print(f"  {name:18s}: {method}")
    if result["outside"]["comments"].get("fallback_reason"):
        print("  comment fallback   :", result["outside"]["comments"]["fallback_reason"])
    if result["explanation"].get("fallback_reason"):
        print("  explanation fallback:", result["explanation"]["fallback_reason"])

    if all(v == "llm" for v in methods.values()):
        print("PASS - Live LLM mode works end to end. Number checks passed.")
        return 0

    print("PARTIAL - the API works but some LLM output was rejected and fell back to rules/templates.")
    print(f"Last API error: {ai.last_error() or 'none (the LLM output failed validation)'}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
