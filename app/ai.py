"""AI engine. Three modules + safety checks.
  1. Reading text   : extract signals from competitor changes, label customer comments (NLP / LLM)
  2. (anomaly detection lives in anomaly.py: statistics, not an LLM)
  3. Explaining     : write the diagnosis in plain words (LLM), then verify every number.

Two modes:
  - live    : ANTHROPIC_API_KEY is set -> the LLM does the reading and the explaining
  - offline : no key -> rule-based reading + template explanation (the demo never fails)
The LLM never calculates money numbers. It only receives numbers from calc.py and is checked."""
import json, os, re, time
import requests

TOPICS = ["shipping_price", "product_quality", "delivery_delay", "product_price", "other"]
SENTIMENTS = ["positive", "negative", "neutral"]

FREE_MODEL = "gemini-3.8-flash"       # Gemini free tier, no card needed
FREE_GROQ_MODEL = "qwen/qwen3.8-27b"  # Groq free tier; non-reasoning model keeps prompts within free TPM limits
PAID_MODEL = "claude-sonnet-5-5"

_LAST_ERROR = None
_HEALTH = None  # (checked_at_monotonic, result) - cached for 5 minutes


def provider() -> str:
    """anthropic (paid), gemini or groq (free tiers). Auto-detected from the key."""
    explicit = os.getenv("TRIPWIRE_PROVIDER", "").strip().lower()
    if explicit in ("anthropic", "gemini", "groq"):
        return explicit
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("GROQ_API_KEY"):
        return "groq"
    return "none"


def _key() -> str:
    names = {"anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}
    return os.getenv(names.get(provider(), ""), "")


def mode() -> str:
    return "live" if provider() in ("anthropic", "gemini", "groq") and _key() else "offline"


def model_name() -> str:
    configured = os.getenv("TRIPWIRE_MODEL", "").strip()
    p = provider()
    if p == "gemini":
        # Ignore a leftover model name from another provider in .env.
        return configured if configured.startswith("gemini-") else FREE_MODEL
    if p == "groq":
        return configured if configured and not configured.startswith(("claude-", "gemini-")) else FREE_GROQ_MODEL
    return configured or PAID_MODEL


def _redact(text: str) -> str:
    """Never echo any API key back to the UI or the logs."""
    for name in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY"):
        key = os.getenv(name)
        if key:
            text = text.replace(key, "***")
    return text


def _describe_error(exc: Exception) -> str:
    return _redact(f"{type(exc).__name__}: {exc}")[:300]


def last_error() -> str | None:
    return _LAST_ERROR


def llm_health(force: bool = False) -> dict:
    """Make one tiny real API call so the UI badge tells the truth.

    Without a key the result is 'offline'. With a key it is 'ok' only if
    Anthropic actually answers; a wrong key or model gives 'error'.
    """
    global _HEALTH
    if mode() == "offline":
        return {"status": "offline", "model": None, "error": None}
    now = time.monotonic()
    if not force and _HEALTH and now - _HEALTH[0] < 300:
        return _HEALTH[1]
    result = {"status": "error", "model": model_name(), "error": None}
    try:
        if "OK" in _call("Reply with exactly: OK", "Ping", 24).upper():
            result["status"] = "ok"
        else:
            result["error"] = "Unexpected reply from the model (expected OK)."
    except Exception as exc:
        result["error"] = _describe_error(exc)
    _HEALTH = (now, result)
    return result


def _anthropic_call(system: str, user: str, max_tokens: int) -> str:
    from anthropic import Anthropic
    client = Anthropic(timeout=30.0, max_retries=2)
    msg = client.messages.create(model=model_name(), max_tokens=max_tokens, system=system,
                                 messages=[{"role": "user", "content": user}])
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _gemini_call(system: str, user: str, max_tokens: int) -> str:
    """Free tier, no card. Uses the standard generateContent REST endpoint."""
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           + model_name() + ":generateContent")
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0},
    }
    r = requests.post(url, headers={"x-goog-api-key": _key(), "Content-Type": "application/json"},
                      json=payload, timeout=30)
    if not r.ok:
        raise RuntimeError(f"Gemini API {r.status_code}: {r.text[:300]}")
    data = r.json()
    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
    if not text:
        raise RuntimeError("Gemini returned no text: " + json.dumps(data)[:300])
    return text


