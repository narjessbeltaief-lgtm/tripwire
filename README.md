# Tripwire - an alarm for your startup

[![tests](https://github.com/narjessbeltaief-lgtm/tripwire/actions/workflows/tests.yml/badge.svg)](https://github.com/narjessbeltaief-lgtm/tripwire/actions/workflows/tests.yml)

Tripwire is a **web platform**. A founder uploads a monthly CSV, and Tripwire:
1. calculates the key numbers (cash left, customers who come back, cost to win a customer),
2. finds strange changes early (rolling average + z-score),
3. reads outside information (a competitor page, customer comments, news),
4. links the signals and explains them in simple words,
5. lets the founder test decisions (what if I spend less on ads?),
6. gives one piece of advice: Continue, Improve, Pivot, Explore or Re-check, with proof. **The founder decides.**

![Tripwire home screen](docs/screenshot.png)

## Run it (3 minutes)

Windows:
```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python run.py
```
Mac / Linux:
```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python run.py
```
The browser opens at http://127.0.0.1:8000. Use the sample selector to explore clearly labeled fictional scenarios, or upload your own monthly CSV. Live public news feeds and verified example URLs are available under the source panels.

## Four modes
| Mode | When | What happens |
|---|---|---|
| Offline | no API key (default) | Text is read with simple rules, the explanation is built from a template. Always works, even without internet. **Free.** |
| Live LLM — free | `GROQ_API_KEY` set in `.env` | Groq free tier (`qwen/qwen3.8-27b`). No payment card. **Recommended here.** |
| Live LLM — free | `GEMINI_API_KEY` set in `.env` | Google Gemini free tier (`gemini-3.8-flash`). No card, but Google decides per project whether the free tier is available. |
| Live LLM — paid | `ANTHROPIC_API_KEY` set in `.env` | Claude Sonnet 5.5. Requires billing. |

In every live mode an LLM reads competitor changes, labels comments and writes the explanation. Every number it writes is checked against the data; if one is not in the data, the answer is rejected and the template is used.

The badge shows the **verified** state: on page load Tripwire makes one real provider call, and **Verify AI** re-tests on demand. A wrong key or unavailable model shows an error instead of pretending to be live.

### Free Live LLM, no card: Groq (recommended)
1. Open **https://console.groq.com/keys**, sign in with Google or GitHub, click **Create API key**, copy it. No card is asked for.
2. Paste it into `.env` on the `GROQ_API_KEY=` line. Leave the other keys empty and `TRIPWIRE_MODEL=` empty (the free model is selected automatically). `.env` is gitignored.
3. **Restart** `python run.py` — `.env` is read at startup. The badge should read `AI: live · qwen/qwen3.8-27b`.
4. Run `venv/bin/python scripts/check_live.py`. It makes a real API call, then runs the demo and reports whether the competitor reader, the comment reader and the explainer used the LLM. Exit code 0 means Live mode works end to end.

Groq's free tier has rate limits (about 30 requests/minute, 1,000/day, 8K tokens/minute — see `console.groq.com/docs/rate-limits`). That is plenty for a 3-minute demo.

### If you prefer Gemini
Google sometimes reports `403: free tier is not available for this project`. Eligibility is decided per Google Cloud project, and **a new key in the same project will not fix it**. You can try a new project in [AI Studio](https://aistudio.google.com/projects), complete the free phone QR verification if asked, and create the key there. Otherwise use Groq above. Set `TRIPWIRE_PROVIDER=gemini` when both keys are present.

If you later want to pay for Anthropic instead, put your key on `ANTHROPIC_API_KEY=` and set `TRIPWIRE_PROVIDER=anthropic`.

All Live-mode code paths (including rejection of invented numbers and fallback to rules/templates) are tested without a key in `tests/test_live_mode.py`. `scripts/check_live.py` is the real-API test to run before the interview.

## What is real and what is demo
- Real: the calculation engine, the anomaly detection, the scenario model, the number safety check, the decision rules, the web app, the CSV upload (your own data works).
- Fictional test data: Artisana, the downloadable startup/scenario CSVs, and `data/comments.csv` are examples, not real business/customer records. The local rival-page diff is a UI demo. Live news comes from public RSS feeds plus an industry query based on the Industry field; publisher and article links are shown. The LLM reads those collected results—it does not autonomously browse. Competitor page examples are listed in the web app and `data/real_competitors_TEMPLATE.json`. Configure a permitted public page in `data/sources.json`; first run stores a baseline, later runs compare it. A page returning HTTP 200 does not mean the shop endorses monitoring or that its product data is comprehensive.
### Future steps (present these as the roadmap, not as bugs)
- **User accounts** — save each report and compare your own months over time.
- **Weekly automatic runs** — schedule the watch so a competitor change is caught without clicking Run.
- **Accounting tool connections** — import cash and costs directly instead of uploading a CSV.
- **Arabic and dialect support** — read comments in Arabic and Tunisian dialect with the same number checks.

These four items appear as the last stage in the web app. Say clearly that they are not built yet.

## How the parts map to your presentation
| Part | File | Role |
|---|---|---|
| Web app | `app/static/` | what the founder sees |
| Backend server | `app/main.py` | API (FastAPI) |
| Calculation engine | `app/calc.py` | runway, retention, cost per customer, scenario. No AI. |
| Anomaly detection | `app/anomaly.py` | rolling average, z-score, trend rule |
| Data collector | `app/collector.py` | competitor pages, comments, news |
| AI engine | `app/ai.py` | reads text (LLM / NLP), explains, checks numbers |
| Pipeline and decision rules | `app/pipeline.py` | ties everything together |

## Demo script for the jury (about 3 minutes)
1. Select the Artisana scenario. State clearly: "This is fictional test data so we can demonstrate the product without exposing a real shop's private numbers."
2. Inside: point to cash runway, repeat customers and acquisition cost. Explain: "These are calculated from the selected CSV, not generated by AI."
3. Outside: explain that the demo competitor page and comments are fictional; live news links go to public articles. Open **Browse real public pages and news feeds** to show real test URLs. A competitor baseline needs a later run before changes can be observed.
4. Alert: "The first alarm was in July, 3 months ago, when cash still lasted 19 months. The alarm compares each month with the average of the 4 months before."
5. Test: move the sliders. "Spend 20% less on ads and win back customers: 7 months instead of 4. These are assumptions, shown clearly."
6. Advice: "Improve, with proof and next steps. The founder decides." Click **I accept this advice**.
7. Explain the boundary: the configured LLM reads competitor changes and labels comments; the explanation is LLM-written and number-checked. Money calculations are formulas, decisions and news tags are rules. The badge confirms the connected model; **Verify AI** re-tests it. If no key is set, say honestly: "offline mode — rules and templates, no cost."
8. Last stage: "Future steps — accounts, weekly automatic runs, accounting connections, Arabic and dialect support. Not built yet, this is the roadmap."

## Use real data (instead of the Artisana example)

### 1. Your monthly numbers → upload a CSV
Required columns (at least 5 rows):
`month, revenue, expenses, ad_spend, new_customers, previous_customers, returned_customers, cash_end`

- Copy `data/my_shop_TEMPLATE.csv` and replace the rows with your real months. There are also nine fictional startup/scenario CSVs in the web app for safe testing.
- Enter your business name and industry/market before uploading. For uploaded reports, the Industry field generates a live Google News RSS query for that market (RSS publisher articles, not autonomous LLM web browsing). If you also add a matching competitor URL or comments CSV, Tripwire includes them; otherwise it does not mix in the Artisana demo competitor/comments.
- Upload it with **Analyze my data** in the web app, or run it in the terminal:
  `venv/bin/python scripts/analyze_file.py /path/to/my_shop.csv`
- Comma `,`, semicolon `;` and French decimal commas (`39200,5`) are accepted.
- `month` looks like `2026-03`. `previous_customers` and `new_customers` must be > 0.

### 2. Your customers' comments
For a quick compatible test, upload a matching comments CSV in the **Add matching comments CSV** field (`date,text`, date as `YYYY-MM-DD`). The app labels topic/sentiment when available; rule fallback is marked. Only use comments you have the right to process.

For the demo/legacy flow, you can also edit `data/comments.csv` (template: `data/comments_TEMPLATE.csv`) and update `comments_label` in `data/sources.json`. Fictional test samples are downloadable in the app. Uploading your own report does not inherit the Artisana demo comments.

### 3. A real competitor
For an uploaded report, paste a public product/delivery page URL into **Competitor product/delivery page URL (optional)**. The first run saves a baseline snapshot in `data/snapshots/`; run again later to compare changes. The LLM reads the collected page text—it does not discover competitor URLs.

For the demo/legacy config, you can also set a competitor in `data/sources.json` and remove `previous`. Use only pages you are permitted to monitor.

### 4. Real news
For uploaded reports, Tripwire uses the **Industry / market** field to build a live Google News RSS query for that industry. This avoids mixing unrelated fixed demo feeds into a coffee/fashion/etc. report. Each item keeps its publisher, date, and link; old items are filtered. If a feed is unavailable or rate-limited, the news panel stays empty and the rest of the report still works.

The demo/legacy `news.rss` feeds in `data/sources.json` remain for the Artisana demo flow.

## Tests
```
python -m pytest -q
```
