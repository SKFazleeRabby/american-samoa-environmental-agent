import csv
from datetime import date
from io import StringIO

import pytest

from test_dashboard_api import api_db
from ai_drought_agent.app.services import explorer_service, explorer_planner


SCOPE = {"start_date": "2025-01-01", "end_date": "2025-01-03", "station_codes": ["A", "B"],
         "variable_codes": ["precipitation"], "resolution": "daily"}


def test_monthly_year_to_date_averages_match_chart_pages_and_csv(api_db,monkeypatch):
    from datetime import UTC, datetime
    from ai_drought_agent.app.database.models import Observation
    from ai_drought_agent.app.config.model_factory import ModelFactory
    client,factory,_ = api_db
    for module in (explorer_service,explorer_planner):
        monkeypatch.setattr(module,'today_local',lambda:date(2025,2,4))
    monkeypatch.setattr(ModelFactory,'get',lambda *a,**k:pytest.fail('Calendar years and monthly means must not need model planning'))
    with factory() as session:
        for day,value in [(1,30),(3,10)]:
            session.add(Observation(station_id=1,variable_id=1,interval_seconds=86400,
                local_date=date(2025,2,day),observed_at=datetime(2025,2,day,tzinfo=UTC),value=value))
        session.commit()
    response=client.post('/api/v1/explorer/query',json={'question':'give me monthly average rainfall in Station A in 2025'})
    assert response.status_code == 200,response.text
    report=response.json()
    assert (report['scope']['start_date'],report['scope']['end_date']) == ('2025-01-01','2025-02-03')
    assert report['scope']['resolution']=='monthly' and report['scope']['statistic']=='mean'
    assert [r['value'] for r in report['data']['rows']] == [5,20]  # zero retained, missing days excluded
    assert [r['expected_days'] for r in report['data']['rows']] == [31,3]
    assert [r['observed_days'] for r in report['data']['rows']] == [3,2]
    assert [p['value'] for p in report['chart_data']] == [5,20]
    assert report['summary_table'][0]['value']==11  # Weighted across daily evidence, not mean of monthly means.
    assert 'year-to-date' in report['summary'] and 'incomplete' in report['summary']
    selection={k:v for k,v in report['scope'].items() if k!='chart_type'}
    page=client.post('/api/v1/explorer/records',json={**selection,'page':2,'page_size':1}).json()
    assert page['rows'][0]['value']==20 and page['total_rows']==2
    exported=client.post('/api/v1/explorer/export.csv',json=selection)
    assert exported.status_code==200,exported.text
    rows=list(csv.DictReader(StringIO(exported.text.lstrip('\ufeff'))))
    assert [float(r['value']) for r in rows]==[5,20]
    assert all(r['aggregation']=='mean' for r in rows)


@pytest.mark.parametrize('question',[
    'Show monthly rainfall at Station A in 2027',
    'Show rainfall at Station A from 2026-01-01 to 2026-12-31',
])
def test_explicit_future_periods_are_not_silently_clipped(api_db,monkeypatch,question):
    client,_,_=api_db
    for module in (explorer_service,explorer_planner):
        monkeypatch.setattr(module,'today_local',lambda:date(2026,12,7))
    response=client.post('/api/v1/explorer/query',json={'question':question})
    assert response.status_code==422 and 'completed' in response.json()['detail']


@pytest.mark.parametrize('question,expected', [
    ('Show rainfall and temperature at Station A from 2025-01-01 to 2025-01-03', ['precipitation', 'air_temperature']),
    ('Show temperature, rainfall and soil moisture at Station A from 2025-01-01 to 2025-01-03', ['air_temperature', 'precipitation', 'soil_moisture']),
    ('Show all available variables at Station A from 2025-01-01 to 2025-01-03', ['air_temperature', 'precipitation', 'soil_moisture']),
    ('Plot temperature versus rainfall at Station A from 2025-01-01 to 2025-01-03', ['air_temperature', 'precipitation']),
])
def test_multiple_variables_preserve_requested_order_without_model(api_db, monkeypatch, question, expected):
    from ai_drought_agent.app.config.model_factory import ModelFactory
    monkeypatch.setattr(ModelFactory, 'get', lambda *a, **k: pytest.fail('Catalog query must not need a model'))
    client, _, _ = api_db
    response = client.post('/api/v1/explorer/query', json={'question': question})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['scope']['variable_codes'] == expected
    assert [v['code'] for v in report['variables']] == expected
    assert {row['variable_code'] for row in report['data']['rows']} == {'precipitation', 'air_temperature'}
    assert all(row['value'] is not None for row in report['data']['rows'])
    assert {point['variable_code'] for point in report['chart_data']} >= {'precipitation', 'air_temperature'}
    if report['scope']['chart_type'] == 'scatter':
        pair = next(p for p in report['chart_data'] if p['second_value'] is not None)
        assert pair['variable_code'] == 'air_temperature' and (pair['value'], pair['second_value']) == (21, 10)


