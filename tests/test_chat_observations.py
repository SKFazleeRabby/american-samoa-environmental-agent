from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from ai_drought_agent.app.agents.routers.schemas import RouteDecision
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.database.models import Base, Observation, Station, Variable
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
from ai_drought_agent.app.models.observation_request import ObservationRequest, ObservationResult, ObservationSelection
from ai_drought_agent.app.services.chat_observation_service import ChatObservationService, requires_observations


def row(day=1, value=0.0, **updates):
    return {'station_code': 'Aasu Uh', 'variable_code': 'precipitation', 'unit': 'mm',
            'local_date': date(2026, 1, day), 'observed_at': datetime(2026, 1, day, 11, tzinfo=timezone.utc),
            'interval_seconds': 86400, 'value': value, 'quality_flag': 'unreviewed',
            'completeness_pct': 100.0, **updates}


@pytest.fixture
def service():
    stations = Mock()
    stations.get_all.return_value = [SimpleNamespace(code='Aasu Uh', name='Aasu Uh'),
                                     SimpleNamespace(code='Afono Uh', name='Afono Uh')]
    variables = Mock()
    variables.get_all.return_value = [SimpleNamespace(code='precipitation', name='Rainfall', unit='mm')]
    observations = Mock()
    observations.get_recorded_selection.return_value = [row(), row(2, 1.27)]
    return ChatObservationService(stations, variables, observations)


def test_bounded_request_requires_query_and_never_asks_model_to_finish(service):
    service._model_plan = Mock(side_effect=AssertionError('Unexpected model call'))
    result = service.run('Give me the rainfall in Aasu in Jan 2026')
    assert result.status == 'ok'
    selection = service.observations.get_recorded_selection.call_args.args[0]
    assert selection.station_codes == ['Aasu Uh']
    assert selection.variable_codes == ['precipitation']
    assert selection.start_date == date(2026, 1, 1)
    assert selection.end_date == date(2026, 1, 31)
    assert service.observations.get_recorded_selection.call_count == 1
    assert service.variables.get_all.call_count == 1
    answer = service.render(result)
    assert '0.0' in answer and '1.27' in answer
    assert 'no recorded observations' not in answer.casefold()


def test_follow_up_inherits_selection_and_changes_only_explicit_month(service):
    initial = service.run('rainfall in Aasu in Jan 2026')
    plan = service.plan('And February?', initial.selection.model_dump(mode='json'))
    assert plan.station_codes == ['Aasu Uh']
    assert plan.variable_codes == ['precipitation']
    assert (plan.start_date, plan.end_date) == (date(2026, 2, 1), date(2026, 2, 28))
    changed = service.plan('Now Afono', initial.selection.model_dump(mode='json'))
    assert changed.station_codes == ['Afono Uh']
    assert changed.start_date == date(2026, 1, 1)


def test_explicit_variable_and_relative_year_replace_previous_selection(service, monkeypatch):
    from ai_drought_agent.app.services import chat_observation_service as module
    monkeypatch.setattr(module, 'today_local', lambda: date(2026, 12, 6))
    previous = ObservationSelection(station_codes=['Aasu Uh'], variable_codes=['precipitation'],
                                    start_date=date(2026, 1, 1), end_date=date(2026, 1, 5))
    service.variables.get_all.return_value.append(SimpleNamespace(code='air_temp', name='Air Temperature', unit='C'))
    service.observations.get_recorded_selection.return_value = [row(
        value=25., variable_code='air_temp', unit='C', local_date=date(2025, 1, 1),
        observed_at=datetime(2025, 1, 1, 11, tzinfo=timezone.utc))]
    service._model_plan = Mock(side_effect=AssertionError('Relative calendar year should not need an LLM'))
    result = service.run('Show temperature readings at Aasu in january last year', previous.model_dump(mode='json'))
    assert result.status == 'ok'
    assert result.selection.variable_codes == ['air_temp']
    assert (result.selection.start_date, result.selection.end_date) == (date(2025, 1, 1), date(2025, 1, 31))
    service._model_plan.assert_not_called()


