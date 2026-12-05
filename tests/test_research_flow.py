"""Research-flow checks with OpenCode and market-data calls stubbed.

These tests run every phase of `pipeline.research`, write the reports, and
cover the contracts around OpenCode configuration, the market-data fetches,
and the cached FRED context.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import agent
import agents.analysts
import agents.managers
import agents.researchers
import agents.risk
import agents.trader
from agents.analysts import _ohlcv_start
from agent import utc_today, written_within_utc_days
from config import Config, default_config
from memory.log import MemoryLog
from pipeline import research


def _artifact(path_hint: str, content: str) -> dict:
    return {"artifacts": [{"path_hint": path_hint, "content": content}]}


def _artifacts(*pairs: tuple[str, str]) -> dict:
    return {"artifacts": [{"path_hint": hint, "content": content} for hint, content in pairs]}


class _Flow:
    def __init__(self) -> None:
        self.ready_calls: list[tuple[tuple, dict]] = []
        self.agent_calls: list[dict] = []
        self.tools: dict[str, int] = {}
        self.ohlcv_calls = 0

    def hit(self, name: str) -> None:
        self.tools[name] = self.tools.get(name, 0) + 1

    async def ready(self, *args, **kwargs) -> None:
        self.ready_calls.append((args, kwargs))

    async def run_agent(self, **kwargs) -> str:
        self.agent_calls.append(kwargs)
        name = kwargs.get("name", "agent")
        if name == "research-manager":
            return json.dumps(
                {
                    "current_price": 100.0,
                    "bull": {"prob": 0.25, "target_price": 130.0, "driver": "upside"},
                    "base": {"prob": 0.50, "target_price": 110.0, "driver": "base"},
                    "bear": {"prob": 0.25, "target_price": 80.0, "driver": "downside"},
                    "recommendation": "Buy",
                    "core_target_weight": 0.9,
                    "tactical_hedge": "none",
                    "trim_price": None,
                    "reentry_price": None,
                    "stop_loss": None,
                    "priced_in_assessment": "stub snapshot",
                    "rationale": "stub EV-positive plan",
                    "strategic_actions": ["Initiate per Buy rating"],
                }
            )
        return f"## Rating\nRating: Buy\n\nStub analysis from {name} for the instrument.\n"


def _tool_patches(flow: _Flow) -> list:
    def fetch_indicators(**kwargs):
        flow.hit("indicators")
        assert kwargs.get("symbol") == "SHOP.TO", kwargs
        return _artifact("indicators.txt", "RSI 55\nSMA50 100")

    def fetch_vwap(**kwargs):
        flow.hit("vwap")
        assert kwargs.get("start") == _ohlcv_start(5), kwargs
        assert kwargs.get("end") == utc_today().isoformat(), kwargs
        return _artifact("vwap.csv", "date,vwap\n2026-11-28,101.5")

    def fetch_ohlcv(*args, **kwargs):
        flow.ohlcv_calls += 1
        raise AssertionError(f"fetch_ohlcv should not run: {args} {kwargs}")

    def fetch_news(**kwargs):
        flow.hit("news")
        if kwargs.get("include_pages"):
            return _artifacts(
                ("news_company.txt", "SHOP.TO launched a product."),
                (
                    "news_company_pages/manifest.json",
                    json.dumps({"articles": [{"file": "a.md", "headline": "Launch"}]}),
                ),
                ("news_company_pages/a.md", "Article body about SHOP.TO."),
            )
        return _artifact("news_company.txt", "SHOP.TO earnings beat.")

    def fetch_insider(ticker):
        flow.hit("insider")
        assert ticker == "SHOP.TO", ticker
        return _artifact("insider.txt", "No insider sales.")

    def fetch_fundamentals(ticker):
        flow.hit("fundamentals")
        return _artifact("fundamentals.txt", "P/E 30")

    def fetch_statement(ticker, kind, freq, curr_date):
        flow.hit(f"statement:{kind}")
        assert curr_date == utc_today().isoformat(), curr_date
        return _artifact(f"{kind}.csv", f"{kind},1")

    def fetch_avgpe(ticker):
        flow.hit("avgpe")
        return _artifacts(("avgpe_5.txt", "p_e_median_5yr 28"), ("avgpe_10.txt", "p_e_median_10yr 32"))

    def fetch_global_news(**kwargs):
        flow.hit("global_news")
        return _artifacts(
            ("news_global.txt", "Global news index"),
            (
                "news_global_pages/manifest.json",
                json.dumps({"articles": [{"file": "g.md", "headline": "Fed"}]}),
            ),
            ("news_global_pages/g.md", "Fed held rates."),
        )

    def fetch_macro_data(**kwargs):
        flow.hit("macro")
        return _artifact("macro_data.txt", "UNRATE 4.1\nFEDFUNDS 4.50")

    return [
        patch("tools.indicators.fetch_indicators", fetch_indicators),
        patch("tools.vwap.fetch_vwap", fetch_vwap),
        patch("tools.ohlcv.fetch_ohlcv", fetch_ohlcv),
        patch("tools.news.fetch_news", fetch_news),
        patch("tools.insider.fetch_insider", fetch_insider),
        patch("tools.fundamentals.fetch_fundamentals", fetch_fundamentals),
        patch("tools.statement.fetch_statement", fetch_statement),
        patch("tools.avgpe.fetch_avgpe", fetch_avgpe),
        patch("tools.global_news.fetch_global_news", fetch_global_news),
        patch("tools.macro.fetch_macro_data", fetch_macro_data),
    ]


def _agent_patches(flow: _Flow) -> list:
    modules = (
        agents.analysts,
        agents.managers,
        agents.researchers,
        agents.risk,
        agents.trader,
    )
    return [patch.object(mod, "run_agent", flow.run_agent) for mod in modules]


def test_config_does_not_store_opencode_credentials() -> None:
    assert not hasattr(Config, "opencode_server_url")
    assert not hasattr(Config, "opencode_api_key")
    assert isinstance(default_config(), Config)


def test_readiness_accepts_opencode_on_path() -> None:
    with patch("agent.shutil.which", return_value="/usr/local/bin/opencode") as which:
        asyncio.run(agent.ensure_opencode_ready())
    which.assert_called_once_with("opencode")


def test_readiness_requires_opencode_on_path() -> None:
    with patch("agent.shutil.which", return_value=None):
        try:
            asyncio.run(agent.ensure_opencode_ready())
        except RuntimeError as exc:
            assert "OpenCode CLI not found on PATH" in str(exc)
            assert "opencode.ai/v2/install" in str(exc)
        else:
            raise AssertionError("expected RuntimeError when opencode is missing")


def _stamp(path: Path, when: datetime) -> None:
    os.utime(path, (when.timestamp(), when.timestamp()))


def test_utc_day_freshness_window(tmp_path: Path) -> None:
    path = tmp_path / "news_global_summary.md"
    path.write_text("summary", encoding="utf-8")
    start_of_today = datetime.combine(utc_today(), time.min, tzinfo=timezone.utc)

    _stamp(path, start_of_today)
    assert written_within_utc_days(path, 1)
    _stamp(path, start_of_today - timedelta(seconds=1))
    assert not written_within_utc_days(path, 1)

    _stamp(path, datetime.combine(utc_today() - timedelta(days=6), time.min, tzinfo=timezone.utc))
    assert written_within_utc_days(path, 7)
    _stamp(path, datetime.combine(utc_today() - timedelta(days=7), time.min, tzinfo=timezone.utc))
    assert not written_within_utc_days(path, 7)
    assert not written_within_utc_days(tmp_path / "missing.md", 7)


def test_cache_days_comes_from_the_environment(monkeypatch) -> None:
    monkeypatch.delenv("CACHE_DAYS", raising=False)
    assert default_config().cache_days == 1
    monkeypatch.setenv("CACHE_DAYS", "7")
    assert default_config().cache_days == 7
    monkeypatch.setenv("CACHE_DAYS", "0")
    try:
        default_config()
    except ValueError as exc:
        assert "CACHE_DAYS" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_report_freshness_prefers_the_as_of_marker(tmp_path: Path) -> None:
    path = tmp_path / "market.md"
    today = utc_today().isoformat()
    path.write_text(
        f"# Market Technical Analysis — SHOP.TO\n"
        f"*{today}*\n"
        f"<!-- as-of: {today} -->\n\n---\n\nbody",
        encoding="utf-8",
    )
    assert agent.report_written_within_utc_days(path, 1)

    # A git checkout resets mtimes; the embedded date must win anyway.
    _stamp(path, datetime.combine(utc_today() - timedelta(days=3), time.min, tzinfo=timezone.utc))
    assert agent.report_written_within_utc_days(path, 1)

    # Stale embedded date is stale even with a fresh mtime.
    old = (utc_today() - timedelta(days=2)).isoformat()
    path.write_text(f"<!-- as-of: {old} -->\nbody", encoding="utf-8")
    _stamp(path, datetime.combine(utc_today(), time.min, tzinfo=timezone.utc))
    assert not agent.report_written_within_utc_days(path, 1)

    # Files without a marker fall back to mtime freshness.
    no_marker = tmp_path / "legacy.md"
    no_marker.write_text("no marker", encoding="utf-8")
    _stamp(no_marker, datetime.combine(utc_today(), time.min, tzinfo=timezone.utc))
    assert agent.report_written_within_utc_days(no_marker, 1)
    _stamp(no_marker, datetime.combine(utc_today() - timedelta(days=2), time.min, tzinfo=timezone.utc))
    assert not agent.report_written_within_utc_days(no_marker, 1)
    assert agent.report_as_of(no_marker) is None


def test_research_flow_writes_reports_and_reuses_them(tmp_path: Path, monkeypatch) -> None:
    flow = _Flow()
    cfg = default_config()
    cfg.reports_dir = tmp_path / "out"
    cfg.memory_log_path = tmp_path / "memory.md"
    cfg.max_debate_rounds = 1
    cfg.max_risk_discuss_rounds = 1

    patches = _tool_patches(flow) + _agent_patches(flow)
    patches.append(patch("agent.ensure_opencode_ready", flow.ready))
    for item in patches:
        item.start()
    try:
        logged_on = utc_today().isoformat()
        rating = asyncio.run(research("SHOP.TO", cfg))
        calls_after_first = len(flow.agent_calls)
        tools_after_first = dict(flow.tools)
        rating_again = asyncio.run(research("SHOP.TO", cfg))
    finally:
        for item in patches:
            item.stop()

    ticker_dir = cfg.reports_dir / "SHOP.TO"
    expected = [
        "market.md",
        "sentiment.md",
        "news.md",
        "fundamentals.md",
        "debate.md",
        "investment_plan.md",
        "final_trade_decision.md",
        "final-report.md",
        "debate/round-01-bull.md",
        "debate/round-01-bear.md",
        "risk/round-01-aggressive.md",
        "risk/round-01-neutral.md",
        "risk/round-01-conservative.md",
    ]
    missing = [name for name in expected if not (ticker_dir / name).exists()]
    assert missing == [], missing

    final = (ticker_dir / "final-report.md").read_text(encoding="utf-8")
    assert "Market Technical Analysis" in final
    assert "News & Macro Analysis" in final
    assert "Portfolio Manager: Final Trade Decision" in final
    assert rating == "Buy"
    assert rating_again == "Buy"

    assert flow.ready_calls == [((), {}), ((), {})]
    assert flow.ohlcv_calls == 0
    assert flow.tools.get("indicators") == 1
    assert flow.tools.get("vwap") == 1
    assert flow.tools.get("macro") == 1

    macro_file = (cfg.reports_dir / "global" / "macro_data.txt").read_text(encoding="utf-8")
    assert "UNRATE 4.1" in macro_file

    news_prompts = [call["prompt"] for call in flow.agent_calls if call.get("name") == "news-analyst"]
    assert len(news_prompts) == 1
    assert "UNRATE 4.1" in news_prompts[0]
    assert "do NOT search for macro data again" in news_prompts[0]
    assert "`SHOP.TO`" in news_prompts[0]
    assert "tool call" in news_prompts[0]

    market_prompts = [call["prompt"] for call in flow.agent_calls if call.get("name") == "market-analyst"]
    assert len(market_prompts) == 1
    assert "RSI 55" in market_prompts[0]
    assert "101.5" in market_prompts[0]
    assert "`SHOP.TO`" in market_prompts[0]
    assert "tool call" in market_prompts[0]

    names = {call.get("name") for call in flow.agent_calls}
    assert names == {
        "global-news-summarizer",
        "macro-web-researcher",
        "market-analyst",
        "social-analyst",
        "news-analyst",
        "fundamentals-analyst",
        "bull-researcher",
        "bear-researcher",
        "research-manager",
        "trader",
        "aggressive-risk",
        "conservative-risk",
        "neutral-risk",
        "portfolio-manager",
    }
    assert len(flow.agent_calls) == calls_after_first
    assert flow.tools == tools_after_first

    memory = cfg.memory_log_path.read_text(encoding="utf-8")
    assert memory.count(f"[{logged_on} | SHOP.TO | Buy | pending]") == 1
    parsed = MemoryLog(cfg.memory_log_path).load_entries()
    assert len(parsed) == 1
    assert parsed[0]["rating"] == "Buy"
    assert MemoryLog(cfg.memory_log_path)._parse_entry("   ") is None
