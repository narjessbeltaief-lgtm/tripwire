"""Live LLM mode tests. The Anthropic client is faked here, so no key is needed.
The real connection is verified with: venv/bin/python scripts/check_live.py"""
import json
from pathlib import Path

import pytest

from app import ai, calc, collector
from app.pipeline import run_analysis

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_live_news_requests(monkeypatch):
    monkeypatch.setattr(collector, "load_news", lambda cfg, industry="": [])


@pytest.fixture
def df():
    return calc.load_csv(ROOT / "data" / "artisana.csv")


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.delenv("TRIPWIRE_MODEL", raising=False)
    monkeypatch.setattr(ai, "_LAST_ERROR", None)
    monkeypatch.setattr(ai, "_HEALTH", None)


def _ch():
    return {"name": "Rival Shop (demo)", "url": "data/sources/rival_shop_after.html", "changed": True,
            "added": ["Free shipping on all orders, all over Tunisia."],
            "removed": ["Shipping: 7 DT per order."], "observed_on": "2026-06-28"}


def _msg(text):
    class Block:
        type = "text"
        def __init__(self, value): self.text = value
    class Message:
        def __init__(self, value): self.content = [Block(value)]
    return Message(text)


def test_mode_and_model_follow_the_key(live, monkeypatch):
    assert ai.mode() == "live"
    assert ai.model_name() == "claude-sonnet-5-5"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert ai.mode() == "offline"


def test_call_uses_configured_model_and_short_timeout(live, monkeypatch):
    import anthropic
    seen = []

    class Client:
        def __init__(self, **kwargs):
            seen.append(kwargs)
            self.messages = self
        def create(self, **kwargs):
            seen.append(kwargs)
            return _msg("hello")

    monkeypatch.setattr(anthropic, "Anthropic", Client)
    assert ai._call("system", "user", max_tokens=99) == "hello"
    assert seen[0]["timeout"] == 30.0
    assert seen[1]["model"] == "claude-sonnet-5-5"
    assert seen[1]["max_tokens"] == 99


def test_errors_never_echo_the_key(live, monkeypatch):
    import anthropic

    class Client:
        def __init__(self, **kwargs): pass
        @property
        def messages(self): return self
        def create(self, **kwargs): raise RuntimeError("bad key sk-test-not-real")

    monkeypatch.setattr(anthropic, "Anthropic", Client)
    with pytest.raises(RuntimeError):
        ai._call("system", "user")
    assert "sk-test-not-real" not in ai.last_error()
    assert "***" in ai.last_error()


def test_extract_signal_accepts_checked_llm_output(live, monkeypatch):
    def fake(system, user, max_tokens=1500):
        return json.dumps({"type": "shipping_fee", "old": "7 DT", "new": "free",
                           "evidence": _ch()["removed"][0]})
    monkeypatch.setattr(ai, "_call", fake)
    sig = ai.extract_signal(_ch())
    assert sig["method"] == "llm" and sig["old"] == "7 DT"
    assert sig["summary"].startswith("Rival Shop (demo) changed its shipping fee")


def test_extract_signal_rejects_invented_number(live, monkeypatch):
    def fake(system, user, max_tokens=1500):
        return json.dumps({"type": "shipping_fee", "old": "7 DT", "new": "9 DT",
                           "evidence": _ch()["removed"][0]})
    monkeypatch.setattr(ai, "_call", fake)
    sig = ai.extract_signal(_ch())
    assert sig["method"] == "rules" and sig["old"] == "7 DT"


def test_comments_accept_compact_tuple_labels(live, monkeypatch):
    comments = collector.load_comments(ROOT / "data" / "comments.csv")
    def compact(system, user, max_tokens=1500):
        items = json.loads(user)
        return json.dumps(["SPN" for _ in items], separators=(",", ":"))
    monkeypatch.setattr(ai, "_call", compact)
    res = ai.analyze_comments(comments, "2026-07-01")
    assert res["method"] == "llm" and res["total"] == 26


def test_comments_llm_labels_and_bad_labels_fallback(live, monkeypatch):
    comments = collector.load_comments(ROOT / "data" / "comments.csv")

    def good(system, user, max_tokens=1500):
        items = json.loads(user)
        return json.dumps([{"id": x["id"], "topic": "shipping_price", "sentiment": "negative"} for x in items])

    monkeypatch.setattr(ai, "_call", good)
    res = ai.analyze_comments(comments, "2026-07-01")
    assert res["method"] == "llm" and res["shipping_share_pct"] == 100

    def bad(system, user, max_tokens=1500):
        items = json.loads(user)
        return json.dumps([{"id": x["id"], "topic": "made_up_topic", "sentiment": "negative"} for x in items])

    monkeypatch.setattr(ai, "_call", bad)
    res = ai.analyze_comments(comments, "2026-07-01")
    assert res["method"] == "rules" and res["shipping_share_pct"] >= 80


