"""Tripwire API + web app.  Start with:  python run.py"""
import io, logging
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, calc, collector
from .pipeline import clean, run_analysis

app = FastAPI(title="Tripwire")
log = logging.getLogger("tripwire")
STATIC = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class ScenarioIn(BaseModel):
    base: dict
    ad_cut_pct: float = 20
    retention_gain_pts: float = 17
    shipping_discount: float = 2
    ad_efficiency: float = 0.5
    var_cost: float = 6


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "ai_mode": ai.mode(), "model": ai.model_name() if ai.mode() == "live" else None,
            "llm_error": ai.last_error()}


@app.get("/api/llm/check")
def llm_check():
    """Real, on-demand provider connection test (key is never returned)."""
    return ai.llm_health(force=True)


@app.get("/api/source-examples")
def source_examples():
    """Public example pages/feeds, for quickly configuring source monitoring."""
    return {"items": collector.load_sources().get("public_source_examples", [])}


@app.get("/health")
def health_alias():
    """Alias for monitors that poll /health instead of /api/health."""
    return health()


@app.get("/v1/models")
def models_alias():
    """Answer the OpenAI-style model probe some monitors send after /health."""
    return {"object": "list",
            "data": [{"id": ai.model_name() if ai.mode() == "live" else "offline", "object": "model"}]}


@app.get("/api/demo")
def demo():
    df = calc.load_csv(ROOT / "data" / "artisana.csv")
    return run_analysis(df, "Artisana", "Online shop for Tunisian handmade products")


@app.post("/api/analyze")
async def analyze(file: UploadFile = File(...), startup: str = Form("My startup"), industry: str = Form("Startup"),
                   competitor_url: str = Form(""), comments_file: UploadFile | None = File(None)):
    try:
        df = calc.load_csv(io.BytesIO(await file.read()))
        has_competitor_url = bool(competitor_url.strip())
        competitors = [collector.competitor_source(competitor_url)] if has_competitor_url else []
        comment_data = None
        if comments_file is not None and comments_file.filename:
            comment_data = io.BytesIO(await comments_file.read())
        return run_analysis(df, startup, industry, competitor_sources=competitors,
                            comments_data=comment_data, use_configured_comments=False,
                            discover_competitors=not has_competitor_url)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        log.exception("CSV analysis failed")  # full traceback in the server console
        raise HTTPException(400, "Could not read this file: " + str(e))


@app.post("/api/scenario")
def scenario(req: ScenarioIn):
    try:
        res = calc.scenario(req.base, req.ad_cut_pct, req.retention_gain_pts, req.shipping_discount, req.ad_efficiency, req.var_cost)
    except Exception as e:
        raise HTTPException(400, str(e))
    cash = req.base["cash"]
    loss_now = max(0.0, req.base["expenses"] - req.base["revenue"])
    return clean({"scenario": res, "projection": {"baseline": calc.projection(cash, loss_now), "scenario": calc.projection(cash, res["monthly_loss"])}})