def test_add_variable_followup_extends_selection_but_replacement_does_not(api_db):
    client, _, _ = api_db
    context = {**SCOPE, 'chart_type': 'line'}
    added = client.post('/api/v1/explorer/query', json={'question': 'Also include temperature', 'context': context})
    assert added.status_code == 200, added.text
    assert added.json()['scope']['variable_codes'] == ['precipitation', 'air_temperature']
    changed = client.post('/api/v1/explorer/query', json={'question': 'Show temperature', 'context': added.json()['scope']})
    assert changed.json()['scope']['variable_codes'] == ['air_temperature']


def test_missing_primary_variable_keeps_other_measurements_and_coverage(api_db):
    from datetime import UTC, datetime
    from ai_drought_agent.app.database.models import Observation
    client, factory, _ = api_db
    with factory() as session:
        session.add(Observation(station_id=2, variable_id=2, interval_seconds=86400,
            local_date=date(2025, 1, 2), observed_at=datetime(2025, 1, 2, tzinfo=UTC), value=26))
        session.commit()
    report = client.post('/api/v1/explorer/query', json={'question':
        'Show rainfall and temperature at Station B from 2025-01-01 to 2025-01-03'}).json()
    rows = report['data']['rows']
    assert len(rows) == 4
    assert any(r['period'] == '2025-01-02' and r['variable_code'] == 'air_temperature' and r['value'] == 26 for r in rows)
    assert not any(r['period'] == '2025-01-02' and r['variable_code'] == 'precipitation' for r in rows)
    assert all(s['expected_days'] == 3 and s['observed_days'] == 2 for s in report['summary_table'])
    csv_rows = list(csv.DictReader(StringIO(client.post('/api/v1/explorer/export.csv', json={
        **SCOPE, 'station_codes': ['B'], 'variable_codes': ['precipitation', 'air_temperature']}).text.lstrip('\ufeff'))))
    assert len(csv_rows) == 4 and all(r['value'] != '' for r in csv_rows)


def test_missing_only_aggregated_periods_are_omitted(api_db):
    client, _, _ = api_db
    scope = {**SCOPE, 'station_codes': ['A'], 'variable_codes': ['air_temperature'],
             'start_date': '2025-01-02', 'resolution': 'weekly'}
    preview = client.post('/api/v1/explorer/export/preview', json=scope).json()
    assert preview['total_rows'] == 0
    assert client.post('/api/v1/explorer/records', json=scope).json()['rows'] == []


def test_model_fallback_cannot_drop_explicit_variables(api_db, monkeypatch):
    from ai_drought_agent.app.config.model_factory import ModelFactory
    class Planner:
        def with_structured_output(self, schema):
            self.schema = schema
            return self
        def invoke(self, _):
            return self.schema(scope={**SCOPE, 'station_codes': ['A']}, clarification='')
    monkeypatch.setattr(ModelFactory, 'get', lambda *a, **k: Planner())
    client, _, _ = api_db
    report = client.post('/api/v1/explorer/query', json={'question':
        'Show temperature and rainfall at Station A over the past two weeks'}).json()
    assert report['planner'] == 'language_model'
    assert report['scope']['variable_codes'] == ['air_temperature', 'precipitation']


def test_scatter_never_silently_truncates_a_three_variable_request(api_db):
    client, _, _ = api_db
    response = client.post('/api/v1/explorer/query', json={'question':
        'Scatter rainfall versus temperature and soil moisture at Station A from 2025-01-01 to 2025-01-03'})
    assert response.status_code == 422 and 'two' in response.json()['detail']


