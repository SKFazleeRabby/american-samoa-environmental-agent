# Visualization request handling

The yearly availability compiler separates station selection, calendar window,
metric and chart type. The outer graph corrects yearly availability charts to the Explorer metadata
path even if the model router misclassifies them. Direct Visualization Agent
calls use the same selection, evidence and rendering rules. The renderer validates the numeric evidence before drawing.

## Available-day percentages

For example: `Draw a heatmap of available rainfall data in percentage by year
for all weather stations` selects precipitation, all weather-category stations
(including inactive stations), calendar years and the available-day metric.

- Numerator: distinct local dates with at least one finite, non-missing,
  non-invalid recorded value. Duplicate readings count once; partial readings
  count as available. Variables and sampling cadences stay separate.
- Denominator: calendar days, 365 or 366 in completed historical years. The
  current year stops at the last completed American Samoa local day. Current-day
  and future readings are excluded from this metric; unelapsed years are gaps.
- Available days (%) = 100 * observed days / calendar days. Missing days (%) is
  its complement. Values must agree with the stored day-count evidence.
- This measures days with any recorded observation. It is not rainfall amount,
  hourly-slot completeness, full-day quality, or uptime during inferred station
  operating periods. The answer states this explicitly.

Counts remain the default when no percentage/completeness metric is requested.
Never divide raw hourly/duplicate row counts by 365 or relabel counts as percent.

## Scope and windows

Weather/meteorological and stream categories are respected. All stations includes
inactive stations unless active-only or inactive-only is requested. Unknown
stations/variables do not silently become another station/variable selection.

Annual, annually, yearly, by year, per year and every year are accepted. Supported
windows are a single year, an inclusive ordered range, since YEAR, after YEAR,
this/last year, last N years including the current year, and last N complete
(or previous N) years excluding the current year. Monthly constraints on an
annual availability chart require clarification rather than being discarded.

## Chart types

Availability supports heat map/heatmap, line graph and grouped bar/column chart.
Percent figures use a 0–100 scale; future years remain gaps. Cadences remain
separate and selected stations without records remain visible. Heatmap height
adapts to the number of rows, with readable station labels.

For one measurement variable at one station, explicit line, area, bar/column,
histogram, box plot and scatterplot requests are preserved. Histogram and box
plots use observed daily values; a box plot uses one station group. Explicit named-month, ISO-date and last-N-day windows are enforced independently
of the model plan; an omitted January window cannot silently become recent data.
Missing days remain gaps in time series. Two-variable relationships pair matching local days
in a scatterplot. Unsupported pie/3D and incompatible multi-variable styles
produce specific explanations rather than silently changing the chart.

## Regression checks

Run the tests with `uv run pytest tests -q`. Visualization-specific checks are in
`test_availability_percentages.py`, `test_measurement_chart_styles.py`,
`test_visualization_availability.py`, and `test_chat_availability.py`. They cover
calendar arithmetic, distinct-day SQL, leap years, current/future windows,
category/status filters, metric and chart preservation, MCP parity, both graph
routes, empty/invalid evidence and ordinary catalog-discovery requests.

Restart existing CLI/API/MCP processes after updating code; an already running
MCP process will retain its old tool schema until restarted.
