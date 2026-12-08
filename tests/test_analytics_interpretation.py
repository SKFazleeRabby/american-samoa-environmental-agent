from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import ToolMessage

from ai_drought_agent.app.agents.analysis_judge import AnalysisJudge, NarrativeReview
from ai_drought_agent.app.agents.schemas.analysis import AnalysisDraft
from ai_drought_agent.app.services.visualization_service import VisualizationService


def comparison():
    return AnalysisDraft(summary='Aasu 214.884 mm; Afono 118.618 mm.',
        summary_table={'columns': ['Station', 'Rainfall (mm)'], 'rows': [['Aasu Uh', 214.884], ['Afono Uh', 118.618]]},
        detail_analysis='Both stations reported 30 days.',
        detail_table={'columns': ['Station', 'Observed days', 'Expected days', 'Coverage (%)'],
                      'rows': [['Aasu Uh', 30, 30, 100], ['Afono Uh', 30, 30, 100]]}, charts=[])


def test_two_station_arithmetic_is_exact_and_names_its_reference():
    contrast = AnalysisJudge.comparison_evidence(comparison())[0]
    assert contrast['metric'] == 'Rainfall (mm)'
    assert contrast['first'] == 'Aasu Uh' and contrast['second'] == 'Afono Uh'
    assert contrast['first_minus_second'] == pytest.approx(96.266)
    assert contrast['first_divided_by_second'] == pytest.approx(1.81156, abs=0.00001)
    assert contrast['percent_difference_relative_to_second'] == pytest.approx(81.1557, abs=0.001)


def test_missing_and_zero_reference_are_not_turned_into_ratios():
    draft = comparison()
    draft.summary_table.rows[1][1] = 0
    assert 'first_divided_by_second' not in AnalysisJudge.comparison_evidence(draft)[0]
    draft.summary_table.rows[1][1] = None
    assert all(c['table'] != 'summary_table' for c in AnalysisJudge.comparison_evidence(draft))


def test_temperatures_and_percentage_metrics_do_not_get_misleading_ratios():
    draft = comparison()
    draft.summary_table.columns[1] = 'Temperature (C)'
    draft.summary_table.rows = [['Aasu Uh', 30], ['Afono Uh', 25]]
    contrast = AnalysisJudge.comparison_evidence(draft)[0]
    assert contrast['first_minus_second'] == 5
    assert 'first_divided_by_second' not in contrast
    draft.summary_table.columns[1] = 'Coverage (%)'
    contrast = AnalysisJudge.comparison_evidence(draft)[0]
    assert contrast['difference_unit'] == 'percentage points'
    assert 'percent_difference_relative_to_second' not in contrast


def test_final_prose_corrects_amount_percentage_units_without_altering_real_coverage_points():
    draft = comparison()
    text = 'Rainfall was roughly 81\u202fpercentage\u202fpoints higher relative to Afono.'
    assert AnalysisJudge.normalize_comparison_units(text, draft) == 'Rainfall was roughly 81% higher relative to Afono.'
    draft.detail_table.rows[1][3] = 80
    text = 'Rainfall was 81 percentage points higher; coverage differed by 20 percentage points.'
    assert AnalysisJudge.normalize_comparison_units(text, draft) == 'Rainfall was 81% higher; coverage differed by 20 percentage points.'
    # Do not silently reinterpret an ambiguous contrast or unsupported number.
    draft.detail_table.rows[1][3] = 19
    assert AnalysisJudge.normalize_comparison_units('An 81 percentage point difference.', draft) == 'An 81 percentage point difference.'
    assert AnalysisJudge.normalize_comparison_units('A 99 percentage point difference.', draft) == 'A 99 percentage point difference.'


def test_fallback_figure_uses_primary_measurement_instead_of_coverage():
    figure = VisualizationService().analysis_figures(comparison())[0].figure
    assert figure['data'][0]['x'] == ['Aasu Uh', 'Afono Uh']
    assert figure['data'][0]['y'] == [214.884, 118.618]
    assert figure['layout']['yaxis']['title']['text'] == 'Rainfall (mm)'


def test_missing_evidence_does_not_generate_a_placeholder_chart():
    draft = comparison()
    draft.summary_table.rows = [['Aasu Uh', None], ['Afono Uh', None]]
    draft.detail_table.columns, draft.detail_table.rows = [], []
    assert VisualizationService().analysis_figures(draft) == []


def test_graph_marks_numeric_analysis_for_visualization_even_if_router_omits_flag(monkeypatch):
    from ai_drought_agent.app.agents.routers.schemas import RouteDecision
    from ai_drought_agent.app.graph import nodes
    from langchain_core.messages import HumanMessage
    decision = RouteDecision(route='analytic', intent='ANALYTICAL', rationale='A station comparison')
    monkeypatch.setattr(nodes, 'activity', lambda _: None)
    monkeypatch.setattr(nodes, 'RouterAgent', lambda: SimpleNamespace(route=lambda _: decision))
    update = nodes.route_node({'messages': [HumanMessage(content='Compare Aasu and Afono rainfall')]})
    assert update['route'].route == 'analytic' and update['route'].visualization_required


@pytest.mark.asyncio
async def test_existing_judge_gets_arithmetic_quality_context_and_interpretation_rules(monkeypatch):
    from ai_drought_agent.app.agents import analysis_judge as module
    review = NarrativeReview(issues=['Summary repeats cells'], revised_summary='Aasu recorded about 81% more rainfall.',
                             revised_detail_analysis='Complete recorded-day coverage supports comparing these two recorded totals.')
    reviewer = SimpleNamespace(ainvoke=AsyncMock(return_value=review))
    model = SimpleNamespace(with_structured_output=Mock(return_value=reviewer))
    monkeypatch.setattr(module.ModelFactory, 'get', Mock(return_value=model))
    evidence = ToolMessage(name='compare_station_rainfall', tool_call_id='1',
        content='{"padding":"' + 'x' * 1250 + '","partial_days":4}')
    result = await AnalysisJudge().review('Compare rainfall and coverage', comparison(), [evidence])
    messages = reviewer.ainvoke.call_args.args[0]
    assert 'only repeats table values needs revision' in messages[0][1]
    assert 'statistical significance' in messages[0][1]
    assert 'percent_difference_relative_to_second' in messages[1][1]
    assert '"partial_days":4' in messages[1][1]
    assert result == review
    reviewer.ainvoke.assert_awaited_once()