@pytest.mark.parametrize("question,stations,variable,start,end", [
    ("can you get me the rainfall data for Aasu in December 2025", ["Aasu Uh"], "precipitation", "2025-12-01", "2025-12-31"),
    ("Give me rainfall Data for Airport5101 from march 2026 to Oct 2026", ["Airport5101"], "precipitation", "2026-03-01", "2026-10-31"),
    ("show me the temperature data in Oct 2026", ["Aasu Uh", "Airport5101"], "air_temperature", "2026-10-01", "2026-10-31"),
    ("rainfall for December 2025", ["Aasu Uh", "Airport5101"], "precipitation", "2025-12-01", "2025-12-31"),
    ("What about Oct 2026?", ["Aasu Uh", "Airport5101"], "precipitation", "2026-10-01", "2026-10-31"),
])
def test_historical_questions_override_selected_week_without_model(api_db, monkeypatch, question, stations, variable, start, end):
    from ai_drought_agent.app.database.models import Station
    from ai_drought_agent.app.config.model_factory import ModelFactory
    client, factory, _ = api_db
    with factory() as session:
        for station_id, name in [(1, "Aasu Uh"), (2, "Airport5101")]:
            station = session.get(Station, station_id)
            station.code = station.name = name
        session.commit()
    for module in (explorer_service, explorer_planner):
        monkeypatch.setattr(module, "today_local", lambda: date(2026, 11, 30))
    def no_model(*args, **kwargs):
        pytest.fail("A supported month query must not need a language model")
    monkeypatch.setattr(ModelFactory, "get", no_model)
    context = {**SCOPE, "station_codes": ["Aasu Uh", "Airport5101"],
               "start_date": "2026-11-23", "end_date": "2026-11-29"}
    response = client.post("/api/v1/explorer/query", json={"question": question, "context": context})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["planner"] == "catalog_parser"
    assert report["scope"]["start_date"] == start
    assert report["scope"]["end_date"] == end
    assert report["scope"]["station_codes"] == stations
    assert report["scope"]["variable_codes"] == [variable]
    assert report['data']['rows'] == [] and report['data']['total_rows'] == 0


def test_period_omitted_keeps_context_but_explicit_iso_dates_override_it(api_db, monkeypatch):
    client, _, _ = api_db
    monkeypatch.setattr(explorer_service, "today_local", lambda: date(2026, 11, 30))
    response = client.post("/api/v1/explorer/query", json={"question": "show rainfall", "context": SCOPE})
    assert response.status_code == 200
    assert response.json()["scope"]["start_date"] == SCOPE["start_date"]
    response = client.post("/api/v1/explorer/query", json={"question": "show rainfall from 2024-01-01 to 2024-01-31", "context": SCOPE})
    assert response.status_code == 200
    assert response.json()["scope"]["start_date"] == "2024-01-01"


def test_new_chat_uses_latest_seven_available_days(api_db, monkeypatch):
    client, _, _ = api_db
    for module in (explorer_service, explorer_planner):
        monkeypatch.setattr(module, "today_local", lambda: date(2026, 11, 30))
    response = client.post("/api/v1/explorer/query", json={"question": "show rainfall"})
    assert response.status_code == 200, response.text
    scope = response.json()["scope"]
    assert (scope["start_date"], scope["end_date"]) == ("2024-12-28", "2025-01-03")


def test_overview_dates_change_summary_and_do_not_change_new_chat(api_db, monkeypatch):
    client, _, _ = api_db
    for module in (explorer_service, explorer_planner):
        monkeypatch.setattr(module, "today_local", lambda: date(2026, 11, 30))
    response = client.get("/api/v1/explorer/overview?start_date=1991-01-01&end_date=1991-01-03")
    assert response.status_code == 200, response.text
    overview = response.json()
    assert overview["start_date"] == "1991-01-01"
    assert overview["end_date"] == "1991-01-03"
    assert next(s for s in overview["summaries"] if s["variable_code"] == "precipitation")["value"] == 180
    chat = client.post("/api/v1/explorer/query", json={"question": "show rainfall"}).json()
    assert chat["scope"]["end_date"] == "2025-01-03"
    assert client.get("/api/v1/explorer/overview?start_date=1991-01-01").status_code == 422
    assert client.get("/api/v1/explorer/overview?start_date=2026-11-29&end_date=2026-12-01").status_code == 422


@pytest.mark.parametrize("question,start,end", [
    ("rainfall at Station A in the first fortnight of October 2026", "2026-10-01", "2026-10-14"),
    ("rainfall at Station A over the past two weeks", "2026-11-16", "2026-11-29"),
    ("rainfall at Station A since September 15, 2026", "2026-09-15", "2026-11-29"),
])
def test_diverse_period_wording_reaches_bounded_model(api_db, monkeypatch, question, start, end):
    from ai_drought_agent.app.config.model_factory import ModelFactory
    class Planner:
        def with_structured_output(self, schema):
            self.schema = schema
            return self
        def invoke(self, messages):
            assert "aliases" in messages[0]["content"]
            return self.schema(scope={**SCOPE, "station_codes": ["A"], "start_date": start, "end_date": end}, clarification="")
    monkeypatch.setattr(ModelFactory, "get", lambda *args, **kwargs: Planner())
    for module in (explorer_service, explorer_planner):
        monkeypatch.setattr(module, "today_local", lambda: date(2026, 11, 30))
    client, _, _ = api_db
    response = client.post("/api/v1/explorer/query", json={"question": question})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["planner"] == "language_model"
    assert (report["scope"]["start_date"], report["scope"]["end_date"]) == (start, end)


