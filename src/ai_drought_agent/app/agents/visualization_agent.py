import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta
from math import isfinite
from statistics import mean
import re
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from fastmcp import Client
from fastmcp.exceptions import ToolError
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field, ValidationError, model_validator

from ai_drought_agent.app.agents.schemas.visualization import PlotlyVisualization, VisualizationAnswer
from ai_drought_agent.app.agents.skills import load_skill
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.semantic_registry import resolve_variable_code
from ai_drought_agent.app.services.visualization_service import VisualizationService
from ai_drought_agent.app.services.explorer_dates import named_month_period
from ai_drought_agent.app.services.availability_metrics import (
    availability_metric, metric_value, empty_value, metric_label, metric_notice,
)
from ai_drought_agent.app.validation.analysis_validator import AnalysisValidator
from ai_drought_agent.app.services.chat_availability_service import (
    availability_detail, availability_chart_kind, availability_year_bounds,
    named_station_codes, resolve_availability_scope,
)


class VisualizationDataError(ValueError):
    """The requested station observations cannot be plotted."""


class VisualizationPlan(BaseModel):
    station: str = Field(description='A real catalog station or user-provided alias; never a chart title or generated slug.')
    variables: list[str] = Field(min_length=1, max_length=2)
    goal: str
    last_days: int | None = Field(default=None, gt=0, le=366)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if (self.start_date is None) != (self.end_date is None):
            raise ValueError("Supply both calendar dates for an explicit range.")
        if self.start_date and (self.last_days or self.start_date > self.end_date):
            raise ValueError("Use one date range with the start on or before the end.")
        if self.start_date and (self.end_date - self.start_date).days >= 366:
            raise ValueError('Choose at most 366 days for a station measurement chart.')
        return self


def _observation_day(row: dict, timezone: ZoneInfo) -> date:
    if row.get("local_date"):
        value = row['local_date']
        return value.date() if isinstance(value, datetime) else value if isinstance(value, date) else date.fromisoformat(value)
    value = row['observed_at']
    point = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return (point if point.tzinfo else point.replace(tzinfo=UTC)).astimezone(timezone).date()


def _daily_values(rows: list[dict], timezone: ZoneInfo, days: range, aggregation: str) -> dict:
    daily = {}
    for row in rows:
        value = row["value"]
        if str(row["quality_flag"]).casefold() in {'invalid', 'missing'} or type(value) not in (int, float) or not isfinite(value):
            continue
        day = _observation_day(row, timezone)
        if day.toordinal() in days:
            daily.setdefault(day, {}).setdefault(row["interval_seconds"], []).append(value)

    combine = sum if aggregation == "sum" else mean
    return {
        day: cadences[86400][0] if 86400 in cadences else combine(cadences[min(cadences)])
        for day, cadences in daily.items()
        if 86400 not in cadences or len(set(cadences[86400])) == 1
    }


def requested_measurement_period(question, today):
    """Honor explicit calendar periods even when the model leaves dates unset."""
    text = question.casefold()
    dates = re.findall(r'\b\d{4}-\d{2}-\d{2}\b', text)
    if dates:
        if len(dates) == 2:
            start, end = map(date.fromisoformat, dates)
        elif len(dates) == 1 and not re.search(r'\bfrom\b|\bsince\b|\buntil\b|\bbefore\b|\bafter\b', text):
            start = end = date.fromisoformat(dates[0])
        else:
            raise VisualizationDataError('Provide both start and end dates for a measurement-chart range.')
        if start > end or (end - start).days >= 366:
            raise VisualizationDataError('Measurement charts need an ordered range of at most 366 days.')
        return start, end
    month = named_month_period(text, today, today - timedelta(days=1))
    if month is not None:
        if month[0] > month[1] or (month[1] - month[0]).days >= 366:
            raise VisualizationDataError('Measurement charts need an ordered range of at most 366 days.')
        return month
    days = re.search(r'\b(?:last|past|previous)\s+(\d+)\s+days?\b', text)
    if days:
        count = int(days[1])
        if not 1 <= count <= 366:
            raise VisualizationDataError('Choose between 1 and 366 days for a measurement chart.')
        return today - timedelta(days=count), today - timedelta(days=1)
    return None


