"""Calculation engine. Exact formulas only: no AI, no guessing.
Every money number shown by Tripwire comes from this file."""
import pandas as pd

REQUIRED = ["month", "revenue", "expenses", "ad_spend", "new_customers",
            "previous_customers", "returned_customers", "cash_end"]


def _detect_separator(src) -> str:
    """Read the header only: it has no decimal commas, so this is reliable."""
    if hasattr(src, "readline"):
        pos = src.tell()
        line = src.readline()
        src.seek(pos)
    else:
        with open(src, "rb") as f:
            line = f.readline()
    if isinstance(line, bytes):
        line = line.decode("utf-8-sig", errors="replace")
    counts = {c: line.count(c) for c in (",", ";", "\t")}
    return max(counts, key=counts.get) or ","


def load_csv(src) -> pd.DataFrame:
    try:
        # Excel exports in Tunisia often use ';' and French decimals like 39200,5.
        df = pd.read_csv(src, sep=_detect_separator(src))
    except Exception as exc:
        raise ValueError("Could not read the CSV file: " + str(exc)) from exc
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError("The CSV is missing these columns: " + ", ".join(missing))
    df = df[REQUIRED].copy()
    if len(df) < 5:
        raise ValueError("Please provide at least 5 months of data.")
    numeric = [c for c in REQUIRED if c != "month"]
    for col in numeric:
        s = df[col]
        if not pd.api.types.is_numeric_dtype(s):
            s = s.astype(str).str.strip().str.replace(",", ".", regex=False)
        df[col] = pd.to_numeric(s, errors="coerce")
    bad = [c for c in numeric if df[c].isna().any()]
    if bad:
        raise ValueError("These columns must contain numbers in every row: " + ", ".join(bad))
    df["month"] = df["month"].astype(str).str.strip()
    if (df["month"] == "").any():
        raise ValueError("Every row needs a month, for example 2026-03.")
    if (df["previous_customers"] <= 0).any() or (df["new_customers"] <= 0).any():
        raise ValueError("previous_customers and new_customers must be greater than 0 in every row.")
    return df


def compute_metrics(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["orders"] = d.returned_customers + d.new_customers
    d["profit"] = d.revenue - d.expenses                       # negative = money lost this month
    d["loss"] = (-d.profit).clip(lower=0)                      # monthly loss (burn)
    d["retention"] = d.returned_customers / d.previous_customers * 100
    d["cac"] = d.ad_spend / d.new_customers                    # cost to win 1 customer
    d["aov"] = d.revenue / d.orders                            # average order value
    d["runway"] = d.cash_end / d["loss"].where(d["loss"] > 0)  # months of cash left
    return d


def summarize(d: pd.DataFrame) -> dict:
    first, last = d.iloc[0], d.iloc[-1]
    runway = None if pd.isna(last.runway) else float(last.runway)
    base = {k: float(last[k]) for k in ["revenue", "expenses", "ad_spend", "new_customers",
                                        "previous_customers", "returned_customers", "aov"]}
    base["cash"] = float(last.cash_end)
    return {
        "month_first": first.month, "month_last": last.month,
        "cash": float(last.cash_end), "monthly_loss": float(last["loss"]), "runway_months": runway,
        "retention_start": float(first.retention), "retention_now": float(last.retention),
        "retention_drop_points": round(float(first.retention - last.retention), 1),
        "cac_start": float(first.cac), "cac_now": float(last.cac),
        "cac_increase_pct": round(float((last.cac / first.cac - 1) * 100)),
        "revenue_start": float(first.revenue), "revenue_now": float(last.revenue),
        "base": base,
    }


def scenario(base: dict, ad_cut_pct=20.0, retention_gain_pts=17.0, shipping_discount=2.0,
             ad_efficiency=0.5, var_cost=6.0) -> dict:
    """What-if model. Every assumption is an explicit input that the founder can change.
    - ad_efficiency: share of the ad cut that really loses new customers (0.5 = half)
    - var_cost: cost of materials and packaging per order
    - shipping_discount: DT given away on each order by lowering the shipping price"""
    orders_now = base["new_customers"] + base["returned_customers"]
    other = base["expenses"] - base["ad_spend"] - var_cost * orders_now   # costs that do not move
    ads = base["ad_spend"] * (1 - ad_cut_pct / 100)
    new = base["new_customers"] * (1 - ad_cut_pct / 100 * ad_efficiency)
    ret_now = base["returned_customers"] / base["previous_customers"] * 100
    ret_new = min(100.0, ret_now + retention_gain_pts)
    returned = base["previous_customers"] * ret_new / 100
    orders = new + returned
    revenue = orders * base["aov"]
    expenses = other + ads + var_cost * orders + shipping_discount * orders
    loss = max(0.0, expenses - revenue)
    runway = base["cash"] / loss if loss > 0 else None
    loss_now = max(0.0, base["expenses"] - base["revenue"])
    runway_now = base["cash"] / loss_now if loss_now > 0 else None
    gain = None if (runway is None or runway_now is None) else runway - runway_now
    return {
        "params": {"ad_cut_pct": ad_cut_pct, "retention_gain_pts": retention_gain_pts,
                   "shipping_discount": shipping_discount, "ad_efficiency": ad_efficiency, "var_cost": var_cost},
        "ads": round(ads), "new_customers": round(new), "retention_new": round(ret_new, 1),
        "orders": round(orders), "revenue": round(revenue), "expenses": round(expenses),
        "monthly_loss": round(loss), "monthly_loss_now": round(loss_now),
        "runway_months": None if runway is None else round(runway, 1),
        "runway_now": None if runway_now is None else round(runway_now, 1),
        "runway_gain": None if gain is None else round(gain, 1),
    }


def projection(cash: float, loss: float, months: int = 12) -> list:
    return [round(max(cash - loss * t, 0)) for t in range(months + 1)]