def test_query_uses_real_daily_rows_and_retains_followup_scope(api_db, monkeypatch):
    client, _, _ = api_db
    for module in (explorer_service, explorer_planner):
        monkeypatch.setattr(module, "today_local", lambda: date(2025, 1, 4))
    response = client.post("/api/v1/explorer/query", json={"question": "Compare rainfall at Station A and Station B from 2025-01-01 to 2025-01-03"})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["scope"]["station_codes"] == ["A", "B"]
    assert report["data"]["total_rows"] == 5
    assert [r["value"] for r in report["summary_table"]] == [15, 35]
    assert report["summary_table"][1]["coverage_percent"] == pytest.approx(200 / 3)
    assert all(row['value'] is not None for row in report['data']['rows'])
    assert any(point['value'] is None for point in report['chart_data'])  # Gaps still break chart lines.
    follow = client.post("/api/v1/explorer/query", json={"question": "Show temperature trends for the same period", "context": report["scope"]})
    assert follow.status_code == 200, follow.text
    answer = follow.json()
    assert answer["scope"]["start_date"] == "2025-01-01"
    assert answer["scope"]["station_codes"] == ["A", "B"]
    assert answer["scope"]["variable_codes"] == ["air_temperature"]
    assert answer["chart_data"][0]["value"] == 21


def test_overview_uses_catalog_and_only_supported_station_days(api_db, monkeypatch):
    client, _, _ = api_db
    monkeypatch.setattr(explorer_service, "today_local", lambda: date(2025, 1, 4))
    response = client.get("/api/v1/explorer/overview")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["start_date"] == "2024-12-28"
    assert result["completed_days"] == 7
    summaries = {s["variable_code"]: s for s in result["summaries"]}
    assert summaries["precipitation"]["value"] == 50
    assert summaries["precipitation"]["expected_days"] == 14  # Only supported active A/B, not NoRain or retired.
    assert summaries["soil_moisture"]["expected_days"] == 0
    assert summaries["soil_moisture"]["value"] is None
    assert result["reporting_station_codes"] == ["A", "B"]


def test_records_pagination_and_full_csv_match_scope(api_db):
    client, _, _ = api_db
    response = client.post("/api/v1/explorer/records", json={**SCOPE, "page": 2, "page_size": 2})
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["total_rows"] == 5 and len(page["rows"]) == 2
    assert page["rows"][0]["value"] == 0
    assert page["rows"][1]["value"] == 5
    exported = client.post("/api/v1/explorer/export.csv", json=SCOPE)
    assert exported.status_code == 200
    rows = list(csv.DictReader(StringIO(exported.text.lstrip("\ufeff"))))
    assert len(rows) == 5
    assert all(row['value'] != '' for row in rows)
    assert rows[2]["value"] == "0.0"


def test_independent_export_clips_period_and_labels_partial_aggregation(api_db):
    client, _, _ = api_db
    scope = {**SCOPE, "resolution": "weekly"}
    preview = client.post("/api/v1/explorer/export/preview", json=scope).json()
    assert preview["total_rows"] == 2 and preview["partial_rows"] == 1
    data = client.post("/api/v1/explorer/records", json=scope).json()["rows"]
    assert data[0]["period"] == "2025-01-01" and data[0]["end_date"] == "2025-01-03"
    assert data[1]["value"] == 35 and data[1]["observed_days"] == 2
    assert data[1]["expected_days"] == 3 and data[1]["status"] == "partial"
    only = client.post("/api/v1/explorer/export/preview", json={**SCOPE, "station_codes": ["A"], "variable_codes": ["air_temperature"]}).json()
    assert only["total_rows"] == 1 and only["missing_rows"] == 0


@pytest.mark.parametrize("change", [{"station_codes": ["unknown"]}, {"variable_codes": ["unknown"]},
                                    {"station_codes": []}, {"start_date": "2025-01-04"},
                                    {"start_date": "2020-01-01"}, {"end_date": "2999-01-01"},
                                    {"station_codes": ["A", "a"]}, {"resolution": "hourly"}])
def test_invalid_exports_never_silently_change_selection(api_db, change):
    client, _, _ = api_db
    assert client.post("/api/v1/explorer/export.csv", json={**SCOPE, **change}).status_code in {404, 422}


