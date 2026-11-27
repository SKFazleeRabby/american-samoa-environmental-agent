import asyncio
import json
from datetime import date, datetime, time, timedelta
from math import isfinite
from statistics import mean
from zoneinfo import ZoneInfo

from fastmcp import Client
from fastmcp.exceptions import ToolError
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field, model_validator

from ai_drought_agent.app.agents.schemas.visualization import PlotlyVisualization, VisualizationAnswer
from ai_drought_agent.app.agents.skills import load_skill
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.semantic_registry import resolve_variable_code
from ai_drought_agent.app.services.visualization_service import VisualizationService
from ai_drought_agent.app.validation.analysis_validator import AnalysisValidator


class VisualizationDataError(ValueError):
    """The requested station observations cannot be plotted."""


class VisualizationPlan(BaseModel):
    station: str
    variables: list[str] = Field(min_length=1, max_length=2)
    goal: str
    last_days: int | None = Field(default=None, gt=0)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if (self.start_date is None) != (self.end_date is None):
            raise ValueError("Supply both calendar dates for an explicit range.")
        if self.start_date and (self.last_days or self.start_date > self.end_date):
            raise ValueError("Use one date range with the start on or before the end.")
        return self


def _observation_day(row: dict, timezone: ZoneInfo) -> date:
    if row.get("local_date"):
        return date.fromisoformat(row["local_date"])
    return datetime.fromisoformat(row["observed_at"]).astimezone(timezone).date()


def _daily_values(rows: list[dict], timezone: ZoneInfo, days: range, aggregation: str) -> dict:
    daily = {}
    for row in rows:
        value = row["value"]
        if str(row["quality_flag"]).casefold() == "invalid" or value is None or not isfinite(value):
            continue
        day = _observation_day(row, timezone)
        if day.toordinal() in days:
            daily.setdefault(day, {}).setdefault(row["interval_seconds"], []).append(value)

    combine = sum if aggregation == "sum" else mean
    return {
        day: mean(cadences[86400]) if 86400 in cadences else combine(cadences[min(cadences)])
        for day, cadences in daily.items()
    }


