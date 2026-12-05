"""Trader agent — Phase 3."""
from __future__ import annotations

from pathlib import Path

from agent import instrument_context, run_agent, write_report
from config import Config


async def run_trader(
    ticker: str,
    out_path: Path,
    investment_plan: str,
    cfg: Config,
) -> Path:
    """Converts the Research Manager's investment plan into a concrete TraderProposal."""
    prompt = (
        f"Based on a comprehensive analysis by a team of analysts, here is an investment plan"
        f" tailored for {ticker}. {instrument_context(ticker)} This plan incorporates insights"
        f" from current technical market trends, macroeconomic indicators, and social media"
        f" sentiment. Use this plan as a foundation for evaluating your next trading decision.\n\n"
        f"Proposed Investment Plan:\n{investment_plan}\n\n"
        f"---\n\n"
        f"The Research Manager's **Recommendation** uses Buy/Overweight/Hold/Underweight/Sell."
        f" **Target Exposure & Horizon** states the core weight (e.g. 70% long) and any tactical hedge."
        f" Your job is to translate that into portfolio deltas—not a blind binary exit.\n\n"
        f"Rules:\n"
        f"- **Underweight** means a partial trim toward the stated core weight, NOT a full SELL.\n"
        f"- **Hold** means maintain core weight; tactical hedges are separate instructions.\n"
        f"- **Sell** means exit toward 0% core; only use when the plan says Sell or core ~0%.\n"
        f"- FINAL TRANSACTION PROPOSAL must match the economic action: partial trims → **HOLD** "
        f"(with trim notes) unless the plan explicitly targets zero exposure.\n\n"
        f"Produce your trader proposal using exactly these fields:\n\n"
        f"**Core Position**: <e.g. HOLD 70% | REDUCE to 40% | ADD to 90% — mirror Target Exposure>\n\n"
        f"**Tactical**: <hedges, conditional trims, or 'none' — from Strategic Actions>\n\n"
        f"**Action**: <one of Buy/Hold/Sell — headline action on net exposure change>\n\n"
        f"**Reasoning**: <two to four sentences anchored in the plan's EV, priced-in view, and horizon split>\n\n"
        f"**Entry Price**: <optional entry or add level>\n\n"
        f"**Stop Loss**: <optional invalidation from the plan>\n\n"
        f"**Position Sizing**: <explicit % delta vs. prior, not vague>\n\n"
        f"End with the mandatory line:\n"
        f"FINAL TRANSACTION PROPOSAL: **BUY** (or HOLD or SELL, uppercase, matching net economic Action)\n\n"
    )

    content = await run_agent(
        prompt=prompt,
        system_prompt=(
            "You are a trading agent translating a structured investment plan into execution."
            " Preserve core-vs-tactical separation. Do not collapse Underweight into a full sell."
        ),
        model=cfg.deep_model,
        name="trader",
    )
    write_report(out_path, "Trader Proposal", ticker, content)
    return out_path