def test_explanation_llm_verified_and_falls_back_on_hallucination(live, monkeypatch):
    pkg = {"metrics": {"cash": 40000, "monthly_loss": 10000, "runway_months": 4.0,
                       "retention_start": 78, "retention_now": 61, "retention_drop_points": 17,
                       "cac_start": 15, "cac_now": 28, "cac_increase_pct": 87},
           "advice": {"code": "improve"},
           "outside": {"competitors": [], "comments": None, "news": []},
           "test": {"retention_gain_pts": 17}, "early_warning": None}
    clean = {"headline": "Price pressure is draining cash.", "facts": ["Fewer customers come back."],
             "likely_causes": ["A competitor changed its shipping fee."],
             "to_check": ["Check that shipping test."], "next_steps": ["Ask customers who left."]}
    monkeypatch.setattr(ai, "_call", lambda s, u, max_tokens=1500: json.dumps(clean))
    out = ai.explain(pkg)
    assert out["method"] == "llm" and out["verified"] is True

    calls = []
    def hallucinate(system, user, max_tokens=1500):
        calls.append((system, user))
        if len(calls) == 1:
            return json.dumps({**clean, "facts": ["Retention is 99%."]})
        raise RuntimeError("API unavailable")
    monkeypatch.setattr(ai, "_call", hallucinate)
    out = ai.explain(pkg)
    assert out["method"] == "template" and out["verified"] is True
    assert "not in the data" in calls[1][1]


def test_llm_health_reports_offline_ok_and_error(live, monkeypatch):
    monkeypatch.setattr(ai, "_call", lambda s, u, max_tokens=16: "OK")
    assert ai.llm_health(force=True) == {"status": "ok", "model": "claude-sonnet-5-5", "error": None}

    def boom(system, user, max_tokens=16):
        raise RuntimeError("rejected key sk-test-not-real")
    monkeypatch.setattr(ai, "_call", boom)
    h = ai.llm_health(force=True)
    assert h["status"] == "error" and "***" in h["error"] and "sk-test-not-real" not in h["error"]

    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert ai.llm_health(force=True) == {"status": "offline", "model": None, "error": None}


def test_live_pipeline_uses_llm_for_all_three_readers(live, df, monkeypatch):
    def fake(system, user, max_tokens=1500):
        if system == ai.EXTRACT_SYSTEM:
            cfg = json.loads(user)
            return json.dumps({"type": "shipping_fee", "old": "7 DT", "new": "free",
                               "evidence": cfg["removed_lines"][0]})
        if system == ai.LABEL_SYSTEM:
            items = json.loads(user)
            return json.dumps([{"id": x["id"], "topic": "shipping_price", "sentiment": "negative"} for x in items])
        if system == ai.EXPLAIN_SYSTEM:
            return json.dumps({"headline": "Price pressure is draining cash.",
                               "facts": ["Fewer customers come back."],
                               "likely_causes": ["A competitor changed its shipping fee."],
                               "to_check": ["Check that shipping test."],
                               "next_steps": ["Ask customers who left."]})
        return "OK"
    monkeypatch.setattr(ai, "_call", fake)

    r = run_analysis(df)
    assert r["ai"] == {"mode": "live", "provider": "anthropic", "model": "claude-sonnet-5-5"}
    assert r["outside"]["competitors"][0]["signal"]["method"] == "llm"
    assert r["outside"]["comments"]["method"] == "llm"
    assert r["explanation"]["method"] == "llm" and r["explanation"]["verified"] is True
    assert r["decision"]["code"] == "improve"  # the rules still decide, not the LLM


# ---- Free provider: Gemini (no payment card) ----
@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.delenv("TRIPWIRE_PROVIDER", raising=False)
    monkeypatch.setenv("TRIPWIRE_MODEL", "claude-sonnet-5-5")  # stale value is ignored
    monkeypatch.setattr(ai, "_LAST_ERROR", None)
    monkeypatch.setattr(ai, "_HEALTH", None)


def test_gemini_is_detected_and_uses_free_model(gemini):
    assert ai.provider() == "gemini"
    assert ai.mode() == "live"
    assert ai.model_name() == "gemini-3.8-flash"