def measurement_chart_kind(question, variable_count):
    text = question.casefold()
    if re.search(r'\bpie\b|donut|violin|radar|candlestick|bubble|\b3d\b|contour', text):
        raise VisualizationDataError('Use a line, area, bar, histogram, box plot or scatterplot for station measurements.')
    kind = ('box' if re.search(r'box\s*(?:plot|chart)', text) else
            'histogram' if re.search(r'histogram|distribution', text) else
            'bar' if re.search(r'\bbar(?:\s*(?:plot|chart))?\b|\bcolumn\b', text) else
            'area' if re.search(r'\barea\b', text) else
            'scatter' if re.search(r'scatter|\bpoints?\b', text) else
            'line' if re.search(r'\bline\b|time\s*series', text) else None)
    if variable_count == 2:
        if kind not in (None, 'scatter'):
            raise VisualizationDataError('Two-variable relationship charts use a scatterplot. Request one variable for a time series or distribution.')
        return 'scatter'
    return kind or 'line'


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
        from ai_drought_agent.app.services.chat_evidence import capture_tool_evidence
        capture_tool_evidence(name, arguments, result, call_id)
        return result

    async def ainvoke(self, question: str, history: list[BaseMessage] | None = None) -> VisualizationAnswer:
        async with ModelFactory.async_session():
            try:
                return await self._ainvoke(question, history)
            except ToolError as exc:
                raise VisualizationDataError('A visualization data tool failed. No chart was produced; check the MCP server logs.') from exc

    async def _ainvoke(self, question: str, history: list[BaseMessage] | None = None) -> VisualizationAnswer:
        if not question.strip():
            raise VisualizationDataError("Enter a question to visualize.")

        async with self.client:
            _, visualization_skill = load_skill("visualization")
            if availability_detail(question) == 'yearly':
                return await self._availability_chart(question)
            if re.search(r'\bheatmap\b', question, flags=re.I):
                raise VisualizationDataError('Heatmaps currently support yearly data availability. Specify that scope, or request a station time series/scatterplot.')
            stations, variables = await asyncio.gather(
                self._call("list_stations", category="all", status="all"),
                self._call("list_variables"),
            )
            if not stations or not variables:
                raise VisualizationDataError('The station or variable catalog is empty; a chart cannot be planned.')
            named = named_station_codes(question, [SimpleNamespace(**station) for station in stations])
            if len(named) > 1:
                raise VisualizationDataError('This measurement-chart path supports one station. Use the analytical comparison workflow for multiple stations.')
            model = ModelFactory.get("medium").with_structured_output(VisualizationPlan)
            try:
                plan = await model.ainvoke([
                ("system", "Plan a chart of daily observations at one station. Preserve the station "
                 "identifier as requested, including aliases. Choose one variable for a time "
                 "series or two for a relationship chart, in x/y order. Use catalog variable "
                 "codes when available. The goal describes what the chart should communicate. "
                 "Use last_days for relative requests and inclusive start_date/end_date for an "
                 "explicit range. Leave dates unset when the user gives no date range. "
                 f"Today in American Samoa is {datetime.now(ZoneInfo('Pacific/Pago_Pago')).date()}. "
                 f"Station catalog: {[(s['code'], s['name']) for s in stations]}. "
                 f"Variable catalog: {[(v['code'], v['name']) for v in variables]}\n\n{visualization_skill}"),
                *(history or []),
                ("human", question),
                ])
            except ValidationError as exc:
                raise VisualizationDataError('The chart selection could not be validated. Specify a catalog station, variable, and period.') from exc
            if not isinstance(plan, VisualizationPlan):
                raise VisualizationDataError('The chart planner did not return a validated station selection.')
            station_index = {s["code"].casefold(): s for s in stations}
            context = ' '.join([question, *(message.text for message in (history or []))]).casefold()
            context_codes = named or named_station_codes(context, [SimpleNamespace(**s) for s in stations])
            if not named and not context_codes and plan.station.strip().casefold() not in context:
                raise VisualizationDataError('Specify a station for the measurement chart; no catalog station was identified in the request or history.')
            station = station_index.get(named[0].casefold()) if named else (
                station_index.get(plan.station.strip().casefold()) if plan.station in context_codes else None)
            if station is None:
                if plan.station.strip().casefold() not in context:
                    raise VisualizationDataError('The chart planner did not identify a station from your request or history. Please specify a catalog station.')
                resolved = await self._call('station_resolver', station_code=plan.station)
                station = station_index.get(resolved.casefold())
            if station is None:
                raise VisualizationDataError(f"I couldn’t find station {plan.station}.")

            kind = measurement_chart_kind(question, len(plan.variables))
            codes = [resolve_variable_code(code) for code in plan.variables]
            variable_index = {v["code"]: v for v in variables}
            if len(set(codes)) != len(codes) or any(code not in variable_index for code in codes):
                raise VisualizationDataError(
                    f"I couldn’t match the requested variables to the station catalog: {', '.join(plan.variables)}."
                )

            station_code = station["code"]
            timezone = ZoneInfo(station["timezone"])
            requested_period = requested_measurement_period(question, datetime.now(timezone).date())
            if requested_period:
                start, last = requested_period
                end = last + timedelta(days=1)
            elif plan.start_date:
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
                chart = f"{kind} chart of {labels[0]}. Preserve data values and missing days."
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
            mode = "lines" if kind == 'line' else "markers"
            if kind in {'histogram', 'box'}:
                title = f"Distribution of {labels[0]} at {station_code}"
                y = [value for value in y if value is not None]
                x = [station_code] * len(y)
            figure = None
            if kind in {'line', 'scatter'}:
                try:
                    figure_json = await self._call(
                        "create_visualizations", question=question,
                        goal=f"{plan.goal}. {chart} Station: {station_code}. "
                             f"Local dates: {start} through {end - timedelta(days=1)}.",
                        columns=["day", *labels], rows=rows,
                    )
                    figure = json.loads(figure_json)
                except (ToolError, TypeError, ValueError):
                    pass
            if kind in {'line', 'scatter'} and AnalysisValidator().matches_plot(figure, x=x, y=y, mode=mode):
                visualization = PlotlyVisualization(title=title, figure=figure)
            else:
                visualization = VisualizationService.render_values(title, kind, x_label, y_label, x, y)
            return VisualizationAnswer(
                station_code=station_code,
                start_date=start,
                end_date=end - timedelta(days=1),
                variables=labels,
                visualizations=[visualization],
                notes=['Missing days and conflicting stored daily readings are shown as gaps. '
                       'Stored daily readings take precedence over overlapping subdaily records.'],
            )

    async def _availability_chart(self, question):
        try:
            bounds = availability_year_bounds(question)
            metric = availability_metric(question)
            kind = availability_chart_kind(question)
            stations = await self._call('list_stations', category='all', status='all')
            variables = await self._call('list_variables')
            codes, variable = resolve_availability_scope(
                question, [SimpleNamespace(**s) for s in stations],
                [SimpleNamespace(**v) for v in variables], 'yearly')
            if not codes:
                raise ValueError('No catalog stations match this selection.')
            rows, offset, visited = [], 0, set()
            while True:
                if type(offset) is not int or offset < 0 or offset in visited or len(rows) >= 20000:
                    raise ValueError('Availability pagination is invalid or too large; narrow the selection.')
                visited.add(offset)
                page = await self._call('get_data_availability', station_codes=codes,
                                        variable_code=variable, detail='yearly', offset=offset, limit=100,
                                        **({'include_days': True} if metric != 'records' else {}))
                if page.get('detail') != 'yearly':
                    raise ValueError('The availability tool did not return yearly evidence.')
                for row in page['rows']:
                    if (row['station_code'] not in codes or row['variable_code'] not in {v['code'] for v in variables}
                        or (variable and row['variable_code'] != variable)):
                        raise ValueError('Availability evidence does not match the selected catalog scope.')
                    if row.get('record_count', 0) > 0:
                        first = date.fromisoformat(str(row['first_date']))
                        last = date.fromisoformat(str(row['last_date']))
                        if first > last or first.year != row['year'] or last.year != row['year']:
                            raise ValueError('Recorded availability bounds do not match the evidence year.')
                rows.extend(page['rows'])
                next_offset = page['next_offset']
                if next_offset is None:
                    break
                if type(next_offset) is not int or next_offset <= offset:
                    raise ValueError('Availability pagination did not advance.')
                offset = next_offset
            if bounds:
                rows = [r for r in rows if bounds[0] <= r['year'] <= bounds[1]]
            chart = self.availability_figure(rows, kind=kind, metric=metric,
                                            station_codes=codes, year_bounds=bounds)
            positive = [r for r in rows if r['record_count'] > 0]
            if not positive:
                raise ValueError('No recorded observations match this availability selection.')
            first = min(date.fromisoformat(str(r['first_date'])) for r in positive)
            last = max(date.fromisoformat(str(r['last_date'])) for r in positive)
            if first > last:
                raise ValueError('Recorded availability bounds are invalid.')
            return VisualizationAnswer(
                kind='availability', station_code='Selected stations', station_codes=codes,
                variables=[v['name'] for v in variables if variable is None or v['code'] == variable],
                start_date=first, end_date=last, visualizations=[chart],
                notes=[metric_notice(metric)])
        except (ValueError, KeyError, TypeError) as exc:
            raise VisualizationDataError(str(exc)) from exc

    @staticmethod
    def availability_figure(rows: list[dict], *, kind='bar', station_codes=None, year_bounds=None, metric='records') -> PlotlyVisualization:
        """Draw the Explorer's coverage dataset without another database query."""
        import json
        import plotly.graph_objects as go

        load_skill("visualization")
        if not rows:
            raise VisualizationDataError("No coverage records are available to draw.")
        groups = {}
        for row in rows:
            if (type(row.get('year')) is not int or not 1900 <= row['year'] <= 2099 or
                type(row.get('record_count')) is not int or row['record_count'] < 0 or
                type(row.get('interval_seconds')) is not int or row['interval_seconds'] <= 0):
                raise VisualizationDataError('Invalid yearly record counts or cadence.')
            key = (row['station_code'], row['variable_code'], row['interval_seconds'])
            records = groups.setdefault(key, {})
            if row['year'] in records:
                raise VisualizationDataError('Duplicate station/variable/cadence/year evidence.')
            try:
                records[row['year']] = metric_value(row, metric)
            except ValueError as exc:
                raise VisualizationDataError(str(exc)) from exc
        low, high = year_bounds or (min(r['year'] for r in rows), max(r['year'] for r in rows))
        if not 1900 <= low <= high <= 2099:
            raise VisualizationDataError('Invalid yearly chart range.')
        years = list(range(low, high + 1))
        labels, matrix = [], []
        for (station, variable, interval), records in sorted(groups.items()):
            labels.append(f'{station} / {variable} ({interval}s)')
            matrix.append([records.get(year, empty_value(metric, year)) for year in years])
        for station in station_codes or []:
            if station not in {key[0] for key in groups}:
                labels.append(f'{station} (no recorded cadence)')
                matrix.append([empty_value(metric, year) for year in years])
        label = metric_label(metric)
        percentage = metric != 'records'
        figure = go.Figure()
        if kind == 'heatmap':
            value_template = '%{z:.2f}%' if percentage else '%{z}'
            figure.add_trace(go.Heatmap(x=years, y=labels, z=matrix, zmin=0, colorscale='Viridis',
                                       zmax=100 if percentage else None, colorbar={'title': label},
                                       hovertemplate='%{y}<br>Year: %{x}<br>' + label + ': ' + value_template + '<extra></extra>'))
        else:
            for series_label, values in zip(labels, matrix, strict=True):
                if kind == 'line':
                    figure.add_scatter(name=series_label, x=years, y=values, mode='lines+markers')
                elif kind == 'bar':
                    figure.add_bar(name=series_label, x=years, y=values)
                else:
                    raise VisualizationDataError('Unsupported availability chart type.')
        figure.update_layout(
            title=label + " by station and year", xaxis_title="Year",
            yaxis_title="Station / variable / cadence" if kind == 'heatmap' else label,
            barmode="group", template="plotly_white",
        )
        if kind == 'heatmap':
            figure.update_layout(height=max(420, min(1800, 28 * len(labels) + 160)))
            figure.update_yaxes(autorange='reversed', automargin=True)
        if percentage and kind != 'heatmap':
            figure.update_yaxes(range=[0, 100], ticksuffix='%')
        return PlotlyVisualization(title=label + ' by year', figure=json.loads(figure.to_json()))
