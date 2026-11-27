import io
from pathlib import Path
import pytest
from app import ai, calc, collector
from app.anomaly import detect
from app.pipeline import run_analysis

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def df():
    return calc.load_csv(ROOT / "data" / "artisana.csv")


def test_story_numbers(df):
    d = calc.compute_metrics(df); s = calc.summarize(d)
    assert round(s["retention_start"]) == 78 and round(s["retention_now"]) == 61
    assert round(s["cac_start"]) == 15 and round(s["cac_now"]) == 28
    assert s["cash"] == 40000 and s["monthly_loss"] == 10000 and s["runway_months"] == 4.0


def test_scenario_gives_7_months(df):
    s = calc.summarize(calc.compute_metrics(df))
    r = calc.scenario(s["base"])
    assert r["monthly_loss"] == 5700 and r["runway_months"] == 7.0 and r["runway_gain"] == 3.0


def test_anomaly_early_warning(df):
    d = calc.compute_metrics(df); flags = detect(d)
    z = [f for f in flags if f["kind"] == "zscore" and f["metric"] == "retention"]
    assert z and z[0]["month"] == "2026-07"
    assert any(f["kind"] == "trend" and f["metric"] == "retention" for f in flags)


def test_number_safety_check():
    pkg = {"a": 61, "b": "40000 DT"}
    assert ai.unverified_numbers("Retention is 61% and cash is 40 000 DT", pkg) == []
    assert ai.unverified_numbers("Retention is 99%", pkg) == [99.0]


def test_offline_pipeline(df, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(collector, "load_news", lambda cfg, industry="": [])
    r = run_analysis(df)
    assert r["decision"]["code"] == "improve"
    sig = r["outside"]["competitors"][0]["signal"]
    assert sig["type"] == "shipping_fee" and sig["old"] == "7 DT" and "free" in sig["new"]
    assert r["outside"]["comments"]["shipping_share_pct"] >= 80
    assert r["early_warning"]["months_earlier"] == 3
    assert r["explanation"]["verified"] and ai.unverified_numbers(str(r["explanation"]), {"x": str(r["explanation"])}) == []


def test_sample_scenarios_and_public_urls_are_available():
    import json
    cfg = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    assert len(cfg["public_source_examples"]) >= 5
    assert all(x["url"].startswith("https://") for x in cfg["public_source_examples"])
    samples = ("steady", "growth", "pressure", "retention", "fashion_boutique", "beauty_store",
               "electronics_shop", "coffee_food_shop", "home_goods")
    for name in samples:
        d = calc.load_csv(ROOT / "app" / "static" / "examples" / f"{name}.csv")
        assert len(d) == 8


def test_user_upload_does_not_inherit_demo_competitor_or_comments(df, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(collector, "load_news", lambda cfg, industry="": [])
    result = run_analysis(df, "Coffee demo", "Coffee shop", competitor_sources=[], use_configured_comments=False)
    assert result["outside"]["competitors"] == []
    assert result["outside"]["comments"] is None
    assert result["industry"] == "Coffee shop"
    import io
    comments = io.StringIO("date,text\n2026-10-28,The coffee was excellent but delivery was slow.\n")
    with_comments = run_analysis(df, "Coffee demo", "Coffee shop", competitor_sources=[],
                                 comments_data=comments, use_configured_comments=False)
    assert with_comments["outside"]["comments"]["total"] == 1
    assert with_comments["outside"]["comments"]["source_label"] == "Uploaded customer comments CSV"


def test_competitor_urls_must_be_public():
    with pytest.raises(ValueError):
        collector.competitor_source("http://127.0.0.1/admin")
    with pytest.raises(ValueError):
        collector.competitor_source("javascript:alert(1)")
    assert collector.competitor_source("https://shop.example/delivery")["name"] == "shop.example"


def test_industry_generates_live_news_feed(monkeypatch):
    import app.collector as collector
    assert collector.industry_news_query("Coffee shop, Sfax") == "café Sfax OR coffee shop Sfax"
    collector._NEWS_CACHE.clear()
    seen = []
    xml = b"<rss><channel><item><title>Fashion retail market update</title><link>https://publisher.test/story</link><pubDate>Fri, 27 Nov 2026 10:00:00 GMT</pubDate><source>Test publisher</source></item></channel></rss>"
    class Response:
        content = xml
        status_code = 200
        def raise_for_status(self): return None
    def fake_get(url, timeout=6, headers=None):
        seen.append(url)
        return Response()
    monkeypatch.setattr(collector.requests, "get", fake_get)
    results = collector.load_news({"rss": ["https://news.google.test/old-ecommerce-feed"], "search_by_industry": True}, "Fashion retail")
    assert len(seen) == 1 and "mode+Tunisie+OR+v%C3%AAtements+Tunisie" in seen[0]
    assert "old-ecommerce-feed" not in seen[0]
    assert results[0]["source"] == "Test publisher"


def test_french_news_is_tagged():
    from app.pipeline import tag_news
    n = tag_news([{"title": "E-commerce : le prix de la livraison augmente", "date": "2026-10-01", "source": "X"}])
    assert n[0]["tag"] == "price_pressure"


def test_semicolon_csv_with_french_decimals():
    text = (ROOT / "data" / "artisana.csv").read_text(encoding="utf-8").replace(",", ";")
    text = text.replace("39200;38000", "39200,5;38000")  # French decimal comma
    d = calc.load_csv(io.StringIO(text))
    assert len(d) == 8 and d.revenue.iloc[0] == 39200.5


def test_healthy_startup_says_continue(df, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(collector, "load_news", lambda cfg, industry="": [])
    h = df.copy()
    h["revenue"] = [39200, 39600, 40000, 40400, 40800, 41200, 41600, 42000]
    h["expenses"] = [38000, 38400, 38500, 38800, 39000, 39100, 39200, 39300]
    h["returned_customers"] = [780, 785, 790, 790, 795, 800, 800, 805]
    h["ad_spend"] = 3000
    h["cash_end"] = [68300, 69500, 71000, 72600, 74400, 76500, 78900, 81600]
    r = run_analysis(h)
    assert r["decision"]["code"] == "continue" and r["flags"] == []


def test_comment_csv_tolerates_unquoted_commas():
    import io
    raw = "date,text\n2026-10-01,Good coffee, friendly staff\n2026-10-02,Slow delivery\n"
    df = collector.load_comments(io.StringIO(raw))
    assert len(df) == 2
    assert df.iloc[0]["text"] == "Good coffee, friendly staff"


def test_promo_signal_and_volatile_noise_filtered():
    sig = ai._rules_signal({"added": ["Soldes d'été -20% sur tous les cafés"], "removed": []})
    assert sig["type"] == "promotion"
    noisy = collector.competitor_change.__wrapped__ if hasattr(collector.competitor_change, "__wrapped__") else None
    # volatile filter helper
    assert not collector._meaningful_change("Ferme dans 37 min")
    assert collector._meaningful_change("Livraison gratuite dès 30 DT")
