"""Database-backed explorer calculations; no HTTP, transport or synthetic data."""
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from math import ceil, fsum, isfinite
from statistics import mean
from zoneinfo import ZoneInfo

from ai_drought_agent.app.database.repositories.explorer_repository import ExplorerRepository
from ai_drought_agent.app.models.explorer import ExplorerScope, ExplorerSelection
from ai_drought_agent.app.services.dashboard_service import DashboardService, UnknownStationError, TIMEZONE, days_between


MAX_RECORDS = 50000


def today_local():
    return datetime.now(ZoneInfo(TIMEZONE)).date()


def aggregation(variable):
    if variable.code == "precipitation":
        return "sum"
    return variable.aggregation if variable.aggregation in {"sum", "min", "max"} else "mean"


def calculate(values, method):
    if not values:
        return None
    value = fsum(values) if method == "sum" else min(values) if method == "min" else max(values) if method == "max" else mean(values)
    return value if isfinite(value) else None


class ExplorerService:
    def __init__(self, catalog=None, repository=None):
        self.catalog = catalog or DashboardService()
        self.repository = repository or ExplorerRepository()

    @cached_property
    def _catalogs(self):
        return self.catalog.stations.get_all(category="all", status="all"), self.catalog.variables.get_all()

    def catalogs(self):
        return self._catalogs

    def resolve(self, selection):
        if selection.end_date >= today_local():
            raise ValueError("Choose completed American Samoa local dates; today and future days are not complete.")
        stations, variables = self.catalogs()
        station_lookup = {s.code.casefold(): s for s in stations}
        variable_lookup = {v.code.casefold(): v for v in variables}
        try:
            selected = [station_lookup[code.strip().casefold()] for code in selection.station_codes]
        except KeyError as exc:
            raise UnknownStationError(f"Unknown station code: {exc.args[0]}") from None
        try:
            measured = [variable_lookup[code.strip().casefold()] for code in selection.variable_codes]
        except KeyError as exc:
            raise ValueError(f"Unknown variable code: {exc.args[0]}") from None
        if len({s.code for s in selected}) != len(selected) or len({v.code for v in measured}) != len(measured):
            raise ValueError("Codes must resolve to unique stations and variables.")
        return selected, measured

    def records(self, selection):
        stations, variables = self.resolve(selection)
        codes, var_codes = [s.code for s in stations], [v.code for v in variables]
        pairs = self.repository.supported_pairs(codes, var_codes)
        count = len(pairs) * ((selection.end_date - selection.start_date).days + 1)
        if count > MAX_RECORDS:
            raise ValueError(f"Selection exceeds {MAX_RECORDS:,} expected daily records. Choose fewer stations, variables, or days.")
        inputs = self.repository.daily_inputs(codes, var_codes, selection.start_date, selection.end_date)
        metadata = {v.code: v for v in variables}
        candidates = defaultdict(list)
        for row in inputs:
            variable = metadata[row["variable_code"]]
            # Accumulations need an actual stored daily total. Summing partial or
            # overlapping fine-cadence precipitation would invent daily rainfall.
            if aggregation(variable) == "sum" and row["interval_seconds"] != 86400:
                continue
            if row["interval_seconds"] < 0:
                continue
            key = row["station_code"], row["variable_code"], row["local_date"]
            candidates[key].append(row)
        daily = []
        for station in stations:
            for variable in variables:
                if (station.code, variable.code) not in pairs:
                    continue
                method = aggregation(variable)
                for day in days_between(selection.start_date, selection.end_date):
                    options = candidates.get((station.code, variable.code, day), [])
                    best = min(options, key=lambda r: (r["interval_seconds"] != 86400, r["interval_seconds"]), default=None)
                    conflict = bool(best and best["interval_seconds"] == 86400 and best["minimum"] != best["maximum"])
                    value = None if not best or conflict else best["minimum"] if best["interval_seconds"] == 86400 else best[{"mean": "mean", "min": "minimum", "max": "maximum", "sum": "total"}[method]]
                    if value is not None and (not isfinite(value) or (variable.code == "precipitation" and value < 0)):
                        value = None
                    completeness = best.get('completeness_pct') if best else 0.
                    partial = bool(best and best.get('has_partial'))
                    daily.append({"period": day, "end_date": day, "station_code": station.code,
                                  "station_name": station.name, "variable_code": variable.code,
                                  "variable_name": variable.name, "value": value, "unit": variable.unit,
                                  "aggregation": method, "status": "conflict" if conflict else "partial" if value is not None and partial else "observed" if value is not None else "missing",
                                  "completeness_pct": completeness,
                                  "observed_days": int(value is not None), "expected_days": 1})
        return daily, stations, variables

    def aggregate_records(self, records, resolution, statistic="metadata"):
        if resolution == "daily":
            return sorted(records, key=lambda r: (r["period"], r["station_code"], r["variable_code"]))
        grouped = defaultdict(list)
        for row in records:
            day = row["period"]
            period = day.replace(day=1) if resolution == "monthly" else day - timedelta(days=day.weekday())
            grouped[period, row["station_code"], row["variable_code"]].append(row)
        result = []
        for (period, _, _), group in grouped.items():
            values = [r["value"] for r in group if r["value"] is not None]
            method = group[0]['aggregation'] if statistic == 'metadata' else statistic
            row = {**group[0], "period": max(period, min(r["period"] for r in group)),
                   "end_date": max(r["end_date"] for r in group), "value": calculate(values, method), "aggregation":method,
                   "observed_days": len(values), "expected_days": len(group),
                   "completeness_pct": mean(r['completeness_pct'] for r in group) if all(r.get('completeness_pct') is not None for r in group) else None,
                   "status": "missing" if not values else "partial" if len(values) != len(group) or any(r['status']=='partial' for r in group) else "observed"}
            result.append(row)
        return sorted(result, key=lambda r: (r["period"], r["station_code"], r["variable_code"]))

    def statistics(self, records, variables, stations=None, statistic="metadata"):
        result = []
        for variable in variables:
            for station in stations or [None]:
                group = [r for r in records if r["variable_code"] == variable.code and (station is None or r["station_code"] == station.code)]
                values = [r["value"] for r in group if r["value"] is not None]
                method = aggregation(variable) if statistic == "metadata" else statistic
                result.append({"station_code": station.code if station else None, "variable_code": variable.code,
                               "variable_name": variable.name, "unit": variable.unit, "aggregation": method,
                               "value": calculate(values, method), "observed_days": len(values), "expected_days": len(group),
                               "coverage_percent": 100 * len(values) / len(group) if group else None,
                               "status": "unsupported" if not group else "unavailable" if not values else "partial" if len(values) != len(group) or any(r['status']=='partial' for r in group) else "ok"})
        return result

    @staticmethod
    def page(records, page=1, page_size=8):
        total = len(records)
        return {"rows": records[(page - 1) * page_size:page * page_size], "total_rows": total,
                "page": page, "page_size": page_size, "total_pages": max(1, ceil(total / page_size))}

    def latest_week(self, stations, variables):
        end = self.repository.latest_completed_date(stations, variables, today_local()) or today_local() - timedelta(days=1)
        return end - timedelta(days=6), end

    def overview(self, start_date=None, end_date=None):
        today = today_local()
        stations, variables = self.catalogs()
        active = [s.code for s in stations if s.status == "active"]
        if (start_date is None) != (end_date is None):
            raise ValueError("Provide both overview dates.")
        start, end = (start_date, end_date) if start_date is not None else self.latest_week(active, [v.code for v in variables])
        records = []
        if start <= end and active and variables:
            # Inventory includes the entire catalog; batch variable sets so large
            # catalogs are not accidentally truncated by a query UI's selection cap.
            for offset in range(0, len(variables), 10):
                selected = ExplorerSelection(start_date=start, end_date=end, station_codes=active,
                                             variable_codes=[v.code for v in variables[offset:offset + 10]])
                batch, _, _ = self.records(selected)
                records.extend(batch)
        observed = defaultdict(set)
        for row in records:
            if row["value"] is not None:
                observed[row["station_code"]].add(row["period"])
        latest = self.repository.latest_measurement(active) if active else None
        if latest is not None and latest.tzinfo is None:
            latest = latest.replace(tzinfo=UTC)
        return {"start_date": start, "end_date": end, "week_end": end,
                "completed_days": max(0, (end - start).days + 1), "timezone": TIMEZONE,
                "generated_at": datetime.now(UTC).isoformat(), "stations": stations, "variables": variables,
                "summaries": self.statistics(records, variables), "reporting_station_codes": sorted(observed),
                "station_observed_days": {code: len(days) for code, days in observed.items()}, "latest_observed_at": latest.isoformat() if latest else None,
                "notices": ["Coverage counts supported station-days, not every possible station-variable combination.",
                            "Totals sum observed station-days across the network, not island-average rainfall; incomplete totals are partial.",
                            "Stored daily values are preferred. Other non-accumulation variables use the finest-cadence sample statistic when no daily summary exists.",
                            "Accumulations require stored daily totals. No missing values are filled with zero."]}

    def report(self, scope: ExplorerScope, planner="catalog_parser"):
        daily, stations, variables = self.records(scope)
        records = self.aggregate_records(daily, scope.resolution, scope.statistic)
        statistics = self.statistics(daily, variables, stations, scope.statistic)
        valid = sum(r["value"] is not None for r in daily)
        missing = len(daily) - valid
        lookup = {(r["period"], r["station_code"], r["variable_code"]): r["value"] for r in records}
        first, second = variables[0], variables[1] if len(variables) > 1 else None
        points = [{"date": r["period"], "station_code": r["station_code"], "station_name": r["station_name"],
                   "variable_code": r['variable_code'],
                   "value": r["value"], "second_value": lookup.get((r["period"], r["station_code"], second.code)) if second and r['variable_code'] == first.code else None}
                  for r in records]
        summary = f"{valid:,} recorded observations across {len(stations)} selected stations and {len(variables)} variables from {scope.start_date} through {scope.end_date}. {missing:,} expected supported records are missing or conflicting."
        if scope.resolution != 'daily':
            summary += (f" Chart and records are grouped into {scope.resolution} periods. "
                        + ("Each average is the arithmetic mean of recorded daily values within that period; missing days are excluded, not counted as zero. " if scope.statistic == 'mean' else "Aggregation is shown on each record. ")
                        + "Station summaries cover the entire selected period. Partial calendar periods end at the selected date.")
        if scope.start_date == date(today_local().year,1,1) and scope.end_date == today_local()-timedelta(days=1):
            summary += f" This is year-to-date through {scope.end_date}; the current calendar month is incomplete."
        complete = [row for row in statistics if row["variable_code"] == first.code and row["status"] == "ok" and row["value"] is not None]
        if len(complete) > 1:
            high, low = max(complete, key=lambda r: r["value"]), min(complete, key=lambda r: r["value"])
            names = {s.code: s.name for s in stations}
            summary += f" Among stations with complete daily coverage, the highest {first.name.lower()} {high['aggregation']} is {high['value']:.2f} {first.unit} at {names[high['station_code']]}; the lowest is {low['value']:.2f} {first.unit} at {names[low['station_code']]}."
        return {"scope": scope, "planner": planner,
                "summary": summary,
                "summary_table": statistics, "detailed_analysis": [
                    "Station totals and statistics use observed values; partial coverage is explicitly labeled. Missing measurements remain unavailable.",
                    "Rainfall totals describe each station. The explorer does not label a sum across stations as island-average rainfall.",
                    "Line and bar charts preserve station identity and missing days. Scatterplots pair variables on the same station and local day; a relationship is not a causal claim.",
                    "Tables and exports include only rows with a recorded value, independently of table pagination. Entirely missing rows are omitted; measured zero and partial readings are retained. Coverage still counts missing days, and charts preserve gaps.",
                    "Daily sensor statistics can use partial fine-cadence samples; day availability does not certify complete intraday coverage.",
                    "Completeness is the stored sampling percentage. Partial rainfall is observed accumulation only, not an estimated full-day total; strict drought calculations exclude partial daily summaries.",
                    "Airport NOAA rainfall uses the maximum reported 24-hour accumulation assigned to its Samoa report date, following the supplied acquisition method.",
                    "Airport relative humidity is derived from METAR temperature/dew point; daily sensor means weight each reporting hour equally. GML SMO uses 2-metre temperature and hourly UTC measurements aggregated to Samoa days. Neither source supplies soil moisture."],
                "data": self.page([row for row in records if row['value'] is not None]),
                "chart_data": points, "stations": stations, "variables": variables}

    def export_records(self, selection):
        rows, _, _ = self.records(selection)
        # Aggregate before omitting unavailable rows so partial-period coverage
        # retains the full requested calendar denominator.
        return [row for row in self.aggregate_records(rows, selection.resolution, selection.statistic) if row['value'] is not None]
