from base64 import b64decode
from binascii import Error as Base64Error
from datetime import UTC, date, datetime
from math import isclose, isfinite, isnan
from struct import error as StructError, iter_unpack


PLOTLY_DTYPES = {"i1": "b", "u1": "B", "i2": "h", "u2": "H", "i4": "i", "u4": "I", "f4": "f", "f8": "d"}


class AnalysisValidator:
    def validate_rows(
        self, rows: list[dict], start: str | None = None, end: str | None = None, *,
        station_code: str | None = None, variable_code: str | None = None, unit: str | None = None,
    ) -> dict:
        """Check numeric observations and optional metadata against the requested window."""
        lower = self._bound(start)
        upper = self._bound(end)
        datetime_bounds = [bound for bound in (lower, upper) if isinstance(bound, datetime)]
        if datetime_bounds and any(bound is not None and not isinstance(bound, datetime) for bound in (lower, upper)):
            raise ValueError("Use dates or timestamps consistently for both observation bounds.")
        if lower is not None and upper is not None and (
            lower > upper or (datetime_bounds and lower == upper)
        ):
            raise ValueError("The observation bounds are out of order.")

        errors = set()
        if not rows:
            errors.add("No matching observations")
        for row in rows:
            value = row.get("value")
            if type(value) not in (float, int) or not isfinite(value):
                errors.add("Missing or nonfinite numeric value")
            if str(row.get("quality_flag", "")).casefold() == "invalid":
                errors.add("Invalid observation")
            if station_code is not None and row.get("station_code") != station_code:
                errors.add("Observation station does not match the request")
            if variable_code is not None and row.get("variable_code") != variable_code:
                errors.add("Observation variable does not match the request")
            recorded_unit = row.get("unit")
            if (unit is not None and recorded_unit != unit) or (
                (variable_code is not None or "unit" in row)
                and (not isinstance(recorded_unit, str) or not recorded_unit.strip())
            ):
                errors.add("Observation has missing or unexpected units")
            if lower is not None or upper is not None:
                observed = row.get("observed_at") if datetime_bounds else row.get("local_date") or row.get("observed_at")
                try:
                    point = self._bound(observed)
                    if not datetime_bounds and isinstance(point, datetime):
                        point = point.date()
                    if point is None or (lower is not None and point < lower) or (
                        upper is not None and (point >= upper if datetime_bounds else point > upper)
                    ):
                        errors.add("Observation is outside the requested window")
                except (ValueError, TypeError):
                    errors.add("Observation date or timestamp is invalid")
        return {"valid": not errors, "errors": sorted(errors)}

    @staticmethod
    def _bound(value: str | date | None) -> date | None:
        if isinstance(value, str):
            try:
                return date.fromisoformat(value)
            except ValueError:
                value = datetime.fromisoformat(value)
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value

    @staticmethod
    def validate_drought_metrics(*, spi=None, percentile=None, rainfall_mm=None, dry_days=None, days=None) -> None:
        if spi is not None and not isfinite(spi):
            raise ValueError("SPI must be finite.")
        if percentile is not None and not 0 <= percentile <= 100:
            raise ValueError("Rainfall percentile must be between 0 and 100.")
        if rainfall_mm is not None and (not isfinite(rainfall_mm) or rainfall_mm < 0):
            raise ValueError("Rainfall must be finite and nonnegative.")
        if dry_days is not None and (dry_days < 0 or (days is not None and dry_days > days)):
            raise ValueError("A dry run cannot exceed its observation coverage.")

    def matches_plot(self, figure: object, *, x: list, y: list, mode: str) -> bool:
        if not self.has_plot_data(figure):
            return False
        traces = figure["data"]
        if len(traces) != 1:
            return False
        trace = traces[0]
        return (
            trace.get("type") in {"scatter", "scattergl"}
            and mode in str(trace.get("mode", "")).split("+")
            and (mode != "lines" or trace.get("connectgaps") is not True)
            and self._matches_axis(trace.get("x"), x)
            and self._matches_axis(trace.get("y"), y)
        )

    @staticmethod
    def has_plot_data(figure: object) -> bool:
        return (
            isinstance(figure, dict) and isinstance(figure.get("layout"), dict)
            and isinstance(figure.get("data"), list) and bool(figure["data"])
            and all(isinstance(trace, dict) and bool(trace) for trace in figure["data"])
        )

    @staticmethod
    def _matches_axis(axis, expected: list) -> bool:
        if isinstance(axis, dict):
            try:
                code = PLOTLY_DTYPES[axis["dtype"]]
                axis = [value for value, in iter_unpack("<" + code, b64decode(axis["bdata"], validate=True))]
            except (KeyError, Base64Error, StructError, TypeError, ValueError):
                return False
        if not isinstance(axis, list) or len(axis) != len(expected):
            return False
        for actual, value in zip(axis, expected, strict=True):
            if value is None and (actual is None or isinstance(actual, float) and isnan(actual)):
                continue
            if type(actual) in (int, float) and type(value) in (int, float):
                if not isclose(actual, value, rel_tol=1e-7, abs_tol=1e-9):
                    return False
            elif actual != value:
                return False
        return True
