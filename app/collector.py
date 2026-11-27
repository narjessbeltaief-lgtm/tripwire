"""Data collector: gets outside information (competitor pages, customer comments, news)."""
import datetime as dt, difflib, ipaddress, json, re, time
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus, urlsplit
from pathlib import Path
import pandas as pd
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "data" / "snapshots"
_NEWS_CACHE = {}
NEWS_CACHE_SECONDS = 600


def _resolve(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else ROOT / q


def load_sources() -> dict:
    return json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))


def competitor_source(url: str) -> dict:
    """Validate a user-entered public competitor page URL."""
    value = str(url or "").strip()
    parsed = urlsplit(value)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
        raise ValueError("Enter a complete public http(s) competitor page URL.")
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".localhost", ".internal", ".test", ".invalid")):
        raise ValueError("Competitor URL must be a public website, not a local address.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError as exc:
        # Domain names are allowed; invalid IPv4-looking literals are not.
        if re.fullmatch(r"[0-9.]+", host):
            raise ValueError("Enter a valid public competitor page URL.") from exc
    else:
        if not ip.is_global:
            raise ValueError("Competitor URL must use a public IP address.")
    try:
        parsed.port  # force validation of malformed ports
    except ValueError as exc:
        raise ValueError("Enter a valid port in the competitor URL.") from exc
    return {"name": host, "url": value}


def page_text(location: str) -> str:
    """Download a web page (or read a local file) and return its visible text, one line per row."""
    if location.startswith("http"):
        response = requests.get(location, timeout=15, headers={"User-Agent": "Mozilla/5.0 (compatible; TripwireMonitor/1.0)"})
        response.raise_for_status()
        html = response.text
    else:
        html = _resolve(location).read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in soup.get_text("\n").split("\n")]
    return "\n".join(ln for ln in lines if ln)


_VOLATILE = re.compile(
    r"(ferme dans|ouvre dans|open now|closed now|\b\d+\s*min\b|\b\d{1,2}:\d{2}\b|"
    r"aujourd'hui|today|hier|yesterday|il y a \d+|^\d+\s*(avis|reviews?)$)",
    re.I,
)


def _meaningful_change(line: str) -> bool:
    s = re.sub(r"\s+", " ", str(line)).strip()
    if len(s) < 4 or len(s) > 180:
        return False
    if _VOLATILE.search(s):
        return False
    return True


def competitor_change(src: dict) -> dict:
    """Compare today's page with the previous version and keep only what changed."""
    new = page_text(src["url"])
    old = None
    if src.get("previous"):
        old = page_text(src["previous"])
    elif src["url"].startswith("http"):
        SNAP.mkdir(parents=True, exist_ok=True)
        f = SNAP / (re.sub(r"[^a-z0-9]+", "_", src["url"].lower())[:80] + ".txt")
        old = f.read_text(encoding="utf-8") if f.exists() else None
        f.write_text(new, encoding="utf-8")
    if old is None:
        snapshot_lines = [ln for ln in new.split("\n") if _meaningful_change(ln)][:40]
        return {"name": src["name"], "url": src["url"], "changed": False, "added": [], "removed": [],
                "first_snapshot": True, "snapshot_lines": snapshot_lines,
                "note": "Baseline saved. Insight below."}
    removed, added = [], []
    for ln in difflib.ndiff(old.split("\n"), new.split("\n")):
        if ln.startswith("- "): removed.append(ln[2:])
        elif ln.startswith("+ "): added.append(ln[2:])
    removed = [ln for ln in removed if _meaningful_change(ln)]
    added = [ln for ln in added if _meaningful_change(ln)]
    return {"name": src["name"], "url": src["url"], "changed": bool(added or removed),
            "added": added, "removed": removed, "observed_on": src.get("observed_on", "")}


def load_comments(path: str) -> pd.DataFrame:
    import csv, io as _io
    try:
        source = path if hasattr(path, "read") else _resolve(path)
        if hasattr(source, "read"):
            if hasattr(source, "seek"):
                source.seek(0)
            raw = source.read()
        else:
            raw = Path(source).read_text(encoding="utf-8-sig")
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        rows = list(csv.reader(_io.StringIO(raw)))
        if not rows:
            df = pd.DataFrame(columns=["date", "text"])
        else:
            header = [str(c).strip().lower() for c in rows[0]]
            if "date" in header and "text" in header:
                di, ti = header.index("date"), header.index("text")
                data = []
                for row in rows[1:]:
                    if not row or all(not str(c).strip() for c in row):
                        continue
                    date = row[di].strip() if di < len(row) else ""
                    if ti < len(row):
                        # If extra columns exist, join them into text (handles unquoted commas).
                        text = ",".join(row[ti:]).strip()
                    else:
                        text = ""
                    data.append({"date": date, "text": text})
                df = pd.DataFrame(data, columns=["date", "text"])
            else:
                df = pd.read_csv(_io.StringIO(raw))
    except Exception as exc:
        raise ValueError(f"Could not read comments CSV: {exc}") from exc
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in ("date", "text") if c not in df.columns]
    if missing:
        raise ValueError("Comments CSV needs these columns: date, text")
    df = df[["date", "text"]].dropna(subset=["date", "text"]).copy()
    df["date"] = df["date"].astype(str).str.strip().str[:10]
    df["text"] = df["text"].astype(str).str.strip()
    df = df[df["text"] != ""]
    if not df.empty and not df["date"].str.match(r"^\d{4}-\d{2}-\d{2}$").all():
        raise ValueError("Comment dates must use YYYY-MM-DD format")
    return df.reset_index(drop=True)