def _groq_call(system: str, user: str, max_tokens: int) -> str:
    """Groq free tier, no card. OpenAI-compatible chat completions endpoint."""
    payload = {
        "model": model_name(),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "temperature": 0,
    }
    last = ""
    # Reasoning models can spend the whole budget on "reasoning" and return no
    # content. Retry those only; the free Qwen tier has a tight output-token cap.
    budgets = (max_tokens, max(max_tokens * 2, 1024)) if "gpt-oss" in model_name() else (max_tokens,)
    for budget in budgets:
        payload["max_tokens"] = budget
        r = requests.post("https://api.groq.com/openai/v1/chat/completions",
                          headers={"Authorization": "Bearer " + _key(), "Content-Type": "application/json"},
                          json=payload, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Groq API {r.status_code}: {r.text[:300]}")
        data = r.json()
        choices = data.get("choices") or []
        text = (choices[0].get("message") or {}).get("content", "") if choices else ""
        if text:
            return text
        last = json.dumps(data)[:300]
    raise RuntimeError("Groq returned no text: " + last)


def _call(system: str, user: str, max_tokens: int = 1500) -> str:
    global _LAST_ERROR
    try:
        p = provider()
        if p == "gemini":
            text = _gemini_call(system, user, max_tokens)
        elif p == "groq":
            text = _groq_call(system, user, max_tokens)
        else:
            text = _anthropic_call(system, user, max_tokens)
        _LAST_ERROR = None
        return text
    except Exception as exc:
        _LAST_ERROR = _describe_error(exc)
        raise


def _json(text: str):
    text = text.strip()
    m = re.search(r"[\[{].*[\]}]", text, re.S)
    return json.loads(m.group(0) if m else text)


# ---------- number safety check ----------
def _norm(text: str) -> str:
    text = text.replace("\u202f", " ").replace("\u00a0", " ")
    text = re.sub(r"(?<=\d)[ ,](?=\d{3}\b)", "", text)      # 40 000 / 40,000 -> 40000
    return text


def _numbers(text: str) -> set:
    return {round(float(x), 1) for x in re.findall(r"\d+(?:\.\d+)?", _norm(text))}


def unverified_numbers(output_text: str, package: dict) -> list:
    """Numbers written by the LLM that do not exist in the data it received."""
    allowed = _numbers(json.dumps(package, ensure_ascii=False))
    return sorted(n for n in _numbers(output_text) if n not in allowed)


def _same(text: str, pool: str) -> bool:
    f = lambda s: re.sub(r"\s+", " ", s.lower()).strip()
    return f(text) in f(pool)


# ---------- module 1a: competitor changes -> signal ----------
SHIP = re.compile(r"ship|livraison|delivery|expédition", re.I)
AMT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:DT|TND|dinars?)", re.I)
FREE = re.compile(r"\b(free|gratuit\w*|offert\w*)\b", re.I)
PROMO = re.compile(r"\b(soldes?|promo(?:tion)?s?|remise|discount|offre|sale|-\s*\d{1,2}\s*%|\d{1,2}\s*%\s*off|black\s*friday|liquidation)\b", re.I)