def test_gemini_call_uses_rest_endpoint_and_skips_thought_parts(gemini, monkeypatch):
    seen = {}

    class Resp:
        ok = True
        status_code = 200
        text = ""
        def json(self):
            return {"candidates": [{"content": {"parts": [
                {"thought": True, "text": "internal reasoning"},
                {"text": "OK"},
            ]}}]}

    def post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, headers=headers, payload=json, timeout=timeout)
        return Resp()

    monkeypatch.setattr(ai.requests, "post", post)
    assert ai._call("system", "user", max_tokens=99) == "OK"
    assert "gemini-3.8-flash:generateContent" in seen["url"]
    assert seen["headers"]["x-goog-api-key"] == "fake-gemini-key"
    assert seen["payload"]["generationConfig"]["maxOutputTokens"] == 99
    assert seen["payload"]["contents"][0]["parts"][0]["text"] == "user"


def test_gemini_error_never_echoes_the_key(gemini, monkeypatch):
    class Resp:
        ok = False
        status_code = 400
        text = "Invalid key fake-gemini-key"
        def json(self): return {}
    monkeypatch.setattr(ai.requests, "post", lambda *a, **kw: Resp())
    with pytest.raises(RuntimeError):
        ai._call("system", "user")
    assert "fake-gemini-key" not in ai.last_error()
    assert "***" in ai.last_error()


def _fake_llm():
    def fake(system, user, max_tokens=1500):
        if system == ai.EXTRACT_SYSTEM:
            cfg = json.loads(user)
            return json.dumps({"type": "shipping_fee", "old": "7 DT", "new": "free",
                               "evidence": cfg["removed_lines"][0]})
        if system == ai.LABEL_SYSTEM:
            items = json.loads(user)
            return json.dumps([{"id": x["id"], "topic": "shipping_price", "sentiment": "negative"} for x in items])
        if system == ai.EXPLAIN_SYSTEM:
            return json.dumps({"headline": "Price pressure is draining cash.",
                               "facts": ["Fewer customers come back."],
                               "likely_causes": ["A competitor changed its shipping fee."],
                               "to_check": ["Check that shipping test."],
                               "next_steps": ["Ask customers who left."]})
        return "OK"
    return fake


def test_gemini_pipeline_uses_llm_for_all_three_readers(df, gemini, monkeypatch):
    monkeypatch.setattr(ai, "_call", _fake_llm())
    r = run_analysis(df)
    assert r["ai"] == {"mode": "live", "provider": "gemini", "model": "gemini-3.8-flash"}
    assert r["outside"]["competitors"][0]["signal"]["method"] == "llm"
    assert r["outside"]["comments"]["method"] == "llm"
    assert r["explanation"]["method"] == "llm" and r["explanation"]["verified"] is True


# ---- Free provider: Groq (no payment card, works when Gemini free tier is unavailable) ----
@pytest.fixture
def groq(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    monkeypatch.delenv("TRIPWIRE_PROVIDER", raising=False)
    monkeypatch.setenv("TRIPWIRE_MODEL", "claude-sonnet-5-5")  # stale value is ignored
    monkeypatch.setattr(ai, "_LAST_ERROR", None)
    monkeypatch.setattr(ai, "_HEALTH", None)


def test_groq_is_detected_and_uses_free_model(groq):
    assert ai.provider() == "groq"
    assert ai.mode() == "live"
    assert ai.model_name() == "qwen/qwen3.8-27b"


def test_groq_call_uses_openai_compatible_endpoint(groq, monkeypatch):
    seen = {}

    class Resp:
        ok = True
        status_code = 200
        text = ""
        def json(self):
            return {"choices": [{"message": {"role": "assistant", "content": "OK"}}]}

    def post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, headers=headers, payload=json)
        return Resp()

    monkeypatch.setattr(ai.requests, "post", post)
    assert ai._call("system", "user", max_tokens=99) == "OK"
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer fake-groq-key"
    assert seen["payload"]["model"] == "qwen/qwen3.8-27b"
    assert seen["payload"]["max_tokens"] == 99
    assert seen["payload"]["messages"][0] == {"role": "system", "content": "system"}


def test_groq_error_never_echoes_the_key(groq, monkeypatch):
    class Resp:
        ok = False
        status_code = 401
        text = "Invalid key fake-groq-key"
        def json(self): return {}
    monkeypatch.setattr(ai.requests, "post", lambda *a, **kw: Resp())
    with pytest.raises(RuntimeError):
        ai._call("system", "user")
    assert "fake-groq-key" not in ai.last_error()
    assert "***" in ai.last_error()


def test_groq_pipeline_uses_llm_for_all_three_readers(df, groq, monkeypatch):
    monkeypatch.setattr(ai, "_call", _fake_llm())
    r = run_analysis(df)
    assert r["ai"] == {"mode": "live", "provider": "groq", "model": "qwen/qwen3.8-27b"}
    assert r["outside"]["competitors"][0]["signal"]["method"] == "llm"
    assert r["outside"]["comments"]["method"] == "llm"
    assert r["explanation"]["method"] == "llm" and r["explanation"]["verified"] is True
