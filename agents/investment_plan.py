"""Structured Research Manager output: validate in Python, render Markdown for downstream agents."""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

Rating = Literal["Buy", "Overweight", "Hold", "Underweight", "Sell"]

_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*)\n?```\s*$", re.DOTALL | re.IGNORECASE)


class Scenario(BaseModel):
    prob: float = Field(..., ge=0.0, le=1.0)
    target_price: float = Field(..., gt=0.0)
    driver: str


class InvestmentPlan(BaseModel):
    current_price: float = Field(..., gt=0.0)
    bull: Scenario
    base: Scenario
    bear: Scenario
    recommendation: Rating
    core_target_weight: float = Field(..., ge=0.0, le=1.0)
    tactical_hedge: str
    trim_price: float | None = None
    reentry_price: float | None = None
    stop_loss: float | None = None
    priced_in_assessment: str
    rationale: str
    strategic_actions: list[str]

    @property
    def expected_price(self) -> float:
        return (
            self.bull.prob * self.bull.target_price
            + self.base.prob * self.base.target_price
            + self.bear.prob * self.bear.target_price
        )

    @property
    def expected_return_pct(self) -> float:
        return (self.expected_price / self.current_price - 1.0) * 100.0

    @model_validator(mode="after")
    def validate_logic(self) -> InvestmentPlan:
        total_p = self.bull.prob + self.base.prob + self.bear.prob
        if abs(total_p - 1.0) > 0.02:
            raise ValueError(f"Scenario probabilities must sum to 1.0 (got {total_p:.2f})")

        if not (
            self.bear.target_price <= self.base.target_price <= self.bull.target_price
        ):
            raise ValueError("Target prices must satisfy Bear <= Base <= Bull")

        if (
            self.trim_price is not None
            and self.reentry_price is not None
            and self.reentry_price > self.trim_price
        ):
            raise ValueError(
                f"Whipsaw trap detected: reentry_price ({self.reentry_price}) > "
                f"trim_price ({self.trim_price}). Use options hedge or adjust levels."
            )

        ev = self.expected_return_pct
        if self.recommendation in ("Underweight", "Sell") and ev > 15.0:
            raise ValueError(
                f"Contradiction: rating is {self.recommendation} despite +{ev:.1f}% expected return. "
                "Re-evaluate scenario probabilities or use Hold + tactical hedge."
            )
        if self.recommendation in ("Buy", "Overweight") and ev < 0.0:
            raise ValueError(
                f"Contradiction: rating is {self.recommendation} despite negative EV ({ev:.1f}%)."
            )

        if self.recommendation == "Sell" and self.core_target_weight > 0.10:
            raise ValueError(
                f"Semantic mismatch: Sell requires weight <= 10%, got {self.core_target_weight:.0%}. "
                "Use Underweight for partial trims."
            )

        return self


INVESTMENT_PLAN_JSON_SCHEMA = """{
  "current_price": <float, latest price from snapshot>,
  "bull": {"prob": <0-1>, "target_price": <float>, "driver": "<1 line>"},
  "base": {"prob": <0-1>, "target_price": <float>, "driver": "<1 line>"},
  "bear": {"prob": <0-1>, "target_price": <float>, "driver": "<1 line>"},
  "recommendation": "Buy|Overweight|Hold|Underweight|Sell",
  "core_target_weight": <0-1, e.g. 0.75 for 75% core long>,
  "tactical_hedge": "<hedge description or 'none'>",
  "trim_price": <float or null>,
  "reentry_price": <float or null>,
  "stop_loss": <float or null>,
  "priced_in_assessment": "<what risks are already in the multiple/drawdown>",
  "rationale": "<survived materiality & priced-in tests>",
  "strategic_actions": ["<execution step>", "..."]
}"""


def extract_json_object(text: str) -> str:
    """Pull a single JSON object out of an LLM response."""
    stripped = text.strip()
    fence = _JSON_FENCE_RE.match(stripped)
    if fence:
        stripped = fence.group(1).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in model response")
    return stripped[start : end + 1]


def parse_investment_plan(text: str) -> InvestmentPlan:
    raw = extract_json_object(text)
    try:
        return InvestmentPlan.model_validate(json.loads(raw))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc
    except ValidationError as exc:
        raise ValueError(str(exc)) from exc


def render_investment_plan_markdown(plan: InvestmentPlan) -> str:
    core_pct = plan.core_target_weight * 100.0
    actions = "\n".join(f"- {step}" for step in plan.strategic_actions)

    trim_line = f"${plan.trim_price:.2f}" if plan.trim_price is not None else "n/a"
    reentry_line = f"${plan.reentry_price:.2f}" if plan.reentry_price is not None else "n/a"
    stop_line = f"${plan.stop_loss:.2f}" if plan.stop_loss is not None else "n/a"

    return (
        f"**Scenario Table**:\n"
        f"| Case | Probability | Price Target | Key Driver |\n"
        f"|---|---|---|---|\n"
        f"| Bull | {plan.bull.prob * 100:.0f}% | ${plan.bull.target_price:.2f} | {plan.bull.driver} |\n"
        f"| Base | {plan.base.prob * 100:.0f}% | ${plan.base.target_price:.2f} | {plan.base.driver} |\n"
        f"| Bear | {plan.bear.prob * 100:.0f}% | ${plan.bear.target_price:.2f} | {plan.bear.driver} |\n"
        f"- **Implied Expected Return**: {plan.expected_return_pct:+.1f}% from "
        f"${plan.current_price:.2f} (probability-weighted target ${plan.expected_price:.2f})\n\n"
        f"**Recommendation**: {plan.recommendation}\n\n"
        f"**Target Exposure & Horizon**: Core: {core_pct:.0f}% long (6–12M) | "
        f"Tactical: {plan.tactical_hedge}\n\n"
        f"**Priced-In Assessment**: {plan.priced_in_assessment}\n\n"
        f"**Rationale**: {plan.rationale}\n\n"
        f"**Execution Levels**: trim {trim_line} | re-entry {reentry_line} | stop {stop_line}\n\n"
        f"**Strategic Actions**:\n{actions}\n"
    )
