from calendar import monthrange
from collections.abc import Iterator
from datetime import date, timedelta
from math import fsum, isfinite, isnan, nextafter
from statistics import mean

from scipy.stats import gamma, norm
from ai_drought_agent.app.services.reporting_calendar import rolling_start

from ai_drought_agent.app.validation.analysis_validator import AnalysisValidator


BASELINE_START_YEAR = 1991
BASELINE_END_YEAR = 2020
SPI_TIMESCALES = (3, 6, 12)
MIN_SPI_WINDOWS = 30

USDM_THRESHOLDS = (
    (-2.0, "D4", "Exceptional Drought"),
    (-1.6, "D3", "Extreme Drought"),
    (-1.3, "D2", "Severe Drought"),
    (-0.8, "D1", "Moderate Drought"),
    (-0.5, "D0", "Abnormally Dry"),
)

RAIN_UNITS_TO_MM = {
    "mm": 1.0, "millimeter": 1.0, "millimeters": 1.0,
    "millimetre": 1.0, "millimetres": 1.0,
    "in": 25.4, "in.": 25.4, "inch": 25.4, "inches": 25.4,
    "cm": 10.0,
}


def _days(start: date, end: date) -> Iterator[date]:
    return (start + timedelta(days=i) for i in range((end - start).days + 1))


def _month_start(ending_month: date, months: int) -> date:
    year, month = divmod(ending_month.year * 12 + ending_month.month - months, 12)
    return date(year, month + 1, 1)


def _month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