def _rules_signal(ch: dict):
    added, removed = ch["added"], ch["removed"]
    sa = [l for l in added if SHIP.search(l)]
    sr = [l for l in removed if SHIP.search(l)]
    if sa or sr:
        old = next((m.group(1) + " DT" for l in sr for m in [AMT.search(l)] if m), "paid" if sr else None)
        new = None
        for l in sa:
            if FREE.search(l):
                new = "free (0 DT)"; break
            m = AMT.search(l)
            if m:
                new = m.group(1) + " DT"; break
        return {"type": "shipping_fee", "old": old, "new": new, "evidence": (sa or sr)[0]}
    pr, pa = [l for l in removed if PROMO.search(l)], [l for l in added if PROMO.search(l)]
    if pa or pr:
        pct = next((re.search(r"(\d{1,2}\s*%)", l).group(1) for l in pa + pr if re.search(r"\d{1,2}\s*%", l)), None)
        new = pct or (pa[0][:60] if pa else "promotion")
        old = pr[0][:60] if pr else None
        return {"type": "promotion", "old": old, "new": new, "evidence": (pa or pr)[0]}
    if any(AMT.search(l) for l in added + removed):
        old = next((m.group(1) + " DT" for l in removed for m in [AMT.search(l)] if m), None)
        new = next((m.group(1) + " DT" for l in added for m in [AMT.search(l)] if m), None)
        return {"type": "price", "old": old, "new": new, "evidence": (added or removed)[0]}
    if added or removed:
        return {"type": "other", "old": None, "new": None, "evidence": (added or removed)[0]}
    return None


EXTRACT_SYSTEM = (
    "You read what changed on a competitor web page. Extract only what is written in the lines. "
    "Look especially for soldes, promotions, remises, discounts, free delivery, price changes, or new offers. "
    "Never guess. Answer with JSON only: "
    '{"type": "shipping_fee|price|promotion|other|none", "old": string or null, "new": string or null, '
    '"evidence": "a sentence copied exactly from the lines"}')


SNAPSHOT_SYSTEM = (
    "You read a competitor page snapshot. Extract the most relevant business signal for a small business owner: "
    "shipping/delivery, prices, promotions/soldes, or a key offer. Only use what is written. "
    "Answer with JSON only: "
    '{"type":"shipping_fee|price|promotion|other|none","old":null,"new":string or null,'
    '"evidence":"a sentence copied exactly from the lines","summary":"one short factual sentence"}')


def extract_signal(ch: dict):
    first = bool(ch.get("first_snapshot"))
    if not ch.get("changed") and not first:
        return None
    lines = ch.get("snapshot_lines", []) if first else (ch.get("added", []) + ch.get("removed", []))
    sig, method = None, "rules"
    if mode() == "live":
        try:
            system = SNAPSHOT_SYSTEM if first else EXTRACT_SYSTEM
            user = {"competitor": ch["name"], "page_lines": lines[:30]} if first else {
                "competitor": ch["name"], "removed_lines": ch["removed"], "added_lines": ch["added"]}
            out = _json(_call(system, json.dumps(user, ensure_ascii=False), 140))
            pool = " ".join(lines)
            ok = out.get("type") in {"shipping_fee", "price", "promotion", "other"} and _same(str(out.get("evidence", "")), pool)
            nums = _numbers(str(out.get("old")) + " " + str(out.get("new")))
            ok = ok and nums <= _numbers(pool)
            if first and out.get("type") == "other" and not str(out.get("new") or "").strip():
                ok = False
            if ok:
                sig = {k: out.get(k) for k in ("type", "old", "new", "evidence")}
                if first:
                    sig["summary"] = str(out.get("summary") or "")[:180]
                method = "llm"
        except Exception:
            sig = None
    if sig is None:
        pseudo = {"added": lines, "removed": []} if first else ch
        sig = _rules_signal(pseudo)
        if sig and first and sig.get("type") == "other":
            sig = None
    if sig is None:
        return None
    what = {"shipping_fee": "its shipping fee", "price": "its prices", "promotion": "its promotion"}.get(sig["type"], "its page")
    if first:
        summary = sig.get("summary") or f"{ch['name']} page shows {what}: {sig.get('new') or sig.get('evidence', '')[:80]}."
        sig.update({"competitor": ch["name"], "source": ch["url"], "date": ch.get("observed_on", ""), "method": method,
                    "summary": summary, "first_snapshot": True})
    else:
        sig.update({"competitor": ch["name"], "source": ch["url"], "date": ch.get("observed_on", ""), "method": method,
                    "summary": f"{ch['name']} changed {what}: {sig['old'] or 'before'} \u2192 {sig['new'] or 'now'}."})
    return sig


