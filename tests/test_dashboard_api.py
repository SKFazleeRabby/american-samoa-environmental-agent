from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from api.dependencies import get_dashboard_service
from api.main import create_app
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Base, Observation, Station, Variable
from ai_drought_agent.app.database.repositories.dashboard_repository import DashboardRepository
from ai_drought_agent.app.services.dashboard_service import DashboardService


PARAMS = {"start_date": "2025-01-01", "end_date": "2025-01-03", "weekly_drought": False}


@pytest.fixture
def api_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = lambda: Session(engine)
    monkeypatch.setattr(database, "session", factory)
    with factory() as session:
        for station_id, code, status in [(1, "A", "active"), (2, "B", "active"), (3, "Retired", "inactive"), (4, "NoRain", "active")]:
            session.add(Station(id=station_id, code=code, name=f"Station {code}", status=status,
                                timezone="Pacific/Pago_Pago", category="weather", latitude=-14.3, longitude=-170.7))
        session.add_all([
            Variable(id=1, code="precipitation", name="Rainfall", unit="mm", aggregation="sum"),
            Variable(id=2, code="air_temperature", name="Air temperature", unit="C", aggregation="mean"),
            Variable(id=3, code="soil_moisture", name="Soil moisture", unit="%", aggregation="mean"),
        ])
        for station, values in [(1, [10, 0, 5]), (2, [20, None, 15]), (3, [999, 999, 999])]:
            for day, value in enumerate(values, 1):
                if value is not None:
                    session.add(Observation(station_id=station, variable_id=1, interval_seconds=86400,
                                            local_date=date(2025, 1, day), observed_at=datetime(2025, 1, day, 12, tzinfo=UTC),
                                            value=value, quality_flag="valid"))
        for station, values in [(1, [30, 30, 20]), (2, [50, 30, 20])]:
            for day, value in enumerate(values, 1):
                session.add(Observation(station_id=station, variable_id=1, interval_seconds=86400,
                                        local_date=date(1991, 1, day), observed_at=datetime(1991, 1, day, 12, tzinfo=UTC), value=value))
        # Fine-cadence sample means must not mix with an alternate cadence at the same station/day.
        for station, interval, hour, value in [(1, 3600, 0, 20), (1, 3600, 1, 22), (1, 7200, 0, 90), (2, 86400, 0, 24)]:
            session.add(Observation(station_id=station, variable_id=2, interval_seconds=interval,
                                    local_date=date(2025, 1, 1), observed_at=datetime(2025, 1, 1, hour, tzinfo=UTC), value=value))
        session.add(Observation(station_id=2, variable_id=2, interval_seconds=86400,
                                local_date=date(2025, 1, 3), observed_at=datetime(2025, 1, 3, tzinfo=UTC),
                                value=999, quality_flag="invalid"))
        session.commit()
    app = create_app()
    service = DashboardService(dashboard=DashboardRepository(factory))
    app.dependency_overrides[get_dashboard_service] = lambda: service
    statements = []
    event.listen(engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
    with TestClient(app) as client:
        yield client, factory, statements
    engine.dispose()


def test_catalog_is_map_ready_and_filters_status(api_db):
    client, _, _ = api_db
    stations = client.get("/api/v1/stations").json()
    assert [s["code"] for s in stations] == ["A", "B", "NoRain"]
    assert stations[0]["latitude"] == -14.3
    retired = client.get("/api/v1/stations", params={"status": "inactive"}).json()
    assert [s["code"] for s in retired] == ["Retired"]
    assert client.get("/api/v1/stations", params={"status": "broken"}).status_code == 422
    assert {v["unit"] for v in client.get("/api/v1/variables").json()} == {"mm", "C", "%"}


def test_area_rainfall_reports_available_station_means_with_coverage(api_db):
    client, _, _ = api_db
    response = client.get("/api/v1/dashboard/rainfall", params=PARAMS)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["metadata"]["station_codes"] == ["A", "B"]
    assert [p["rainfall_mm"] for p in report["points"]] == [15, 0, 10]
    assert [p["cumulative_rainfall_mm"] for p in report["points"]] == [15, 15, 25]
    assert [p["reporting_stations"] for p in report["points"]] == [2, 1, 2]
    assert report["total_rainfall_mm"] == 25 and report["missing_days"] == 0
    assert report['record_coverage_pct'] == pytest.approx(100 * 5 / 6)
    assert report['sampling_completeness_pct'] is None
    assert report['unknown_completeness_days'] == 5
    assert report['status'] == 'partial'
    assert report["points"][0]["historical_mean_mm"] == 40


def test_overview_reports_partial_sensor_coverage_and_actual_units(api_db):
    client, _, _ = api_db
    response = client.get("/api/v1/dashboard/overview", params=PARAMS)
    assert response.status_code == 200, response.text
    metrics = {m["code"]: m for m in response.json()["metrics"]}
    # A's hourly mean is 21; the area mean with B's daily value 24 is 22.5.
    assert metrics["air_temperature"]["value"] == 22.5
    assert metrics["air_temperature"]["status"] == "partial"
    assert metrics["air_temperature"]["observed_days"] == 1
    assert metrics["soil_moisture"]["value"] is None
    assert metrics["soil_moisture"]["unit"] == "%"
    assert metrics["relative_humidity"]["status"] == "unavailable"
    assert metrics["drought_classification"]["value"] is None


def test_partial_rainfall_enters_available_analysis_but_not_confirmed_dry_spells(api_db):
    client, factory, _ = api_db
    before = client.get('/api/v1/dashboard/drought', params=PARAMS).json()
    with factory() as session:
        from sqlalchemy import update
        session.execute(update(Observation).where(Observation.variable_id == 1).values(completeness_pct=100))
        session.add(Observation(station_id=2, variable_id=1, interval_seconds=86400,
            local_date=date(2025, 1, 2), observed_at=datetime(2025, 1, 2, 12, tzinfo=UTC),
            value=4, completeness_pct=50, quality_flag='partial'))
        session.commit()
    report = client.get('/api/v1/dashboard', params=PARAMS).json()
    rain = report['rainfall']
    assert [r['rainfall_mm'] for r in rain['points']] == [15, 2, 10]
    assert rain['total_rainfall_mm'] == 27
    assert rain['record_coverage_pct'] == 100
    assert rain['sampling_completeness_pct'] == pytest.approx(550 / 6)
    assert rain['partial_days'] == 1 and rain['status'] == 'partial'
    b = next(r for r in report['stations']['stations'] if r['station']['code'] == 'B')
    assert b['rainfall_mm'] == 39 and b['observed_days'] == 3 and b['missing_days'] == 0
    assert b['sampling_completeness_pct'] == pytest.approx(250 / 3)
    assert b['status'] == 'partial'
    assert report['drought']['area']['historical_comparison']['observed_rainfall_mm'] == 27
    assert report['drought']['area']['historical_comparison']['record_coverage_pct'] == 100
    assert report['drought']['area']['historical_comparison']['provisional'] is True
    assert report['drought']['area']['dry_spell'] == before['area']['dry_spell']
    week = report['weekly']['weeks'][-1]
    assert week['rainfall_mm'] == 27 and week['below_reference'] is None
    assert week['record_coverage_pct'] == pytest.approx(100 * 6 / 14)
    assert report['overview']['metrics'][0]['sampling_completeness_pct'] == pytest.approx(550 / 6)


def test_no_readings_stay_null_and_measured_zero_stays_visible(api_db):
    client, _, _ = api_db
    empty = client.get('/api/v1/dashboard/rainfall', params={**PARAMS, 'station_codes': 'NoRain'}).json()
    assert empty['total_rainfall_mm'] is None and empty['status'] == 'unavailable'
    assert empty['record_coverage_pct'] == 0 and empty['observed_station_days'] == 0
    zero = client.get('/api/v1/dashboard/rainfall', params={
        'start_date': '2025-01-02', 'end_date': '2025-01-02', 'station_codes': 'A'}).json()
    assert zero['total_rainfall_mm'] == 0 and zero['observed_station_days'] == 1
    assert zero['sampling_completeness_pct'] is None


def test_excluded_active_station_stays_in_explorer_but_not_dashboard_or_ai_repositories(api_db, monkeypatch):
    from ai_drought_agent.app.config.settings import settings
    from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
    from ai_drought_agent.app.database.repositories.analytics_query_repository import AnalyticsQueryRepository
    from ai_drought_agent.app.database.repositories.station_repository import StationRepository
    client, factory, _ = api_db
    monkeypatch.setattr(settings, 'analysis_excluded_stations', 'Gml Smo')
    with factory() as session:
        session.add(Station(id=5,code='Gml Smo',name='Gml Smo',status='active',category='weather',timezone='Pacific/Pago_Pago'))
        session.add(Observation(station_id=5,variable_id=1,interval_seconds=86400,
            local_date=date(2025,1,1),observed_at=datetime(2025,1,1,12,tzinfo=UTC),value=9999))
        session.commit()
    report = client.get('/api/v1/dashboard',params=PARAMS).json()
    assert report['metadata']['station_codes'] == ['A','B']
    assert client.get('/api/v1/dashboard',params={**PARAMS,'station_codes':'Gml Smo'}).status_code == 422
    catalog = client.get('/api/v1/stations').json()
    gml = next(r for r in catalog if r['code']=='Gml Smo')
    assert gml['status']=='active' and gml['analysis_excluded'] is True
    explorer = client.post('/api/v1/explorer/records',json={**{k: v for k, v in PARAMS.items() if k != 'weekly_drought'},'station_codes':['Gml Smo'],
        'variable_codes':['precipitation'],'resolution':'daily'}).json()
    assert explorer['rows'][0]['value'] == 9999
    assert 'Gml Smo' not in [s.code for s in StationRepository(analysis=True).get_all()]
    with pytest.raises(ValueError,match='excluded'):
        ObservationRepository().get_latest('Gml Smo','precipitation')
    assert AnalyticsQueryRepository().aggregate(['Gml Smo'],'precipitation',datetime(2025,1,1),datetime(2025,1,4)) == []
    monkeypatch.setattr(settings,'analysis_excluded_stations','')
    assert 'Gml Smo' in client.get('/api/v1/dashboard',params=PARAMS).json()['metadata']['station_codes']


def test_spi_scales_historical_windows_and_rankings_use_existing_services(api_db):
    client, _, _ = api_db
    response = client.get("/api/v1/dashboard/drought", params=PARAMS)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["ending_month"] == "2024-12"
    assert [s["timescale_months"] for s in report["area"]["spi"]["results"]] == [3, 6, 12]
    assert all(s["spi"] is None for s in report["area"]["spi"]["results"])
    assert [s["station_code"] for s in report["stations"]] == ["A", "B"]
    assert report["comparison"]["station_extremes"]["rainfall_mm"]["station_codes"] == ["A"]
    history = client.get("/api/v1/dashboard/historical-rainfall", params=PARAMS).json()
    assert history["comparison"]["historical_windows"] == 1
    assert history["windows"][0]["rainfall_mm"] == 90
    assert history["windows"][1]["rainfall_mm"] is None
    assert history["comparison"]["percentile"] == 0
    assert history['comparison']['provisional'] is True


def test_combined_endpoint_shares_one_historical_rainfall_query(api_db):
    client, factory, statements = api_db
    with factory() as session:
        session.add(Observation(station_id=2, variable_id=1, interval_seconds=86400,
                                local_date=date(2025, 1, 2), observed_at=datetime(2025, 1, 2, 12, tzinfo=UTC), value=1))
        session.commit()
    statements.clear()
    response = client.get("/api/v1/dashboard", params=PARAMS)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["rainfall"]["total_rainfall_mm"] == 25.5
    assert report["historical"]["comparison"]["percentile"] == 0
    assert any(a["code"] == "low_rainfall_percentile" for a in report["alerts"]["insights"])
    assert len(report["weekly"]["weeks"]) == 8
    assert report["data_status"]["updates"]
    rainfall_queries = [s for s in statements if "observations.interval_seconds =" in s and "observations.local_date BETWEEN" in s]
    assert len(rainfall_queries) == 2  # One strict baseline query and one bounded descriptive query.
    assert sum('observations.observed_at >=' in sql for sql in rainfall_queries) == 2


def test_station_selection_is_active_only_and_case_insensitive(api_db):
    client, _, _ = api_db
    params = {**PARAMS, "station_codes": "a"}
    report = client.get("/api/v1/dashboard/rainfall", params=params).json()
    assert report["total_rainfall_mm"] == 15
    assert report["metadata"]["scope"] == "selected_stations"
    assert client.get("/api/v1/dashboard", params={**PARAMS, "station_codes": "Retired"}).status_code == 422
    assert client.get("/api/v1/dashboard", params={**PARAMS, "station_codes": "missing"}).status_code == 404
    empty = client.get("/api/v1/dashboard/rainfall", params={**PARAMS, "station_codes": "NoRain"}).json()
    assert all(p["rainfall_mm"] is None for p in empty["points"])


def test_invalid_windows_and_thresholds_fail_with_validation_errors(api_db):
    client, _, _ = api_db
    for params in [
        {"days": 0}, {"days": 367}, {"start_date": "2025-01-03"},
        {"start_date": "2025-01-03", "end_date": "2025-01-01"},
        {**PARAMS, "ending_month": "2025-13"}, {**PARAMS, "ending_month": "2025-01"},
        {**PARAMS, "threshold_mm": -1}, {**PARAMS, "threshold_mm": "nan"},
        {**PARAMS, "weekly_reference_mm": "nan"}, {**PARAMS, "weeks": 53},
        {"end_date": "2099-01-01"},
    ]:
        assert client.get("/api/v1/dashboard", params=params).status_code == 422, params


def test_csv_and_weekly_endpoints_use_real_values_and_unknown_days(api_db):
    client, _, _ = api_db
    response = client.get("/api/v1/dashboard/stations.csv", params=PARAMS)
    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]
    assert "A,Station A,15.0,3,0,1" in response.text
    assert "B,Station B,35.0,2,1,0,partial,66.66666666666667,,2" in response.text
    weeks = client.get("/api/v1/dashboard/weekly-rainfall", params={**PARAMS, "weeks": 2}).json()["weeks"]
    assert len(weeks) == 2 and weeks[-1]["end_date"] == "2025-01-03"
    assert all(w["below_reference"] is None for w in weeks)


