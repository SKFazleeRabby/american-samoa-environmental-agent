"""Semantic routing checks against the configured model (explicit opt-in)."""
import os

import pytest

from ai_drought_agent.app.agents.routers.router_agent import RouterAgent


@pytest.mark.skipif(os.getenv("RUN_LIVE_AGENT_TESTS") != "1", reason="Requires configured model endpoint")
@pytest.mark.parametrize("question,route,baseline,drought,chart", [
    ("give me the rainfall in Aasu in Jan 2026", "explore", False, False, False),
    ("Show rainfall at Afono for February 2025", "explore", False, False, False),
    ("Get NSTU temperature readings for last week as a table", "explore", False, False, False),
    ("Give me total rainfall at Aasu in Jan 2026", "analytic", False, False, False),
    ("How much rainfall did NSTU receive over the last 30 days?", "analytic", False, False, False),
    ("Which station received the most rainfall last week?", "analytic", False, False, False),
    ("Compare rainfall at Aasu and Afono in January 2026", "analytic", False, False, False),
    ("Was Aasu rainfall below normal in January 2026?", "analytic", True, False, False),
    ("Assess current drought at NSTU", "analytic", False, True, False),
    ("Plot daily rainfall at Aasu in January 2026", "visualize", False, False, True),
    ("Draw a comparison of rainfall totals by station", "analytic", False, False, True),
    ("Show data availability by year for each station", "explore", False, False, True),
    ("When was the last severe drought in American Samoa?", "research", False, False, False),
    ("human: Give me rainfall at Aasu in January 2026\nai: Here are the records.\nhuman: Now total those readings.",
     "analytic", False, False, False),
    ("human: Compare rainfall at Aasu and Afono in January 2026\nai: Here is the comparison.\nhuman: Draw that comparison.",
     "analytic", False, False, True),
])
def test_requested_deliverable(monkeypatch, question, route, baseline, drought, chart):
    from ai_drought_agent.app.config.model_factory import ModelFactory
    original = ModelFactory.get
    monkeypatch.setattr(ModelFactory, "get", lambda effort: original(effort, timeout=20, max_retries=0))
    decision = RouterAgent().route(question)
    assert decision.route == route, decision.rationale
    assert decision.historical_comparison_required is baseline, decision.rationale
    assert decision.drought_required is drought, decision.rationale
    assert decision.visualization_required is chart, decision.rationale