def test_unresolved_model_plan_cannot_make_data_availability_claims(service):
    service._model_plan = Mock(return_value=ObservationRequest(
        clarification='No temperature data exists because the previous selection is rainfall.'))
    result = service.run('Show rainfall at Aasu in the first week of January 2025')
    assert result.status == 'invalid_selection'
    answer = service.render(result)
    assert 'No temperature data exists' not in answer
    assert 'No observation query ran' in answer
    service.observations.get_recorded_selection.assert_not_called()


@pytest.mark.parametrize('question', ['What about CO2?', 'Show CO2 at Aasu in Jan 2026'])
def test_unknown_followup_variable_does_not_reuse_rainfall(service, question):
    initial = service.run('rainfall in Aasu in Jan 2026')
    service.observations.get_recorded_selection.reset_mock()
    result = service.run(question, initial.selection.model_dump(mode='json'))
    assert result.status == 'invalid_selection'
    service.observations.get_recorded_selection.assert_not_called()


def test_empty_query_is_distinct_from_query_failure(service):
    service.observations.get_recorded_selection.return_value = []
    empty = service.run('rainfall in Aasu in Jan 2026')
    assert empty.status == 'empty'
    assert 'No matching recorded observations' in service.render(empty)
    service.observations.get_recorded_selection.side_effect = SQLAlchemyError('private DB diagnostic')
    failed = service.run('rainfall in Aasu in Jan 2026')
    assert failed.status == 'query_failed'
    assert 'No matching' not in service.render(failed)
    assert 'private DB diagnostic' not in service.render(failed)


@pytest.mark.parametrize('updates', [{'value': float('nan')}, {'station_code': 'Other'},
                                     {'unit': 'inches'}, {'local_date': date(2025, 12, 31)},
                                     {'interval_seconds': 3600}, {'quality_flag': 'invalid'}])
def test_bad_results_cannot_be_rendered_as_empty_or_valid(service, updates):
    service.observations.get_recorded_selection.return_value = [row(**updates)]
    result = service.run('rainfall in Aasu in Jan 2026')
    assert result.status == 'validation_failed'
    assert not result.rows
    assert 'No matching' not in service.render(result)


def test_missing_period_is_clarification_without_query(service):
    result = service.run('Show rainfall at Aasu')
    assert result.status == 'invalid_selection'
    service.observations.get_recorded_selection.assert_not_called()
    assert 'period' in result.detail


def test_model_cannot_replace_explicit_scope_or_invent_station(service):
    service._model_plan = Mock(return_value=ObservationRequest(station_codes=['Afono Uh'],
        variable_codes=['precipitation'], start_date=date(2020, 1, 1), end_date=date(2020, 1, 5)))
    result = service.run('rainfall in Atlantis in Jan 2026')
    assert result.status == 'invalid_selection'
    service.observations.get_recorded_selection.assert_not_called()


def test_truncation_is_visible_and_zero_partial_readings_are_preserved(service, monkeypatch):
    monkeypatch.setattr(settings, 'max_rows', 1)
    service.observations.get_recorded_selection.return_value = [row(quality_flag='partial', completeness_pct=80), row(2)]
    result = service.run('rainfall in Aasu in Jan 2026')
    assert result.truncated and result.status == 'ok'
    assert 'partial' in service.render(result)
    assert 'Preview truncated' in service.render(result)


@pytest.mark.parametrize('question', ['What variables are available?', 'List active stations',
                                     'Show rainfall availability by year', 'What is its unit?'])
def test_metadata_requests_keep_existing_path(question):
    assert not requires_observations(question, previous={'station_codes': ['Aasu Uh']})


def test_result_contract_rejects_unsupported_success():
    with pytest.raises(ValidationError):
        ObservationResult(status='ok', rows=[])


