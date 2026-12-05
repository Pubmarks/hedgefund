"""Research Manager and Portfolio Manager agents."""
from __future__ import annotations

from pathlib import Path

from agent import instrument_context, run_agent, write_report
from agents.investment_plan import (
    INVESTMENT_PLAN_JSON_SCHEMA,
    InvestmentPlan,
    parse_investment_plan,
    render_investment_plan_markdown,
)
from config import Config

_MAX_PLAN_ATTEMPTS = 3

_RESEARCH_MANAGER_SYSTEM = (
    "You are the Research Manager. Make disciplined, risk-adjusted capital allocation "
    "decisions using expected value, materiality, and priced-in analysis—not debate rhetoric."
)


def _research_manager_prompt(
    ticker: str,
    debate_history: str,
    market_snapshot: str,
    validation_feedback: str,
) -> str:
    snapshot_block = (
        f"**Verified Market & Valuation Snapshot (Ground Truth):**\n{market_snapshot}\n\n---\n\n"
        if market_snapshot
        else ""
    )
    feedback_block = (
        f"\n\n---\n\n**PRIOR OUTPUT REJECTED — fix and resubmit:**\n{validation_feedback}\n"
        if validation_feedback
        else ""
    )

    return (
        f"As Portfolio & Research Manager, your job is NOT to pick the best debater—"
        f"it is to make a disciplined, risk-adjusted capital allocation decision based on "
        f"Expected Value (EV), materiality, and what is NOT yet priced into the stock.\n\n"
        f"{instrument_context(ticker)}\n\n"
        f"---\n\n"
        f"{snapshot_block}"
        f"**Debate History:**\n{debate_history}\n\n"
        f"---\n\n"
        f"**Mandatory Analytical Rules (apply before choosing a rating):**\n"
        f"1. **Materiality Test**: Quantify every claimed risk or catalyst in dollars or % of revenue/FCF. "
        f"Do not treat localized compliance/headline risks as thesis-ending without sizing their impact.\n"
        f"2. **Priced-In Test**: Compare bear arguments against current valuation and recent drawdown. "
        f"Do not double-count risks already reflected in a compressed multiple unless new evidence shows "
        f"reality will be worse than consensus.\n"
        f"3. **Separate Horizons**: Distinguish the **Core Thesis (6–12M)** from **Tactical Event Risk (1–4W)**. "
        f"Do not sell an undervalued core position purely for a short-term binary catalyst when holding or "
        f"hedging (options/sizing) preserves EV.\n"
        f"4. **Scenario Math**: Estimate Bear / Base / Bull probabilities (must sum to 100%) and implied "
        f"return from current price.\n"
        f"5. **Anti-Whipsaw Rule**: Never recommend trimming at price X and re-entering at a higher "
        f"technical breakout Y > X unless you explicitly quantify and accept the whipsaw cost.\n\n"
        f"**Rating Scale** (choose one aligned with Target Exposure & EV):\n"
        f"- **Buy** (Target Weight 90–100%+): Strongly positive EV; add/initiate aggressively\n"
        f"- **Overweight** (Target Weight 70–90%): Positive EV; accumulate gradually\n"
        f"- **Hold** (Target Weight 50–70%): Near-term noise/event risk balanced by already-discounted "
        f"valuation; keep core, hedge tactically if needed\n"
        f"- **Underweight** (Target Weight 25–50%): Asymmetric near-term downside or deteriorating "
        f"fundamentals; trim *without* mislabeling as a full exit\n"
        f"- **Sell** (Target Weight 0%): Negative EV even after current valuation discount; thesis broken\n\n"
        f"Note: `Hold` is a valid, disciplined choice when valuation already discounts known risks—"
        f"do not force turnover just to sound decisive.\n\n"
        f"---\n\n"
        f"Respond with **only** a single JSON object matching this schema (probabilities as fractions 0–1):\n"
        f"{INVESTMENT_PLAN_JSON_SCHEMA}\n"
        f"{feedback_block}"
    )


async def _generate_investment_plan(
    ticker: str,
    debate_history: str,
    market_snapshot: str,
    cfg: Config,
) -> InvestmentPlan:
    validation_feedback = ""
    last_error = "unknown error"

    for _ in range(_MAX_PLAN_ATTEMPTS):
        prompt = _research_manager_prompt(
            ticker, debate_history, market_snapshot, validation_feedback
        )
        raw = await run_agent(
            prompt=prompt,
            system_prompt=_RESEARCH_MANAGER_SYSTEM,
            model=cfg.deep_model,
            name="research-manager",
        )
        try:
            return parse_investment_plan(raw)
        except ValueError as exc:
            last_error = str(exc)
            validation_feedback = last_error

    raise RuntimeError(
        f"Research Manager failed validation after {_MAX_PLAN_ATTEMPTS} attempts: {last_error}"
    )


async def run_research_manager(
    ticker: str,
    out_path: Path,
    debate_history: str,
    cfg: Config,
    market_snapshot: str = "",
) -> Path:
    """Judges the bull/bear debate using expected-value, priced-in checks, and horizon separation."""
    plan = await _generate_investment_plan(ticker, debate_history, market_snapshot, cfg)
    content = render_investment_plan_markdown(plan)
    write_report(out_path, "Research Manager: Investment Plan", ticker, content)
    return out_path


async def run_portfolio_manager(
    ticker: str,
    out_path: Path,
    risk_debate_history: str,
    research_plan: str,
    trader_plan: str,
    past_context: str,
    cfg: Config,
) -> Path:
    """Synthesises the risk debate into the final PortfolioDecision."""
    lessons_line = (
        f"- Lessons from prior decisions and outcomes:\n{past_context}\n"
        if past_context
        else ""
    )

    pm_rating_scale = (
        "**Rating Scale** (use exactly one):\n"
        "- **Buy**: Strong conviction to enter or add to position\n"
        "- **Overweight**: Favorable outlook, gradually increase exposure\n"
        "- **Hold**: Maintain current position, no action needed\n"
        "- **Underweight**: Reduce exposure, take partial profits\n"
        "- **Sell**: Exit position or avoid entry"
    )

    prompt = (
        f"As the Portfolio Manager, synthesize the risk analysts' debate and deliver the final"
        f" trading decision.\n\n"
        f"{instrument_context(ticker)}\n\n"
        f"---\n\n"
        f"{pm_rating_scale}\n\n"
        f"**Context:**\n"
        f"- Research Manager's investment plan: **{research_plan}**\n"
        f"- Trader's transaction proposal: **{trader_plan}**\n"
        f"{lessons_line}"
        f"**Risk Analysts Debate History:**\n{risk_debate_history}\n\n"
        f"---\n\n"
        f"Be decisive and ground every conclusion in specific evidence from the analysts.\n\n"
        f"Produce your final decision using exactly these fields:\n\n"
        f"**Rating**: <one of Buy/Overweight/Hold/Underweight/Sell>\n\n"
        f"**Executive Summary**: <concise action plan: entry strategy, position sizing, key risk"
        f" levels, time horizon — two to four sentences>\n\n"
        f"**Investment Thesis**: <detailed reasoning anchored in specific evidence from the"
        f" analysts' debate>\n\n"
        f"**Price Target**: <optional target price>\n\n"
        f"**Time Horizon**: <optional recommended holding period>\n\n"
    )

    content = await run_agent(
        prompt=prompt,
        system_prompt="You are the Portfolio Manager. Deliver a decisive, evidence-grounded final trade decision.",
        model=cfg.epic_model,
        name="portfolio-manager",
    )
    write_report(out_path, "Portfolio Manager: Final Trade Decision", ticker, content)
    return out_path