# ---------- module 1b: customer comments -> topic + feeling ----------
NEG = ["expensive", "too much", "cher", "élevé", "eleve", "problem", "cancel", "switched", "ailleurs", "wait", "pity",
       "crack", "late", "slow", "higher", "elsewhere", "retard", "lent", "small"]
POS = ["beautiful", "love", "great", "excellent", "lovely", "nice", "magnifique", "thank", "good", "fast", "rapide",
       "quickly", "loved"]
PRICEW = ["expensive", "price", "prix", "fee", "frais", "cost", "free", "gratuit", "cher", "cheap", "too much", "élevé"]


def _rules_label(text: str) -> dict:
    t = text.lower()
    neg = any(w in t for w in NEG)
    pos = any(w in t for w in POS)
    if SHIP.search(t) and any(w in t for w in PRICEW):
        topic = "shipping_price"
    elif any(w in t for w in ["late", "slow", "retard", "lent"]):
        topic = "delivery_delay"
    elif any(w in t for w in ["crack", "broken", "cassé", "damaged", "quality", "craftsmanship", "design", "pattern", "beautiful"]):
        topic = "product_quality"
    else:
        topic = "other"
    sent = "negative" if neg else ("positive" if pos else "neutral")
    if topic == "shipping_price" and not neg and pos:
        sent = "positive"
    return {"topic": topic, "sentiment": sent}


LABEL_SYSTEM = (
    "Classify every customer comment (English or French). Return ONLY a compact JSON array of codes, no markdown or explanation. "
    "Use exactly one 3-letter code per input comment, in the same order. Topic prefix: "
    "SP=shipping_price, PQ=product_quality, DD=delivery_delay, PP=product_price, OT=other. "
    "Sentiment suffix: N=negative, P=positive, U=neutral. Example: [\"SPN\",\"PQP\",\"OTU\"]. "
    "Do not omit or combine comments.")


def _normal_topic(value) -> str | None:
    text = re.sub(r"[^a-z]+", "_", str(value).strip().lower()).strip("_")
    aliases = {"shipping": "shipping_price", "delivery_price": "shipping_price", "shipping_cost": "shipping_price",
               "delivery_cost": "shipping_price", "shipping_fee": "shipping_price", "quality": "product_quality",
               "product": "product_quality", "delay": "delivery_delay", "delivery": "delivery_delay",
               "price": "product_price", "other_topic": "other"}
    text = aliases.get(text, text)
    return text if text in TOPICS else None


def _normal_sentiment(value) -> str | None:
    text = str(value).strip().lower().split()[0].strip(".,:;!") if value is not None else ""
    if text in {"positive", "negative", "neutral"}:
        return text
    if text in {"unhappy", "complaint", "bad"}:
        return "negative"
    if text in {"happy", "satisfied", "good"}:
        return "positive"
    return None


