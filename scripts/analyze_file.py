"""Run Tripwire on YOUR CSV and print the report in the terminal.

    venv/bin/python scripts/analyze_file.py /path/to/my_shop.csv

Use data/my_shop_TEMPLATE.csv as the column reference. Comma or semicolon
separators and French decimal commas (39200,5) are accepted.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from app import calc
from app.pipeline import run_analysis


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: venv/bin/python scripts/analyze_file.py /path/to/my_shop.csv")
        return 2
    path = Path(sys.argv[1]).expanduser()
    if not path.exists():
        print(f"File not found: {path}")
        return 2
    try:
        result = run_analysis(calc.load_csv(path), path.stem, "My shop")
    except ValueError as exc:
        print(f"CSV problem: {exc}")
        return 2

    s = result["summary"]
    print(f"\n=== {result['startup']} — {s['month_first']} to {s['month_last']} ===")
    print(f"AI: {result['ai']['mode']}" + (f" ({result['ai']['model']})" if result['ai']['model'] else ""))
    print(f"Cash: {s['cash']:.0f} DT | monthly loss: {s['monthly_loss']:.0f} DT | runway: "
          f"{'no loss' if s['runway_months'] is None else format(s['runway_months'], '.1f') + ' months'}")
    print(f"Returning customers: {s['retention_start']:.1f}% -> {s['retention_now']:.1f}% "
          f"| cost per customer: {s['cac_start']:.1f} -> {s['cac_now']:.1f} DT")
    print(f"Decision: {result['decision']['label']}")
    print("Facts:")
    for line in result["explanation"]["facts"]:
        print("  -", line)
    print("Likely causes:")
    for line in result["explanation"]["likely_causes"]:
        print("  -", line)
    print(f"Sources read: {len(result['outside']['news'])} news items, "
          f"{(result['outside']['comments'] or {}).get('total', 0)} comments, "
          f"{len(result['outside']['competitors'])} competitor pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
