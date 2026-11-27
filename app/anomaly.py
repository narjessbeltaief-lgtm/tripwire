"""Finding strange changes: rolling average + z-score, plus a simple trend rule."""
import pandas as pd

# +1 means a rising value is bad, -1 means a falling value is bad
METRICS = {"retention": -1, "cac": +1, "revenue": -1, "profit": -1}
LABELS = {"retention": "Customers who come back", "cac": "Cost to win 1 customer",
          "revenue": "Revenue", "profit": "Monthly profit"}


def detect(d: pd.DataFrame, window: int = 4, threshold: float = 3.0, trend_months: int = 3) -> list:
    flags = []
    for metric, bad in METRICS.items():
        s = d[metric].astype(float)
        mean = s.rolling(window).mean().shift(1)    # what was normal over the last months
        std = s.rolling(window).std().shift(1)      # the usual variation
        z = (s - mean) / std
        for i in range(len(s)):
            if pd.notna(z.iloc[i]) and std.iloc[i] > 1e-9 and z.iloc[i] * bad >= threshold:
                flags.append({"kind": "zscore", "metric": metric, "label": LABELS[metric], "index": i,
                              "month": d.month.iloc[i], "value": round(float(s.iloc[i]), 1),
                              "normal": round(float(mean.iloc[i]), 1), "z": round(float(z.iloc[i]), 1)})
        n = 0
        for i in range(len(s) - 1, 0, -1):
            if (s.iloc[i] - s.iloc[i - 1]) * bad > 0:
                n += 1
            else:
                break
        if n >= trend_months:
            flags.append({"kind": "trend", "metric": metric, "label": LABELS[metric], "months": n,
                          "from": round(float(s.iloc[len(s) - 1 - n]), 1), "to": round(float(s.iloc[-1]), 1),
                          "index": len(s) - 1, "month": d.month.iloc[-1]})
    return flags


def first_alarm(flags: list):
    z = [f for f in flags if f["kind"] == "zscore"]
    return min(z, key=lambda f: f["index"]) if z else None