def analyze_comments(df, recent_from: str) -> dict:
    items = [{"id": int(i), "date": r.date, "text": r.text} for i, r in df.reset_index(drop=True).iterrows()]
    labels, method = None, "rules"
    fallback_reason = None
    if mode() == "live":
        try:
            out = _json(_call(LABEL_SYSTEM, json.dumps([{"id": x["id"], "text": x["text"]} for x in items], ensure_ascii=False), 300))
            if isinstance(out, dict):
                out = out.get("items", out.get("comments", out.get("labels")))
            if isinstance(out, list) and len(out) == len(items):
                normalized = {}
                ordered = {}
                code_topics = {"SP": "shipping_price", "PQ": "product_quality", "DD": "delivery_delay",
                               "PP": "product_price", "OT": "other"}
                code_sentiments = {"N": "negative", "P": "positive", "U": "neutral"}
                for index, obj in enumerate(out):
                    if isinstance(obj, str) and len(obj.strip()) == 3:
                        code = obj.strip().upper()
                        obj = {"id": items[index]["id"], "topic": code_topics.get(code[:2]),
                               "sentiment": code_sentiments.get(code[2:])}
                    elif isinstance(obj, (list, tuple)) and len(obj) == 3:
                        obj = {"id": obj[0], "topic": obj[1], "sentiment": obj[2]}
                    if not isinstance(obj, dict):
                        continue
                    topic = _normal_topic(obj.get("topic"))
                    sentiment = _normal_sentiment(obj.get("sentiment"))
                    if topic and sentiment:
                        ordered[items[index]["id"]] = {"topic": topic, "sentiment": sentiment}
                        try:
                            normalized[int(obj.get("id", items[index]["id"]))] = {"topic": topic, "sentiment": sentiment}
                        except (TypeError, ValueError):
                            pass
                expected = {x["id"] for x in items}
                if set(normalized) == expected:
                    labels = normalized
                elif len(ordered) == len(items):
                    # Some models renumber IDs, but preserve list order. Since the
                    # request and response have equal lengths, align by position.
                    labels = ordered
                if labels is not None:
                    method = "llm"
                else:
                    fallback_reason = "The LLM labels did not match the requested comment IDs or allowed labels."
        except Exception as exc:
            labels = None
            fallback_reason = _describe_error(exc)
    if labels is None:
        labels = {x["id"]: _rules_label(x["text"]) for x in items}
    for x in items:
        x.update(labels[x["id"]])
    recent = [x for x in items if x["date"] >= recent_from]
    neg_recent = [x for x in recent if x["sentiment"] == "negative"]
    ship_recent = [x for x in neg_recent if x["topic"] == "shipping_price"]
    topics = {}
    for x in neg_recent:
        topics[x["topic"]] = topics.get(x["topic"], 0) + 1
    result = {"method": method, "items": items, "recent_from": recent_from, "total": len(items),
              "negative_recent": len(neg_recent), "shipping_negative_recent": len(ship_recent),
              "shipping_share_pct": round(100 * len(ship_recent) / len(neg_recent)) if neg_recent else 0,
              "negative_by_topic": topics}
    if fallback_reason:
        result["fallback_reason"] = fallback_reason
    return result


# ---------- module 3: explanation ----------
def _n(x, d=0):
    s = f"{x:,.{d}f}".replace(",", " ")
    return s[:-2] if d and s.endswith(".0") else s


DECISION_TEXT = {
    "continue": ("Your business looks healthy. Keep going and keep watching.",
                 ["Keep your plan.", "Keep the alarm running every month.", "Study new chances when they appear."]),
    "improve": ("Your idea still works, but price pressure is draining your cash. Fix the weak points now.",
                ["Ask customers who left why they left.", "Compare your ad channels and stop the weakest one.",
                 "Delay new hiring or expansion until customers come back."]),
    "pivot": ("The tests do not give you enough time. Think about changing direction.",
              ["Test a new customer group or product with a small budget.", "Talk to 10 customers before you decide.",
               "Protect your cash while you test."]),
    "explore": ("Nothing is wrong, and the market shows a chance worth studying.",
                ["Study the opportunity with a small test.", "Check that it fits your customers.", "Keep watching your numbers."]),
    "recheck": ("Warning signs exist, but the cause is not clear. Collect more evidence first.",
                ["Add more outside sources.", "Interview customers who left.", "Run the alarm again next month."]),
}