@pytest.fixture
def database(monkeypatch):
    from ai_drought_agent.app.database.repositories import observation_repository, station_repository, variable_repository
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([
            Station(id=1, code='Aasu Uh', name='Aasu Uh', timezone='Pacific/Pago_Pago', category='weather', status='active'),
            Station(id=2, code='Afono Uh', name='Afono Uh', timezone='Pacific/Pago_Pago', category='weather', status='active'),
            Variable(id=1, code='precipitation', name='Rainfall', unit='mm'),
        ])
        values = [0., 1.27, 3.81, 40.132, 1.016] + [2.] * 26
        for day, value in enumerate(values, 1):
            session.add(Observation(station_id=1, variable_id=1, interval_seconds=86400,
                local_date=date(2026, 1, day), observed_at=datetime(2026, 1, day, 11),
                value=value, quality_flag='unreviewed', completeness_pct=100))
        # Timestamp and local reporting day intentionally differ; selection must use local_date.
        session.add(Observation(station_id=1, variable_id=1, interval_seconds=3600,
            local_date=date(2025, 12, 31), observed_at=datetime(2026, 1, 1, 12), value=999, quality_flag='valid'))
        session.commit()
    for module in [observation_repository, station_repository, variable_repository]:
        monkeypatch.setattr(module, 'database', SimpleNamespace(session=lambda: Session(engine)))
    yield engine
    engine.dispose()


def test_real_graph_retrieves_all_31_days_even_if_model_would_claim_no_data(database, monkeypatch):
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.graph.workflow import graph
    calls = []

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self
        def _generate(self, *args, **kwargs):
            calls.append('unnecessary explorer generation')
            return super()._generate(*args, **kwargs)

    monkeypatch.setattr(ModelFactory, 'get', lambda effort, **kwargs: Model(responses=[AIMessage(content='No data exists.')]))
    monkeypatch.setattr(nodes, 'RouterAgent', lambda: SimpleNamespace(route=lambda question: RouteDecision(
        route='explore', intent='EXPLORE', explore_operation='observations', rationale='Read records')))
    state = graph.invoke({'messages': [('user', 'Give me rainfall in Aasu in Jan 2026')]},
                         config={'configurable': {'thread_id': 'observation-e2e'}})
    evidence = state['observation_result']
    assert evidence['status'] == 'ok'
    assert len(evidence['rows']) == 31
    assert [r['value'] for r in evidence['rows'][:5]] == [0., 1.27, 3.81, 40.132, 1.016]
    assert 'Returned 31 recorded observations' in state['chat_answer']['content']
    assert not calls
    followup = graph.invoke({'messages': [('user', 'And February?')]},
                            config={'configurable': {'thread_id': 'observation-e2e'}})
    assert followup['observation_result']['status'] == 'empty'
    assert followup['observation_selection']['start_date'] == '2026-02-01'


def test_repository_filters_local_date_cadence_quality_and_case_resolution(database):
    from ai_drought_agent.app.tools.database_tools import station_resolver
    for name in ['Aasu', 'Aasu Uh', 'aasu uh', ' AASU UH ']:
        assert station_resolver.invoke({'station_code': name}) == 'Aasu Uh'
    selection = ObservationSelection(station_codes=['Aasu Uh'], variable_codes=['precipitation'],
                                      start_date=date(2026, 1, 1), end_date=date(2026, 1, 31))
    rows = ObservationRepository().get_recorded_selection(selection, limit=101)
    assert len(rows) == 31
    assert all(r['value'] != 999 for r in rows)


def test_http_chat_followup_keeps_selection_without_cross_session_defaults(database, monkeypatch):
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.services.chat_service import ChatService

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    monkeypatch.setattr(ModelFactory, 'get', lambda effort, **kwargs: Model(responses=[AIMessage(content='unused')]))
    monkeypatch.setattr(nodes, 'RouterAgent', lambda: SimpleNamespace(route=lambda question: RouteDecision(
        route='explore', intent='EXPLORE', explore_operation='observations', rationale='Read records')))
    service = ChatService()
    first = service.send('Give me rainfall in Aasu in Jan 2026')
    assert 'Returned 31 recorded observations' in first['answer'].content
    followup = service.send('And February?', first['conversation_id'])
    assert '2026-02-01 through 2026-02-28' in followup['answer'].content
    assert 'No matching recorded observations' in followup['answer'].content
    unrelated = service.send('Show rainfall at Aasu')
    assert 'invalid_selection' in unrelated['answer'].content
    assert 'Specify the observation period' in unrelated['answer'].content
