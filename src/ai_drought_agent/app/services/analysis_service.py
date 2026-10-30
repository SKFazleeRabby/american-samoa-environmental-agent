import pandas as pd
from ai_drought_agent.app.config.semantic_registry import resolve_variable_code
from ai_drought_agent.app.database.repositories.analytics_query_repository import AnalyticsQueryRepository
from datetime import datetime
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
from ai_drought_agent.app.database.repositories.variable_repository import VariableRepository
from ai_drought_agent.app.models.analysis import AnalysisResult


class AnalysisService:
    def __init__(self):
        self.observations = ObservationRepository()
        self.variables = VariableRepository()
        self.analytics = AnalyticsQueryRepository()

    def analytical_query(self, station_codes: list[str], variable_code: str,
                         start: datetime, end: datetime, daily: bool = False) -> list[dict]:
        """Generic ORM path for questions without a dedicated service method."""
        variable_code = resolve_variable_code(variable_code)
        variable = self.variables.get_by_code(variable_code)
        if variable is None:
            raise ValueError(f"Unknown variable: {variable_code}")
        if daily:
            return self.analytics.daily_series(station_codes, variable_code, start, end)
        aggregation = (variable.aggregation or "mean").lower()
        return self.analytics.aggregate(station_codes, variable_code, start, end, aggregation)

    def variable_summary(self, station_code: str, variable_code: str, start: datetime, end: datetime) -> AnalysisResult:
        variable_code = resolve_variable_code(variable_code)
        rows = self.observations.get_series(station_code, variable_code, start, end)

        if not rows:
            return AnalysisResult(warnings=[f"No {variable_code} observations were found for {station_code}."])

        variable = self.variables.get_by_code(variable_code)

        aggregation =(variable.aggregation or "mean").lower() if variable else "mean"

        df = pd.DataFrame(rows)
        df["observed_at"] = pd.to_datetime(df["observed_at"])
        df["value"] = pd.to_numeric(df["value"], errors="coerce")

        daily = df[["observed_at", "value"]].sort_values("observed_at").reset_index(drop=True)

        valid_values = daily["value"].dropna()

        if valid_values.empty:
            return AnalysisResult(warnings=[f"No valid {variable_code} values were found for {station_code} during the selected period."])

        if aggregation == "sum":
            metric_value = float(valid_values.sum())
            metric_name = f"{variable_code}_total"
        else:
            metric_value = float(valid_values.mean())
            metric_name = f"{variable_code}_mean"

        unit = (
            variable.unit
            if variable and variable.unit
            else str(df["unit"].iloc[0])
            if "unit" in df.columns
            else ""
        )

        daily["observed_at"] = daily["observed_at"].dt.strftime("%Y-%m-%dT%H:%M:%S")
        daily["value"] = daily["value"].apply(lambda x: float(x) if pd.notna(x) else None)
        daily_rows = daily.to_dict(orient="records")

        return AnalysisResult(
            findings=[
                f"{station_code} "
                f"{metric_name.replace('_', ' ')} was "
                f"{metric_value:.2f} {unit} "
                f"during the selected period."
            ],
            metrics={
                metric_name: metric_value,
                "unit": unit,
            },
            table_rows=daily_rows,
            visualization_rows=daily_rows,
            provenance=[
                {
                    "source_type": "database",
                    "table": "observations",
                    "station_code": station_code,
                    "variable_code": variable_code,
                }
            ],
        )
