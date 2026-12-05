"""Ground-truth excerpts from Phase 1 reports for the Research Manager."""
from __future__ import annotations


def _report_body(report: str, max_chars: int) -> str:
    text = report.strip()
    if "---" in text:
        text = text.split("---", 1)[-1].strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3].rstrip() + "..."


def build_market_snapshot(
    market_report: str,
    fundamentals_report: str,
    *,
    max_chars_per_report: int = 4500,
) -> str:
    """Condensed Phase 1 analyst output the manager must weigh against debate rhetoric."""
    market = _report_body(market_report, max_chars_per_report)
    fundamentals = _report_body(fundamentals_report, max_chars_per_report)
    return (
        "**Market technical report (Phase 1 ground truth — not negotiable):**\n"
        f"{market}\n\n"
        "**Fundamentals report (Phase 1 ground truth — not negotiable):**\n"
        f"{fundamentals}"
    )