def test_scatter_pairs_exact_station_day_and_drought_is_not_faked(api_db, monkeypatch):
    from ai_drought_agent.app.config.model_factory import ModelFactory
    def no_model(*args, **kwargs):
        pytest.fail('Explicit ISO dates and selected station must not require model planning')
    monkeypatch.setattr(ModelFactory, 'get', no_model)
    client, _, _ = api_db
    result = client.post("/api/v1/explorer/query", json={"question": "Show the relationship between rainfall and temperature from 2025-01-01 to 2025-01-03", "selected_station": "A"})
    assert result.status_code == 200, result.text
    report = result.json()
    assert report["scope"]["chart_type"] == "scatter"
    assert len(report["variables"]) == 2
    paired = [p for p in report["chart_data"] if p["value"] is not None and p["second_value"] is not None]
    assert len(paired) == 1
    assert client.post("/api/v1/explorer/query", json={"question": "Calculate SPI-3 drought"}).status_code == 422


def test_latest_week_on_monday_ends_at_last_available_completed_day(api_db, monkeypatch):
    client, _, _ = api_db
    monkeypatch.setattr(explorer_service, "today_local", lambda: date(2025, 1, 6))
    result = client.get("/api/v1/explorer/overview").json()
    assert result["completed_days"] == 7
    assert result["end_date"] == "2025-01-03"
    assert result["reporting_station_codes"] == ["A", "B"]


def test_conflicting_daily_totals_and_csv_formula_text(api_db):
    from datetime import UTC, datetime
    from ai_drought_agent.app.database.models import Observation, Station
    client, factory, _ = api_db
    with factory() as session:
        session.add(Observation(station_id=1, variable_id=1, interval_seconds=86400,
                                local_date=date(2025, 1, 1), observed_at=datetime(2025, 1, 1, 20, tzinfo=UTC), value=90))
        session.get(Station, 1).name = '=HYPERLINK("malicious")'
        session.commit()
    data = client.post("/api/v1/explorer/records", json=SCOPE).json()
    assert data['total_rows'] == 4
    assert all(row['value'] is not None for row in data['rows'])
    assert not any(row['station_code'] == 'A' and row['period'] == '2025-01-01' for row in data['rows'])
    exported = client.post("/api/v1/explorer/export.csv", json=SCOPE)
    row = next(row for row in csv.DictReader(StringIO(exported.text.lstrip("\ufeff"))) if row['station_code'] == 'A')
    assert row["station_name"].startswith("'=HYPERLINK")


def test_explicit_average_overrides_sum_without_changing_raw_export(api_db):
    client, _, _ = api_db
    result = client.post("/api/v1/explorer/query", json={"question": "Show average rainfall at Station A from 2025-01-01 to 2025-01-03"}).json()
    assert result["scope"]["statistic"] == "mean"
    assert result["summary_table"][0]["aggregation"] == "mean"
    assert result["summary_table"][0]["value"] == 5
    assert result["data"]["rows"][0]["value"] == 10


def test_unknown_request_can_request_clarification_instead_of_fabricating_scope(api_db, monkeypatch):
    from ai_drought_agent.app.config.model_factory import ModelFactory
    class Clarifier:
        def with_structured_output(self, schema):
            self.schema = schema
            return self
        def invoke(self, messages):
            assert "stations" in messages[0]["content"]
            return self.schema(scope=None, clarification="The requested variable is not in the catalog.")
    def bounded_model(effort, **options):
        assert options == {"timeout": 20, "max_retries": 0, "max_tokens": 2048, "reasoning_effort": "low"}
        return Clarifier()
    monkeypatch.setattr(ModelFactory, "get", bounded_model)
    client, _, _ = api_db
    response = client.post("/api/v1/explorer/query", json={"question": "Show evapotranspiration at Station A"})
    assert response.status_code == 422
    assert "not in the catalog" in response.json()["detail"]


def test_model_planning_timeout_returns_actionable_clarification(api_db, monkeypatch):
    from ai_drought_agent.app.config.model_factory import ModelFactory
    class SlowModel:
        def with_structured_output(self, schema):
            return self
        def invoke(self, messages):
            raise TimeoutError("provider timed out")
    monkeypatch.setattr(ModelFactory, "get", lambda *args, **kwargs: SlowModel())
    client, _, _ = api_db
    response = client.post("/api/v1/explorer/query", json={"question": "Show evapotranspiration at Station A"})
    assert response.status_code == 422
    assert "Interpreting the question timed out" in response.json()["detail"]
