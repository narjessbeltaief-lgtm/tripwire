"""Pipeline: collect -> calculate -> detect -> read outside -> test -> decide -> explain."""
import datetime as dt
import numpy as np
from . import ai, calc, collector
from .anomaly import detect, first_alarm

PRICE_WORDS = ["shipping", "delivery rates", "price", "free", "livraison", "prix", "frais", "gratuit", "paiement à la livraison"]
OPP_WORDS = ["demand", "rebound", "growth", "export", "opens", "croissance", "tourisme", "artisanat", "lance", "boom"]
DECISIONS = {"continue": "Continue", "improve": "Improve", "pivot": "Pivot", "explore": "Explore", "recheck": "Re-check"}


def clean(o):
    if isinstance(o, dict): return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)): return None if np.isnan(o) else float(o)
    if isinstance(o, np.integer): return int(o)
    return o


def tag_news(items):
    out = []
    for n in items:
        t = n["title"].lower()
        tag = "opportunity" if any(w in t for w in OPP_WORDS) else ("price_pressure" if any(w in t for w in PRICE_WORDS) else "other")
        out.append({**n, "tag": tag})
    return out


def decide(summ, flags, comp_signals, scen, news):
    runway = summ["runway_months"]
    flagged = sorted({f["label"] for f in flags})
    cause = any(s and s["type"] in ("shipping_fee", "price", "promotion") for s in comp_signals)
    opp = [n for n in news if n["tag"] == "opportunity"]
    gain = scen["runway_gain"] or 0
    reasons = []
    if not flags:
        if runway is None or runway >= 12:
            code = "continue"; reasons.append("No warning sign in the data, and cash lasts 12 months or more.")
        elif opp:
            code = "explore"; reasons.append("No warning sign, and the market shows an opportunity.")
        else:
            code = "improve"; reasons.append("No alarm, but cash lasts less than 12 months.")
    else:
        reasons.append("Early warnings on: " + ", ".join(flagged).lower() + ".")
        if not cause:
            code = "recheck"; reasons.append("No outside cause found yet, so more evidence is needed.")
        elif gain >= 1.5:
            code = "improve"
            reasons.append("An outside cause was found: " + next(s["summary"] for s in comp_signals if s))
            reasons.append(f"The test adds {gain:g} months of cash.")
        else:
            code = "pivot"
            reasons.append(f"An outside cause was found, but the test adds only {gain:g} months of cash.")
    return {"code": code, "label": DECISIONS[code], "reasons": reasons}


def run_analysis(df, startup="Artisana", industry="Online shop", competitor_sources=None,
                 comments_data=None, use_configured_comments=True, discover_competitors=False):
    d = calc.compute_metrics(df)
    summ = calc.summarize(d)
    flags = detect(d)
    alarm = first_alarm(flags)
    n = len(d)
    ew = None
    if alarm:
        ew = {"month": alarm["month"], "metric": alarm["metric"], "label": alarm["label"], "value": alarm["value"],
              "unit": {"retention": "%", "cac": " DT", "revenue": " DT", "profit": " DT"}[alarm["metric"]],
              "months_earlier": n - 1 - alarm["index"], "runway_then": None if np.isnan(d.runway.iloc[alarm["index"]]) else round(float(d.runway.iloc[alarm["index"]]), 1)}
    src = collector.load_sources()
    comps = []
    configured_competitors = src.get("competitors", []) if competitor_sources is None else competitor_sources
    discovery_note = None
    if not configured_competitors and discover_competitors and industry:
        try:
            configured_competitors = collector.discover_competitors(industry)
            if configured_competitors:
                discovery_note = "Auto-discovered; verify relevance."
            else:
                discovery_note = "No clear competitor found. Add a URL."
        except Exception as e:
            discovery_note = "Discovery failed."
    for s in configured_competitors:
        try:
            ch = collector.competitor_change(s)
            comps.append({"change": ch, "signal": ai.extract_signal(ch)})
        except Exception as e:
            comps.append({"change": {"name": s["name"], "url": s["url"], "changed": False, "added": [], "removed": [], "error": str(e)}, "signal": None})
    signals = [c["signal"] for c in comps if c["signal"]]
    recent_from = d.month.iloc[max(0, n - 4)] + "-01"
    comments = None
    comments_error = None
    comments_path = None
    try:
        if comments_data is not None:
            comments_path = comments_data
            comments_label = "Uploaded customer comments CSV"
        elif use_configured_comments:
            comments_path = src["comments"]
            comments_label = src.get("comments_label", "Configured customer comments CSV")
        if comments_path is not None:
            comments = ai.analyze_comments(collector.load_comments(comments_path), recent_from)
            comments["source_label"] = comments_label
    except Exception as e:
        comments_error = str(e)
    news = tag_news(collector.load_news(src.get("news", {}), industry))
    scen = calc.scenario(summ["base"])
    proj = {"baseline": calc.projection(summ["cash"], summ["monthly_loss"]),
            "scenario": calc.projection(summ["cash"], scen["monthly_loss"])}
    decision = decide(summ, flags, signals, scen, news)
    pkg = {
        "startup": startup, "month": summ["month_last"],
        "metrics": {"retention_start": round(summ["retention_start"], 1), "retention_now": round(summ["retention_now"], 1),
                    "retention_drop_points": summ["retention_drop_points"], "cac_start": round(summ["cac_start"], 1),
                    "cac_now": round(summ["cac_now"], 1), "cac_increase_pct": summ["cac_increase_pct"],
                    "cash": round(summ["cash"]), "monthly_loss": round(summ["monthly_loss"]),
                    "runway_months": round(summ["runway_months"], 1) if summ["runway_months"] else None},
        "early_warning": ew,
        "outside": {"competitors": [{"competitor": s["competitor"], "type": s["type"], "old": s["old"], "new": s["new"],
                                     "date": s["date"], "source": s["source"], "evidence": s["evidence"]} for s in signals],
                    "comments": None if not comments else {k: comments[k] for k in ("recent_from", "negative_recent", "shipping_negative_recent", "shipping_share_pct", "source_label")},
                    "news": [{"title": x["title"][:180], "source": x.get("source", "")[:80], "date": x["date"], "tag": x["tag"]}
                             for x in news[:6]]},
        "test": {"ad_cut_pct": scen["params"]["ad_cut_pct"], "retention_gain_pts": scen["params"]["retention_gain_pts"],
                 "shipping_discount": scen["params"]["shipping_discount"], "runway_now": scen["runway_now"],
                 "runway_new": scen["runway_months"], "gain": scen["runway_gain"], "monthly_loss_new": scen["monthly_loss"]},
        "advice": decision,
    }
    expl = ai.explain(pkg)
    cols = ["month", "revenue", "expenses", "profit", "retention", "cac", "cash_end", "runway"]
    return clean({
        "startup": startup, "industry": industry,
        "ai": {"mode": ai.mode(), "provider": ai.provider(), "model": ai.model_name() if ai.mode() == "live" else None},
        "comments_error": comments_error,
        "months": list(d.month), "table": d[cols].round(1).to_dict("records"),
        "series": {"retention": list(d.retention.round(1)), "cac": list(d.cac.round(1)), "cash": list(d.cash_end),
                   "profit": list(d.profit)},
        "summary": summ, "flags": flags, "early_warning": ew,
        "outside": {"competitors": comps, "comments": comments, "news": news, "competitor_note": discovery_note},
        "scenario": scen, "projection": proj, "decision": decision, "explanation": expl,
        "generated": dt.date.today().isoformat(),
    })
