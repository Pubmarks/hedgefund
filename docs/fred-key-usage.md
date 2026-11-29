# FRED key usage

How `FRED_API_KEY` enters this app, how FRED series are fetched, and how that data reaches the final research report.

`FRED_API_KEY` is never read inside this repository. Hedgefund only loads `.env` and passes the environment through. The key is consumed by the external `tools` package (`https://github.com/Pubmarks/tools.git`).

## 1. Configuration — where the key enters

`.env.example` documents the variable:

```
FRED_API_KEY=                    # required for fetch_macro_data
```

It reaches the process from:

| Source | How |
|--------|-----|
| Local dev | `.env`, loaded at startup by `load_dotenv()` in `config.py` |
| CLI | Exported in the shell before `uv run python main.py ...` |
| CI | GitHub Actions secret `FRED_API_KEY`, passed into the container in `.github/workflows/ticker-research.yml` |

`config.py` does not define or validate `FRED_API_KEY`. It only calls `load_dotenv()` so `.env` values are available to `tools`.

## 2. FRED API fetch — external `tools` package

**Call site.** Phase 1 global setup in `agents/analysts.py`, inside `run_global_news_summarizer`:

```python
from tools.macro import fetch_macro_data

macro_result = fetch_macro_data(curr_date=utc_today().isoformat())
```

`curr_date` is the current UTC calendar date from `utc_today()` in `agent.py`, formatted `YYYY-MM-DD`. The same date is what agent prompts and report headers use.

**Tool wrapper** (`tools/tools/macro.py` in the installed package):

- MCP tool `fetch_macro_data(curr_date)`
- Delegates to `macro_data_text(curr_date)`
- Returns a `ToolResult` with one artifact: `macro_data.txt`

**Core FRED logic** (`tools/lib/macro_fred.py`):

```python
def macro_data_text(curr_date: str) -> str:
    api_key = os.environ.get("FRED_API_KEY", "")
    if not api_key:
        return "Error: FRED_API_KEY environment variable not set"
```

When the key is set, each series is requested from the St. Louis Fed API:

```
GET https://api.stlouisfed.org/fred/series/observations
    ?series_id=<ID>&api_key=<FRED_API_KEY>&file_type=json&sort_order=desc&limit=N
```

**Series fetched:**

| Label | FRED ID |
|-------|---------|
| US Unemployment Rate | `UNRATE` |
| US Nonfarm Payrolls | `PAYEMS` |
| US CPI (All Urban) | `CPIAUCSL` |
| Fed Funds Rate | `FEDFUNDS` |
| 10-Year Treasury Yield | `DGS10` |
| 2-Year Treasury Yield | `DGS2` |
| US Federal Debt | `GFDEBTN` |
| Broad Dollar Index | `DTWEXBGS` |
| Eurozone Unemployment Rate | `LRHUTTTTEZM156S` |
| Brent Crude Oil | `DCOILBRENTEU` |

The result is markdown text: latest value, previous value, and an oldest-to-latest trend string per series.

## 3. Caching on disk

After the fetch, hedgefund extracts the artifact and writes it:

```python
macro_data_text = _extract_content(macro_result, "macro_data.txt")
if macro_data_text:
    macro_path = global_dir / "macro_data.txt"
    macro_path.write_text(macro_data_text, encoding="utf-8")
```

Path: `out/global/macro_data.txt`.

`run_global_news_summarizer` skips the whole fetch (including FRED) when `out/global/news_global_summary.md` was written on one of the last `CACHE_DAYS` UTC dates, including today. The default is 1, so only today's UTC date is reused and a file from the previous UTC date is fetched again even if it is only a few hours old. Set the variable to `7` or any positive integer to widen that calendar-day window. The same check applies to `out/global/macro_web_research.md`. The same UTC-day freshness rule (`cache_days` in `config.py`) now applies to every phase's output files — analyst reports, debate rounds, the trader plan, risk rounds, and the final decision — so a re-run only regenerates what has gone stale.

## 4. How FRED data is consumed

```mermaid
flowchart TD
    A[FRED_API_KEY in env] --> B[tools.lib.macro_fred.macro_data_text]
    B --> C[FRED REST API]
    C --> D[out/global/macro_data.txt]

    D --> E[run_global_news_summarizer]
    E --> F[out/global/news_global_summary.md]

    D --> G[run_news_analyst per ticker]
    F --> G
    H[macro_web_research.md via WebSearch] --> G
    I[company news + insider] --> G

    G --> J[out/TICKER/news.md]
    J --> K[Phase 2: bull/bear debate]
    K --> L[Phase 3: trader]
    L --> M[Phase 4: risk + portfolio manager]
    M --> N[out/TICKER/final-report.md]
```

### Stage A — global macro summary

`run_global_news_summarizer` injects the FRED text into the prompt next to the global news index and article bodies, under the heading `## Macro Data (FRED)`.

The model writes a structured summary (Warfare & Geopolitics, Tariffs & Trade, Labour Markets, Central Banks, Sovereign Debt & Fiscal, Commodities & Energy, China Macro, plus a Macro Risk Assessment) to `out/global/news_global_summary.md`.

### Stage B — per-ticker news analyst

`run_news_analyst` reads the cached files and puts them in the prompt:

- `out/global/news_global_summary.md`
- `out/global/macro_data.txt` (raw FRED)
- `out/global/macro_web_research.md` (live web research, not FRED)

The prompt tells the news analyst the macro context is complete and not to search for macro data again. Company news and insider transactions are included separately. Output: `out/<TICKER>/news.md`.

Market, sentiment, and fundamentals analysts do not receive FRED data.

## 5. Downstream pipeline

FRED numbers affect the final rating only through `news.md`:

1. **Phase 2** — bull and bear researchers, then the research manager, read `news.md` with the other analyst reports.
2. **Phase 3** — the trader reads the debate synthesis.
3. **Phase 4** — risk analysts and the portfolio manager read `news.md` again and produce the BUY/HOLD/SELL decision.
4. **Stitch** — `pipeline._combine_reports` includes `news.md` in `out/<TICKER>/final-report.md`.

## 6. Missing key

If `FRED_API_KEY` is unset, `macro_data_text` returns the string `Error: FRED_API_KEY environment variable not set`. That text is still written to `macro_data.txt` and passed to the models. The pipeline continues. Macro sections then rely on RSS global news (`fetch_global_news`) and web search (`run_macro_web_researcher`) instead of FRED time series.
