"""Unit tests for Research Manager structured output validation."""
from __future__ import annotations

import json

import pytest

from agents.investment_plan import InvestmentPlan, parse_investment_plan


def _valid_plan(**overrides) -> dict:
    base = {
        "current_price": 100.0,
        "bull": {"prob": 0.25, "target_price": 130.0, "driver": "upside"},
        "base": {"prob": 0.50, "target_price": 110.0, "driver": "base"},
        "bear": {"prob": 0.25, "target_price": 80.0, "driver": "downside"},
        "recommendation": "Hold",
        "core_target_weight": 0.65,
        "tactical_hedge": "none",
        "trim_price": None,
        "reentry_price": None,
        "stop_loss": 75.0,
        "priced_in_assessment": "drawdown reflects near-term fear",
        "rationale": "EV modestly positive; keep core",
        "strategic_actions": ["Maintain 65% core", "Watch support at $95"],
    }
    base.update(overrides)
    return base


def test_parse_valid_plan() -> None:
    plan = parse_investment_plan(json.dumps(_valid_plan()))
    assert plan.recommendation == "Hold"
    assert plan.expected_return_pct > 0


def test_rejects_probability_sum() -> None:
    data = _valid_plan()
    data["bull"]["prob"] = 0.5
    with pytest.raises(ValueError, match="sum to 1.0"):
        InvestmentPlan.model_validate(data)


def test_rejects_whipsaw() -> None:
    data = _valid_plan(trim_price=160.0, reentry_price=200.0)
    with pytest.raises(ValueError, match="Whipsaw"):
        InvestmentPlan.model_validate(data)


def test_rejects_underweight_with_high_ev() -> None:
    data = _valid_plan(
        recommendation="Underweight",
        bull={"prob": 0.6, "target_price": 200.0, "driver": "x"},
        base={"prob": 0.3, "target_price": 150.0, "driver": "y"},
        bear={"prob": 0.1, "target_price": 90.0, "driver": "z"},
    )
    with pytest.raises(ValueError, match="Contradiction"):
        InvestmentPlan.model_validate(data)


def test_rejects_sell_with_core_weight() -> None:
    data = _valid_plan(recommendation="Sell", core_target_weight=0.5)
    with pytest.raises(ValueError, match="Semantic mismatch"):
        InvestmentPlan.model_validate(data)