class DroughtService:
    def __init__(self, *, available_data=False):
        self.available_data = available_data

    def window_stats(self, daily_mm, start, end):
        values = [daily_mm[day] for day in _days(start, end) if day in daily_mm]
        expected = (end - start).days + 1
        return dict(observed_days=len(values), expected_days=expected,
            day_coverage_pct=100 * len(values) / expected,
            analysis_mean_mm_per_day=mean(values) if values else None)

    def analysis_total(self, daily_mm, start, end):
        if not self.available_data:
            return self._rainfall_total(daily_mm, start, end)
        values = [daily_mm[day] for day in _days(start, end) if day in daily_mm]
        return (fsum(values) if values else None), (end-start).days + 1 - len(values)

    def percent_of_normal(self, observed: float, normal: float) -> float | None:
        return None if normal == 0 else (observed / normal) * 100.0

    def percentile(self, historical_values: list[float], current_value: float) -> float:
        """Return the weak percentile rank, including observations tied with the score."""
        if not historical_values or isnan(current_value) or any(map(isnan, historical_values)):
            return float("nan")

        at_or_below = sum(value <= current_value for value in historical_values)
        return (at_or_below / len(historical_values)) * 100.0

    def longest_dry_run(self, daily_precip_mm: list[float], threshold_mm: float = 1.0) -> int:
        longest = 0
        current = 0
        for value in daily_precip_mm:
            current = current + 1 if value < threshold_mm else 0
            longest = max(longest, current)
        return longest

    def daily_rainfall(self, rows: list[dict]) -> dict[date, float]:
        """Normalize stored daily observations and omit days with conflicting totals."""
        totals = {}
        conflicting_days = set()
        for row in rows:
            day, value = row["local_date"], row["value"]
            if value is None or not isfinite(value) or value < 0:
                continue
            factor = RAIN_UNITS_TO_MM.get(row["unit"].strip().lower())
            if factor is None:
                raise ValueError(f"Unsupported precipitation unit: {row['unit']}")
            millimeters = value * factor
            if not isfinite(millimeters):
                continue
            if totals.setdefault(day, millimeters) != millimeters:
                conflicting_days.add(day)

        return {day: value for day, value in totals.items() if day not in conflicting_days}

    def rainfall_by_station(self, rows: list[dict], station_codes: list[str]) -> dict[str, dict[date, float]]:
        rows_by_station = {code: [] for code in station_codes}
        for row in rows:
            rows_by_station[row["station_code"]].append(row)
        return {code: self.daily_rainfall(group) for code, group in rows_by_station.items()}

    def average_daily_rainfall(self, daily_by_station: dict[str, dict[date, float]]) -> dict[date, float]:
        """Give each station equal weight on days with complete coverage for the group."""
        if self.available_data:
            days = set().union(*(series.keys() for series in daily_by_station.values()))
            return {day: mean(series[day] for series in daily_by_station.values() if day in series) for day in days}
        series_by_station = daily_by_station.values()
        shortest = min(series_by_station, key=len, default={})
        return {
            day: mean(series[day] for series in series_by_station)
            for day in shortest
            if all(day in series for series in series_by_station)
        }

    def compare_station_reports(self, reports: list[dict]) -> dict:
        """Compare like-for-like station reports from a single area assessment."""
        rows = []
        for report in reports:
            dry_spell = report["dry_spell"]
            comparison = report["historical_comparison"]
            row = {
                "station_code": report["station_code"],
                "rainfall_mm": comparison["observed_rainfall_mm"],
                "percent_of_normal": comparison["percent_of_normal"],
                "rainfall_percentile": comparison["percentile"],
                "historical_windows": comparison["historical_windows"],
                "longest_confirmed_dry_spell_days": dry_spell["longest_confirmed_run_days"],
                "missing_days": dry_spell["missing_days"],
            }
            for spi in report["spi"]["results"]:
                scale = spi["timescale_months"]
                row[f"spi_{scale}"] = spi["spi"]
                row[f"spi_{scale}_status"] = spi["status"]
            rows.append(row)

        metrics = {"rainfall_mm": min, "rainfall_percentile": min, "longest_confirmed_dry_spell_days": max}
        metrics.update({f"spi_{scale}": min for scale in SPI_TIMESCALES})
        leaders = {}
        for key, select_extreme in metrics.items():
            eligible = [
                row for row in rows
                if row[key] is not None and (key != "longest_confirmed_dry_spell_days" or row["missing_days"] == 0)
            ]
            if eligible:
                value = select_extreme(row[key] for row in eligible)
                leaders[key] = {"value": value, "station_codes": [
                    row["station_code"] for row in eligible if row[key] == value
                ]}
        return {"rows": rows, "station_extremes": leaders}

    def longest_dry_spell(
        self, daily_mm: dict[date, float], start: date, end: date, threshold_mm: float = 1.0,
    ) -> dict:
        if not isfinite(threshold_mm) or threshold_mm <= 0:
            raise ValueError("threshold_mm must be finite and positive.")
        run = longest = observed_days = 0
        spell_end = None
        for day in _days(start, end):
            value = daily_mm.get(day)
            if value is not None:
                observed_days += 1
            run = run + 1 if value is not None and value < threshold_mm else 0
            if run > longest:
                longest, spell_end = run, day

        missing_days = (end - start).days + 1 - observed_days
        AnalysisValidator.validate_drought_metrics(dry_days=longest, days=observed_days)
        return {
            "start_date": start,
            "end_date": end,
            "threshold_mm": threshold_mm,
            "observed_days": observed_days,
            "missing_days": missing_days,
            "longest_confirmed_run_days": longest if observed_days else None,
            "spell_start_date": spell_end - timedelta(days=longest - 1) if spell_end else None,
            "spell_end_date": spell_end,
        }

    def historical_comparison(self, daily_mm: dict[date, float], start: date, end: date, *, lookback_months=None) -> dict:
        windows = self.historical_rainfall_windows(daily_mm, start, end, lookback_months=lookback_months)
        calendar_months = start.day == 1 and end == _month_end(end.year, end.month)
        observed, missing_days = self.analysis_total(daily_mm, start, end)
        totals = [window["rainfall_mm"] for window in windows if window["rainfall_mm"] is not None]

        stats = self.window_stats(daily_mm, start, end)
        scores = [w['analysis_mean_mm_per_day'] for w in windows if w.get('analysis_mean_mm_per_day') is not None] if self.available_data else totals
        score = stats['analysis_mean_mm_per_day'] if self.available_data else observed
        normal = mean(totals) if totals else None
        normal_score = mean(scores) if scores else None
        percentile = self.percentile(scores, score) if score is not None and scores else None
        AnalysisValidator.validate_drought_metrics(rainfall_mm=observed, percentile=percentile)
        return {
            "start_date": start,
            "end_date": end,
            "baseline_start_year": BASELINE_START_YEAR,
            "baseline_end_year": BASELINE_END_YEAR,
            "window_matching": "rolling_calendar_months" if lookback_months else "calendar_months" if calendar_months else "same_end_date_and_duration",
            "historical_windows": len(totals),
            "missing_days": missing_days,
            "observed_rainfall_mm": observed,
            "historical_mean_mm": normal,
            "percent_of_normal": (
                self.percent_of_normal(score, normal_score) if score is not None and normal_score is not None else None
            ),
            "percentile": percentile,
            **(dict(**stats, comparison_basis='mean_available_daily_rainfall',
                historical_mean_mm_per_day=normal_score, provisional=True, status='provisional',
                baseline_year_coverage_pct=100 * len(scores) / (BASELINE_END_YEAR-BASELINE_START_YEAR+1),
                baseline_mean_day_coverage_pct=mean(w['day_coverage_pct'] for w in windows if w['rainfall_mm'] is not None) if scores else 0.,
                note='Available-day means are compared to available matched historical means; partial samples and changing station membership can bias results.') if self.available_data else {}),
        }

    def historical_rainfall_windows(self, daily_mm: dict[date, float], start: date, end: date, *, lookback_months=None) -> list[dict]:
        """Expose the same matched baseline windows used by historical_comparison for charts."""
        duration = end - start
        calendar_months = start.day == 1 and end == _month_end(end.year, end.month)
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        windows = []
        for year in range(BASELINE_START_YEAR, BASELINE_END_YEAR + 1):
            if lookback_months:
                historical_end = end.replace(year=year, day=min(end.day, monthrange(year, end.month)[1]))
                historical_start = rolling_start(historical_end, lookback_months)
            elif calendar_months:
                historical_end = _month_end(year, end.month)
                historical_start = _month_start(historical_end, months)
            else:
                if end.day > monthrange(year, end.month)[1]:
                    continue
                historical_end = end.replace(year=year)
                historical_start = historical_end - duration
            total, missing = self.analysis_total(daily_mm, historical_start, historical_end)
            windows.append({"year": year, "start_date": historical_start, "end_date": historical_end,
                            "rainfall_mm": total, "missing_days": missing,
                            **(self.window_stats(daily_mm, historical_start, historical_end) if self.available_data else {})})
        return windows

    def spi_report(self, daily_mm: dict[date, float], ending_month: date, *, through_date=None, timescales=SPI_TIMESCALES) -> dict:
        end = through_date or _month_end(ending_month.year, ending_month.month)
        results = []
        for months in timescales:
            start = rolling_start(end, months) if through_date else _month_start(end, months)
            observed, missing_days = self.analysis_total(daily_mm, start, end)
            AnalysisValidator.validate_drought_metrics(rainfall_mm=observed)
            historical = []
            historical_coverage = []
            for window in self.historical_rainfall_windows(daily_mm, start, end,
                    lookback_months=months if through_date else None):
                total = window['rainfall_mm']
                if total is not None:
                    stats = self.window_stats(daily_mm, window['start_date'], window['end_date'])
                    historical.append(stats['analysis_mean_mm_per_day'] if self.available_data else total)
                    historical_coverage.append(stats['day_coverage_pct'])
            current = self.window_stats(daily_mm, start, end)['analysis_mean_mm_per_day'] if self.available_data else observed
            percentile = self.percentile(historical, current) if historical and current is not None else None

            result = {
                "timescale_months": months,
                "empirical_percentile": percentile,
                "percentile_usdm_category": self.percentile_category(percentile),
                "start_date": start,
                "end_date": end,
                "rainfall_mm": observed,
                "missing_days": missing_days,
                "historical_windows": len(historical),
                "status": "ok",
                "spi": None,
                "spi_usdm_category": None,
                "spi_usdm_description": None,
                **(dict(**self.window_stats(daily_mm, start, end), provisional=True,
                    comparison_basis='mean_available_daily_rainfall',
                    baseline_year_coverage_pct=100 * len(historical) / (BASELINE_END_YEAR-BASELINE_START_YEAR+1),
                    baseline_mean_day_coverage_pct=mean(historical_coverage) if historical_coverage else 0.) if self.available_data else {}),
            }
            if observed is None:
                result["status"] = "incomplete_rainfall_data"
            elif len(historical) < (2 if self.available_data else MIN_SPI_WINDOWS):
                result["status"] = "insufficient_history"
            else:
                current = self.window_stats(daily_mm, start, end)['analysis_mean_mm_per_day'] if self.available_data else observed
                spi = self._gamma_spi(current, historical)
                if spi is None:
                    result["status"] = "gamma_fit_unavailable"
                else:
                    AnalysisValidator.validate_drought_metrics(spi=spi)
                    category, description = self._spi_category(spi)
                    result.update(spi=spi, spi_usdm_category=category, spi_usdm_description=description)
                    if self.available_data:
                        result['status'] = 'provisional'
            results.append(result)

        return {
            "baseline_start_year": BASELINE_START_YEAR,
            "baseline_end_year": BASELINE_END_YEAR,
            "minimum_historical_windows": 2 if self.available_data else MIN_SPI_WINDOWS,
            "recommended_historical_windows": MIN_SPI_WINDOWS,
            "method": 'available_daily_means' if self.available_data else 'complete_window_totals',
            "note": 'Available-data SPI is provisional, not a standard complete-record SPI. At least two distinct positive historical samples are needed for a gamma fit; 30 reference years remain recommended.' if self.available_data else '',
            "distribution": "two_parameter_gamma_with_zero_adjustment",
            "results": results,
        }

    @staticmethod
    def percentile_category(value):
        if value is None:
            return None
        for cutoff, category in ((2, "D4"), (5, "D3"), (10, "D2"), (20, "D1"), (30, "D0")):
            if value <= cutoff:
                return category
        return "None"

    @staticmethod
    def _rainfall_total(daily_mm: dict[date, float], start: date, end: date) -> tuple[float | None, int]:
        values = [daily_mm[day] for day in _days(start, end) if day in daily_mm]
        missing_days = (end - start).days + 1 - len(values)
        return (None if missing_days else fsum(values)), missing_days

    @staticmethod
    def _gamma_spi(observed: float, historical: list[float]) -> float | None:
        positive = [total for total in historical if total > 0]
        if len(set(positive)) < 2:
            return None
        zero_probability = (len(historical) - len(positive)) / len(historical)
        try:
            shape, _, scale = gamma.fit(positive, floc=0)
        except (ValueError, RuntimeError):
            return None
        if not all(isfinite(parameter) and parameter > 0 for parameter in (shape, scale)):
            return None
        probability = zero_probability + (1 - zero_probability) * gamma.cdf(observed, shape, scale=scale)
        survival = (1 - zero_probability) * gamma.sf(observed, shape, scale=scale)
        if not isfinite(probability) or not isfinite(survival):
            return None
        # Evaluate the smaller tail directly to avoid cancellation near one.
        if probability <= 0.5:
            return float(norm.ppf(max(probability, nextafter(0.0, 1.0))))
        return float(norm.isf(max(survival, nextafter(0.0, 1.0))))

    @staticmethod
    def _spi_category(spi: float) -> tuple[str, str]:
        for cutoff, category, description in USDM_THRESHOLDS:
            if spi <= cutoff:
                return category, description
        return "None", "Normal or wet conditions"
