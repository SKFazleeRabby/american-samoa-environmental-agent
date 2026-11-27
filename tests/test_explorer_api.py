import csv
from datetime import date
from io import StringIO

import pytest

from test_dashboard_api import api_db
from ai_drought_agent.app.services import explorer_service, explorer_planner


SCOPE = {"start_date": "2025-01-01", "end_date": "2025-01-03", "station_codes": ["A", "B"],
         "variable_codes": ["precipitation"], "resolution": "daily"}


def test_query_uses_real_daily_rows_and_retains_followup_scope(api_db, monkeypatch):
    client, _, _ = api_db
    for module in (explorer_service, explorer_planner):
        monkeypatch.setattr(module, "today_local", lambda: date(2025, 1, 4))
    response = client.post("/api/v1/explorer/query", json={"question": "Compare rainfall at Station A and Station B from 2025-01-01 to 2025-01-03"})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["scope"]["station_codes"] == ["A", "B"]
    assert report["data"]["total_rows"] == 6
    assert [r["value"] for r in report["summary_table"]] == [15, 35]
    assert report["summary_table"][1]["coverage_percent"] == pytest.approx(200 / 3)
    assert report["data"]["rows"][3]["value"] is None  # B, Jan 2; chronological, then station.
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
    assert result["start_date"] == "2024-12-30"
    assert result["completed_days"] == 5
    summaries = {s["variable_code"]: s for s in result["summaries"]}
    assert summaries["precipitation"]["value"] == 50
    assert summaries["precipitation"]["expected_days"] == 10  # Only supported active A/B, not NoRain or retired.
    assert summaries["soil_moisture"]["expected_days"] == 0
    assert summaries["soil_moisture"]["value"] is None
    assert result["reporting_station_codes"] == ["A", "B"]


def test_records_pagination_and_full_csv_match_scope(api_db):
    client, _, _ = api_db
    response = client.post("/api/v1/explorer/records", json={**SCOPE, "page": 2, "page_size": 2})
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["total_rows"] == 6 and len(page["rows"]) == 2
    assert page["rows"][0]["value"] == 0
    assert page["rows"][1]["value"] is None
    exported = client.post("/api/v1/explorer/export.csv", json=SCOPE)
    assert exported.status_code == 200
    rows = list(csv.DictReader(StringIO(exported.text.lstrip("\ufeff"))))
    assert len(rows) == 6
    assert rows[3]["value"] == "" and rows[3]["status"] == "missing"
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
    assert only["total_rows"] == 3 and only["missing_rows"] == 2


@pytest.mark.parametrize("change", [{"station_codes": ["unknown"]}, {"variable_codes": ["unknown"]},
                                    {"station_codes": []}, {"start_date": "2025-01-04"},
                                    {"start_date": "2020-01-01"}, {"end_date": "2999-01-01"},
                                    {"station_codes": ["A", "a"]}, {"resolution": "hourly"}])
def test_invalid_exports_never_silently_change_selection(api_db, change):
    client, _, _ = api_db
    assert client.post("/api/v1/explorer/export.csv", json={**SCOPE, **change}).status_code in {404, 422}


def test_scatter_pairs_exact_station_day_and_drought_is_not_faked(api_db):
    client, _, _ = api_db
    result = client.post("/api/v1/explorer/query", json={"question": "Show the relationship between rainfall and temperature from 2025-01-01 to 2025-01-03", "selected_station": "A"})
    assert result.status_code == 200, result.text
    report = result.json()
    assert report["scope"]["chart_type"] == "scatter"
    assert len(report["variables"]) == 2
    paired = [p for p in report["chart_data"] if p["value"] is not None and p["second_value"] is not None]
    assert len(paired) == 1
    assert client.post("/api/v1/explorer/query", json={"question": "Calculate SPI-3 drought"}).status_code == 422


def test_current_week_on_monday_never_includes_unfinished_day(api_db, monkeypatch):
    client, _, _ = api_db
    monkeypatch.setattr(explorer_service, "today_local", lambda: date(2025, 1, 6))
    result = client.get("/api/v1/explorer/overview").json()
    assert result["completed_days"] == 0
    assert result["reporting_station_codes"] == []
    assert all(s["value"] is None and s["observed_days"] == 0 for s in result["summaries"])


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
    assert data["rows"][0]["status"] == "conflict" and data["rows"][0]["value"] is None
    exported = client.post("/api/v1/explorer/export.csv", json=SCOPE)
    row = next(csv.DictReader(StringIO(exported.text.lstrip("\ufeff"))))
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
    monkeypatch.setattr(ModelFactory, "get", lambda effort: Clarifier())
    client, _, _ = api_db
    response = client.post("/api/v1/explorer/query", json={"question": "Show evapotranspiration at Station A"})
    assert response.status_code == 422
    assert "not in the catalog" in response.json()["detail"]