def test_precipitation_units_are_normalized(api_db):
    client, factory, _ = api_db
    with factory() as session:
        session.get(Variable, 1).unit = "inches"
        session.commit()
    report = client.get("/api/v1/dashboard/rainfall", params={**PARAMS, "station_codes": "A"}).json()
    assert report["unit"] == "mm"
    assert report["total_rainfall_mm"] == pytest.approx(15 * 25.4)


def test_temperature_card_uses_the_actual_database_variable_code(api_db):
    client, factory, _ = api_db
    with factory() as session:
        session.get(Variable, 2).code = "air_temp"
        session.commit()
    report = client.get("/api/v1/dashboard/overview", params=PARAMS).json()
    temperature = next(m for m in report["metrics"] if m["code"] == "air_temperature")
    assert temperature["source_variable_code"] == "air_temp"
    assert temperature["value"] == 22.5


def test_health_readiness_database_failures_and_cors(api_db, monkeypatch):
    import api.main as main
    from sqlalchemy.exc import SQLAlchemyError

    client, _, _ = api_db
    assert client.get("/health").json()["status"] == "ok"
    def fail():
        raise SQLAlchemyError("secret database connection details")
    monkeypatch.setattr(main, "database_ready", fail)
    response = client.get("/ready")
    assert response.status_code == 503 and "secret" not in response.text
    def unavailable():
        raise SQLAlchemyError("secret database connection details")
    client.app.dependency_overrides[get_dashboard_service] = unavailable
    response = client.get("/api/v1/stations")
    assert response.status_code == 503 and "secret" not in response.text
    preflight = client.options("/api/v1/stations", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"
    denied = client.options("/api/v1/stations", headers={"Origin": "https://untrusted.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in denied.headers


def test_openapi_documents_all_dashboard_contracts(api_db):
    client, _, _ = api_db
    spec = client.get("/openapi.json").json()
    assert len(spec["paths"]) == 23
    assert 'text/event-stream' in spec['paths']['/api/v1/chat/stream']['post']['responses']['200']['content']
    assert spec["paths"]["/api/v1/dashboard"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("DashboardOut")


def test_postgres_connections_and_queries_have_bounded_waits(monkeypatch):
    from unittest.mock import Mock
    from ai_drought_agent.app.database import connection
    from ai_drought_agent.app.config.settings import settings

    monkeypatch.setattr(settings, "database_url", "postgresql://fixture:fixture@localhost/fixture")
    monkeypatch.setattr(settings, "database_connect_timeout_seconds", 7)
    monkeypatch.setattr(settings, "query_timeout_seconds", 3)
    engine = Mock()
    factory = Mock(return_value=engine)
    monkeypatch.setattr(connection, "create_engine", factory)
    connection.Database()
    assert factory.call_args.args[0].drivername == "postgresql+psycopg"
    assert factory.call_args.kwargs["connect_args"]["connect_timeout"] == 7
    assert "statement_timeout=3000" in factory.call_args.kwargs["connect_args"]["options"]


def test_weekly_assessment_api_aligns_all_indicators(api_db):
    client, _, _ = api_db
    response = client.get('/api/v1/dashboard', params={'assessment_date': '2025-01-07'})
    assert response.status_code == 200, response.text
    report = response.json()
    metadata = report['metadata']
    assert metadata['assessment_date'] == '2025-01-07'
    assert metadata['start_date'] == '2024-12-31'
    assert metadata['end_date'] == '2025-01-06'
    assert metadata['assessment_cutoff_utc'] == '2025-01-07T12:00:00Z'
    assert metadata['daily_data_cutoff_utc'] == '2025-01-07T11:00:00Z'
    results = report['drought']['area']['spi']['results']
    assert {row['end_date'] for row in results} == {'2025-01-06'}
    comparison = report['historical']['comparison']
    assert comparison['start_date'] == results[0]['start_date'] == '2024-10-07'
    assert comparison['end_date'] == results[0]['end_date']
    assert comparison['percentile'] == results[0]['empirical_percentile']
    assert report['weekly']['weeks'][-1]['assessment_date'] == '2025-01-07'
    for params in ({'assessment_date': '2025-01-06'}, {'assessment_date': '2025-01-07', **PARAMS}):
        assert client.get('/api/v1/dashboard', params=params).status_code == 422


@pytest.mark.parametrize('start,end,assessment', [
    ('2026-11-21', '2026-11-28', '2026-11-24'),
    ('2026-11-19', '2026-11-26', '2026-11-24'),
    ('2026-11-10', '2026-11-26', '2026-11-24'),
    ('2026-11-10', '2026-11-20', '2026-11-17'),
])
def test_selected_range_uses_last_tuesday_for_drought_only(api_db, start, end, assessment):
    client, _, _ = api_db
    report = client.get('/api/v1/dashboard', params={'start_date': start, 'end_date': end}).json()
    assert report['metadata']['assessment_date'] == assessment
    assert (report['metadata']['start_date'], report['metadata']['end_date']) == (start, end)
    cutoff = (date.fromisoformat(assessment) - timedelta(days=1)).isoformat()
    assert {row['end_date'] for row in report['drought']['area']['spi']['results']} == {cutoff}
    assert report['historical']['comparison']['end_date'] == cutoff
    assert report['rainfall']['points'][0]['date'] == start
    assert report['rainfall']['points'][-1]['date'] == end


def test_observations_follow_range_while_drought_stays_on_same_assessment(api_db):
    client, _, _ = api_db
    def load(start):
        response = client.get('/api/v1/dashboard', params={'start_date': start, 'end_date': '2025-01-08'})
        assert response.status_code == 200, response.text
        return response.json()
    first, second = load('2025-01-01'), load('2025-01-02')
    assert first['metadata']['assessment_date'] == second['metadata']['assessment_date'] == '2025-01-07'
    assert first['rainfall']['total_rainfall_mm'] == 25
    assert second['rainfall']['total_rainfall_mm'] == 10
    assert first['drought']['area'] == second['drought']['area']
    assert first['historical']['comparison'] == second['historical']['comparison']


def test_range_without_tuesday_keeps_observations_and_has_no_drought_status(api_db):
    client, _, _ = api_db
    response = client.get('/api/v1/dashboard', params={'start_date': '2025-01-01', 'end_date': '2025-01-03'})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['metadata']['assessment_date'] is None
    assert report['rainfall']['total_rainfall_mm'] == 25
    assert all(row['spi'] is None for row in report['drought']['area']['spi']['results'])
    assert report['historical']['comparison']['percentile'] is None
    assert report['weekly']['weeks'] == []