def discover_competitors(industry: str, limit: int = 2) -> list[dict]:
    """Best-effort public web search for competitor pages. Results must be verified."""
    query = industry_news_query(industry)
    # Bias toward pages likely to mention prices/promotions/delivery.
    q = f"{query} prix promo soldes livraison"
    resp = None
    for method, kwargs in (
        ("POST", {"data": {"q": q}}),
        ("GET", {"params": {"q": q}}),
    ):
        try:
            r = requests.request(method, "https://html.duckduckgo.com/html/", timeout=8,
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; TripwireMonitor/1.0)"}, **kwargs)
            r.raise_for_status()
            if "result" in r.text.lower():
                resp = r
                break
        except Exception:
            continue
    if resp is None:
        return []
    soup = BeautifulSoup(resp.text, "html.parser")
    out = []
    seen = set()
    for a in soup.select("a.result__a[href], a[href]"):
        href = (a.get("href") or "").strip()
        if not href.startswith("http"):
            continue
        try:
            src = competitor_source(href)
        except Exception:
            continue
        host = src["name"]
        if host in seen or any(x in host for x in ("duckduckgo.", "google.", "facebook.", "instagram.", "youtube.", "tiktok.", "linkedin.", "wikipedia.", "tripadvisor.", "yelp.", "pinterest.")):
            continue
        seen.add(host)
        out.append({"name": host, "url": src["url"], "discovered": True, "observed_on": dt.date.today().isoformat()})
        if len(out) >= limit:
            break
    return out


def industry_news_query(industry: str) -> str:
    """Turn an industry label into broad French/English news terms, not an exact phrase."""
    parts = [p.strip() for p in re.split(r"[,|]", str(industry or ""), maxsplit=1)]
    category = parts[0].lower() if parts else ""
    location = re.sub(r"[^\w\s'-]", "", parts[1])[:40].strip() if len(parts) > 1 else ""
    if any(w in category for w in ("coffee", "café", "cafe")):
        terms = ["café", "coffee shop"]
    elif any(w in category for w in ("fashion", "clothing", "mode", "vêtement")):
        terms = ["mode", "vêtements"]
    elif any(w in category for w in ("beauty", "cosmetic", "beauté", "cosmétique", "parfum", "maquillage")):
        terms = ["boutique cosmétiques", "parfumerie", "produits beauté"]
    elif any(w in category for w in ("electronic", "electronics", "électronique", "informatique")):
        terms = ["magasin électronique", "informatique"]
    elif any(w in category for w in ("home", "furniture", "goods", "ameublement", "décoration")):
        terms = ["ameublement", "décoration maison"]
    elif any(w in category for w in ("food", "restaurant", "bakery", "cuisine", "alimentation")):
        terms = ["restaurant", "alimentation"]
    elif any(w in category for w in ("online", "e-commerce", "commerce")):
        terms = ["e-commerce", "commerce en ligne"]
    else:
        terms = [category[:45] or "commerce"]
    suffix = location or "Tunisie"
    return " OR ".join(f"{term} {suffix}" for term in terms)


def load_news(cfg: dict, industry: str = "") -> list:
    industry = re.sub(r"\s+", " ", str(industry or "")).strip()[:80]
    cache_key = json.dumps({"config": cfg, "industry": industry}, sort_keys=True)
    cached = _NEWS_CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < NEWS_CACHE_SECONDS:
        return [dict(item) for item in cached[1]]
    items = []
    if cfg.get("file"):
        items += json.loads(_resolve(cfg["file"]).read_text(encoding="utf-8"))
    if cfg.get("search_by_industry") and industry:
        # Prefer only the industry query for a user report. Mixing fixed
        # e-commerce/crafts feeds would inject unrelated headlines (e.g. into a cafe report).
        query = quote_plus(industry_news_query(industry))
        feeds = [f"https://news.google.com/rss/search?q={query}&hl=fr&gl=TN&ceid=TN:fr"]
    else:
        feeds = list(cfg.get("rss", []))
    for url in feeds:
        try:
            import xml.etree.ElementTree as ET
            resp = requests.get(url, timeout=6, headers={"User-Agent": "Mozilla/5.0 (compatible; TripwireMonitor/1.0)"})
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            for it in root.iter("item"):
                pub = it.findtext("pubDate") or ""
                try:  # skip very old articles so the panel stays current
                    when = parsedate_to_datetime(pub)
                    if when.tzinfo is None:
                        when = when.replace(tzinfo=dt.timezone.utc)
                    if when < dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=730):
                        continue
                except Exception:
                    pass
                src_el = it.find("source")
                source = (src_el.text or "").strip() if src_el is not None else url
                items.append({"title": (it.findtext("title") or "").strip(), "source": source or url,
                              "date": pub[:16], "link": (it.findtext("link") or "").strip()})
        except Exception:
            continue
    # Deduplicate and keep the latest 12 results. Feeds can repeat stories or
    # return many old search matches; bounded context keeps LLM requests small.
    unique = {}
    for item in items:
        key = re.sub(r"\s+", " ", item.get("title", "").lower()).strip()
        if key:
            unique.setdefault(key, item)

    def timestamp(item):
        value = item.get("date", "")
        try:
            return dt.datetime.fromisoformat(value[:10]).replace(tzinfo=dt.timezone.utc).timestamp()
        except Exception:
            try:
                parsed = parsedate_to_datetime(value)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=dt.timezone.utc)
                return parsed.timestamp()
            except Exception:
                return 0

    result = sorted(unique.values(), key=timestamp, reverse=True)[:12]
    _NEWS_CACHE[cache_key] = (time.monotonic(), result)
    return [dict(item) for item in result]