class VisualizationAgent:
    """Produce a structured chart result for a request about station observations."""

    def __init__(self, client: Client):
        self.client = client

    async def _call(self, name: str, **arguments):
        from ai_drought_agent.app.graph.activity import direct_tool_activity
        call_id = direct_tool_activity(name)
        try:
            result = (await self.client.call_tool(name, arguments)).data
        except BaseException:
            direct_tool_activity(name, "error", call_id)
            raise
        direct_tool_activity(name, "end", call_id)
        return result

    async def ainvoke(self, question: str, history: list[BaseMessage] | None = None) -> VisualizationAnswer:
        async with ModelFactory.async_session():
            return await self._ainvoke(question, history)

    async def _ainvoke(self, question: str, history: list[BaseMessage] | None = None) -> VisualizationAnswer:
        if not question.strip():
            raise VisualizationDataError("Enter a question to visualize.")

        async with self.client:
            _, visualization_skill = load_skill("visualization")
            stations, variables = await asyncio.gather(
                self._call("list_stations", category="all", status="all"),
                self._call("list_variables"),
            )
            model = ModelFactory.get("medium").with_structured_output(VisualizationPlan)
            plan = await model.ainvoke([
                ("system", "Plan a chart of daily observations at one station. Preserve the station "
                 "identifier as requested, including aliases. Choose one variable for a time "
                 "series or two for a relationship chart, in x/y order. Use catalog variable "
                 "codes when available. The goal describes what the chart should communicate. "
                 "Use last_days for relative requests and inclusive start_date/end_date for an "
                 "explicit range. Leave dates unset when the user gives no date range. "
                 f"Variable catalog: {[(v['code'], v['name']) for v in variables]}\n\n{visualization_skill}"),
                *(history or []),
                ("human", question),
            ])
            resolved = await self._call("station_resolver", station_code=plan.station)
            station_index = {s["code"].casefold(): s for s in stations}
            station = station_index.get(plan.station.strip().casefold()) or station_index.get(resolved.casefold())
            if station is None:
                raise VisualizationDataError(f"I couldn’t find station {plan.station}.")

            codes = [resolve_variable_code(code) for code in plan.variables]
            variable_index = {v["code"]: v for v in variables}
            if len(set(codes)) != len(codes) or any(code not in variable_index for code in codes):
                raise VisualizationDataError(
                    f"I couldn’t match the requested variables to the station catalog: {', '.join(plan.variables)}."
                )

            station_code = station["code"]
            timezone = ZoneInfo(station["timezone"])
            if plan.start_date:
                start, end = plan.start_date, plan.end_date + timedelta(days=1)
            elif plan.last_days:
                end = datetime.now(timezone).date()
                start = end - timedelta(days=plan.last_days)
            else:
                latest = await asyncio.gather(*(
                    self._call("get_latest_observation", station_code=station_code, variable_code=code)
                    for code in codes
                ))
                if not all(latest):
                    raise VisualizationDataError(
                        f"No observations were available for {', '.join(plan.variables)} at {station_code}."
                    )
                end = min(_observation_day(row, timezone) for row in latest) + timedelta(days=1)
                start = end - timedelta(days=30)

            # Daily aggregates can be timestamped at the end of the day they represent.
            records = await asyncio.gather(*(
                self._call(
                    "get_observations", station_code=station_code, variable_code=code,
                    start=datetime.combine(start - timedelta(days=1), time.min, timezone).isoformat(),
                    end=datetime.combine(end + timedelta(days=1), time.min, timezone).isoformat(),
                )
                for code in codes
            ))
            days = range(start.toordinal(), end.toordinal())
            series = [
                _daily_values(rows, timezone, days, variable_index[code]["aggregation"])
                for code, rows in zip(codes, records, strict=True)
            ]
            if not all(series):
                raise VisualizationDataError(
                    f"No observations were available for {', '.join(plan.variables)} at {station_code} "
                    f"from {start} through {end - timedelta(days=1)}."
                )

            labels = [f"{variable_index[code]['name']} ({variable_index[code]['unit']})" for code in codes]
            if len(codes) == 1:
                rows = [{"day": day.isoformat(), labels[0]: series[0].get(day)}
                        for day in map(date.fromordinal, days)]
                chart = f"Line chart of {labels[0]} by day. Keep missing days as gaps."
            else:
                matched_days = sorted(series[0].keys() & series[1].keys())
                if not matched_days:
                    raise VisualizationDataError(
                        f"No days had observations for both {', '.join(plan.variables)} at {station_code}."
                    )
                rows = [{"day": day.isoformat(), labels[0]: series[0][day], labels[1]: series[1][day]}
                        for day in matched_days]
                chart = f"Scatter plot with {labels[0]} on x and {labels[1]} on y, paired by local day."

            title = (
                f"{labels[0]} by day at {station_code}" if len(labels) == 1
                else f"{labels[0]} and {labels[1]} at {station_code}"
            )
            x_label, y_label = ("day", labels[0]) if len(codes) == 1 else tuple(labels)
            x, y = [row[x_label] for row in rows], [row[y_label] for row in rows]
            mode = "lines" if len(codes) == 1 else "markers"
            try:
                figure_json = await self._call(
                    "create_visualizations", question=question,
                    goal=f"{plan.goal}. {chart} Station: {plan.station} ({station_code}). "
                         f"Local dates: {start} through {end - timedelta(days=1)}.",
                    columns=["day", *labels], rows=rows,
                )
                figure = json.loads(figure_json)
            except (ToolError, TypeError, ValueError):
                figure = None
            if AnalysisValidator().matches_plot(figure, x=x, y=y, mode=mode):
                visualization = PlotlyVisualization(title=title, figure=figure)
            else:
                kind = "line" if mode == "lines" else "scatter"
                visualization = VisualizationService.render_values(title, kind, x_label, y_label, x, y)
            return VisualizationAnswer(
                station_code=station_code,
                start_date=start,
                end_date=end - timedelta(days=1),
                variables=labels,
                visualizations=[visualization],
            )

    @staticmethod
    def availability_figure(rows: list[dict]) -> PlotlyVisualization:
        """Draw the Explorer's coverage dataset without another database query."""
        import json
        import plotly.graph_objects as go

        load_skill("visualization")
        if not rows:
            raise VisualizationDataError("No coverage records are available to draw.")
        figure = go.Figure()
        groups = {}
        for row in rows:
            groups.setdefault((row["station_code"], row["variable_code"], row["interval_seconds"]), []).append(row)
        for (station, variable, interval), records in groups.items():
            ordered = sorted(records, key=lambda row: row["year"])
            figure.add_bar(
                name=f"{station} / {variable} ({interval}s)", x=[row["year"] for row in ordered],
                y=[row["record_count"] for row in ordered],
            )
        figure.update_layout(
            title="Recorded data availability by station and year", xaxis_title="Year",
            yaxis_title="Usable observation records", barmode="group", template="plotly_white",
        )
        return PlotlyVisualization(title="Data availability by year", figure=json.loads(figure.to_json()))