def template_explanation(p: dict) -> dict:
    m, t = p["metrics"], p["test"]
    dr = m["retention_drop_points"]
    verb = "fell" if dr > 0 else "rose"
    cverb = "rose" if m["cac_increase_pct"] > 0 else "fell"
    if m["runway_months"] is None:
        cash_fact = f"Cash left is {_n(m['cash'])} DT. The business is not losing money this month."
    else:
        cash_fact = f"Cash left is {_n(m['cash'])} DT. At the current loss of {_n(m['monthly_loss'])} DT per month, it lasts {m['runway_months']:g} months."
    facts = [f"Customers who come back {verb} from {m['retention_start']:g}% to {m['retention_now']:g}% ({abs(dr):g} points).",
             (f"The cost to win 1 customer {cverb} from {m['cac_start']:g} to {m['cac_now']:g} DT ({m['cac_increase_pct']:+d}%)."
              if m["cac_increase_pct"] else f"The cost to win 1 customer stayed at {m['cac_now']:g} DT."),
             cash_fact]
    ew = p.get("early_warning")
    if ew:
        then = f" Cash then still lasted {ew['runway_then']:g} months." if ew.get("runway_then") else ""
        facts.append(f"Tripwire's first alarm was in {ew['month']}, when {ew['label'].lower()} was {ew['value']:g}{ew['unit']}. That is {ew['months_earlier']} months earlier.{then}")
    causes = []
    for c in p["outside"]["competitors"]:
        causes.append(f"{c['competitor']} changed its {c['type'].replace('_', ' ')} from {c['old'] or 'before'} to {c['new'] or 'now'} (seen {c['date']}).")
    cm = p["outside"].get("comments")
    if cm and cm["negative_recent"]:
        causes.append(f"{cm['shipping_negative_recent']} of {cm['negative_recent']} negative comments since {cm['recent_from']} are about the shipping price ({cm['shipping_share_pct']}%).")
    for n in p["outside"]["news"]:
        if n["tag"] == "price_pressure":
            causes.append(f"News: {n['title']} ({n['date']}).")
    if not causes:
        causes.append("No outside cause found yet.")
    ship = any(c["type"] == "shipping_fee" for c in p["outside"]["competitors"])
    if p["advice"]["code"] in ("improve", "pivot"):
        what = "Will a lower shipping price bring customers back?" if ship else "Will the tested changes really work?"
        check = [f"{what} The test assumes +{t['retention_gain_pts']:g} points of returning customers. This is an assumption, not a fact.",
                 "Do these signals apply to all your customers, or only to some regions?"]
    else:
        check = ["Keep checking the numbers every month.", "Add more outside sources to see changes earlier."]
    head, steps = DECISION_TEXT[p["advice"]["code"]]
    return {"headline": head, "facts": facts, "likely_causes": causes, "to_check": check, "next_steps": steps}


EXPLAIN_SYSTEM = (
    "You are the explainer of Tripwire, an alarm for startups. You receive a JSON package of facts. "
    "Write for a founder in very simple English. Rules: use ONLY the information in the package. "
    "Do not calculate. Do not invent numbers: every number you write must appear in the package. "
    "Separate facts, likely causes (outside signals, with their source and date) and things to check. "
    "Never say a cause is certain. The decision in 'advice' is already made by rules: explain it, do not change it. "
    'Answer with JSON only: {"headline": string, "facts": [string], "likely_causes": [string], '
    '"to_check": [string], "next_steps": [string]}. Give exactly 2 short items per list; keep each under 12 words.')


def explain(p: dict) -> dict:
    fallback_reason = None
    if mode() == "live":
        feedback = ""
        for _ in range(2):
            try:
                out = _json(_call(EXPLAIN_SYSTEM, json.dumps(p, ensure_ascii=False) + feedback, 450))
                keys = ["headline", "facts", "likely_causes", "to_check", "next_steps"]
                if all(k in out for k in keys) and all(isinstance(out[k], list) for k in keys[1:]):
                    valid_text = all(isinstance(item, str) for key in keys[1:] for item in out[key])
                    if not isinstance(out["headline"], str) or not valid_text:
                        fallback_reason = "LLM response did not contain text in the required report fields."
                        continue
                    bad = unverified_numbers(json.dumps(out, ensure_ascii=False), p)
                    if not bad:
                        return {**{k: out[k] for k in keys}, "method": "llm", "verified": True}
                    fallback_reason = f"LLM response used unverified number(s): {bad}"
                    feedback = f"\n\nYour last answer used numbers that are not in the data: {bad}. Rewrite using only numbers from the package."
                else:
                    fallback_reason = "LLM response did not match the required report format."
            except Exception as exc:
                fallback_reason = _describe_error(exc)
                break
    out = template_explanation(p)
    out.update({"method": "template", "verified": True})
    if mode() == "live":
        out["fallback_reason"] = fallback_reason or last_error() or "No valid LLM response was returned."
    return out
