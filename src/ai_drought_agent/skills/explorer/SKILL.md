---
name: explorer
description: Retrieve recorded observations and discover environmental stations, variables, dates, and coverage.
---
# Scope and discovery

Use this skill for observation retrieval, catalog, and availability questions. A variable, station, and period define a selection, not a calculation. "Give me the rainfall in Aasu in Jan 2026" means show recorded observations; do not infer a monthly total, baseline comparison, chart, or drought assessment. Explicit calculations and relevant follow-up context override this default.

List stations with their codes, names, status, category, and timezone when requested. Discover variable codes, units, and aggregation metadata before retrieving unfamiliar data. Resolve aliases before queries, reusing a previously verified canonical code for the same station. If an active catalog is empty, check inactive entries and explain their status. Return an explicit unknown-station or unknown-variable result when identifiers cannot be verified.

Choose the smallest evidence needed. For earliest/latest dates or history length, call get_data_availability with detail="bounds". For "How far back does the rainfall data go?", use variable_code="precipitation", detail="bounds", with no station restriction. Answer from its global first_date/last_date. Do not request annual records, raw observations, a per-station inventory, a chart, or additional catalogs for this simple date question. Rain/rainfall maps to the known precipitation variable; an uncertain or unfamiliar variable still requires discovery. Use detail="summary" (the default) when the user needs per-station/variable date coverage.

Summary bounds span the entire selected scope even if rows are paginated. They do not establish continuous daily coverage. Counts describe finite recorded observations, including partial readings, by cadence. Multiple cadences can overlap; never add them together as unique days. Filter to the requested variable and stations. Follow next_offset only when the requested detail needs additional rows; never claim a page is the complete station list when next_offset is present.

Per-station coverage tables use the application's required availability path:
detail=summary returns each station's own first/last dates and record count.
Never repeat top-level network bounds on individual station rows. Bounds-only
results cannot support a per-station table. An empty stations_without_records
list means each selected station has some records, not continuous coverage.

For "Do you have hourly data or just daily data?" and other sampling-frequency questions, use get_data_availability(detail="cadence"). This returns only distinct recorded cadences and their bounds, not annual or per-station inventories. Interpret interval_seconds as the recording interval: 3600 is hourly, 86400 is daily, and other values must be described accurately. A recorded cadence does not imply every station/variable supports it or that coverage is complete. Do not load yearly detail or individual observations to discover cadence.

# Observation inspection

Preserve every explicitly requested variable, up to the selection limit of ten. A request for rainfall, temperature, and humidity is a multi-variable observation selection, not permission to keep only the first variable. Retain the requested variable order, units, and per-variable coverage. An "add/include/also" follow-up extends the previous variable selection; an explicit replacement selects the newly named variables. Scatterplots require exactly two variables; otherwise offer separate variable charts without mixing incompatible units.

Do not generate observation-table or export rows whose measurement values are all missing. Return recorded measurements, including measured zero and explicitly labeled partial readings. When multiple variables are displayed in one row, retain that row if any selected variable has a recorded value. Report missing-day counts and coverage separately; never present an expected calendar placeholder as a stored observation. Preserve gaps in charts and full calendar denominators in coverage calculations. This rule applies to observation records, not explicitly requested availability grids or zero-count years.

Observation requests use the application's required plan/query/validate/render
path inside ExploreAgent. A final answer cannot substitute for executing the
validated selection. Preserve its explicit ok/empty/invalid_selection/
validation_failed/query_failed status. Catalog or availability evidence alone
cannot establish that observations are missing. Follow-up selections are stored
in graph state; do not invent missing station, variable, or period defaults.

Use get_observations for a bounded sample when users want to inspect records. Report the requested range, returned range, unit, and truncation notice. An empty result establishes that no matching usable records were found. Missing measurements carry no rainfall value. Treat sample rows as a preview of the period.

For a known rainfall selection, use precipitation (mm), resolve the station once if needed, then retrieve observations directly. A named month uses local midnight on the first day through local midnight on the first day of the next month, end exclusive. American Samoa uses UTC-11. Do not drop the last day or query only UTC calendar dates. Display the returned records as a table when practical.

Do not run a catalog/availability/sample checklist. Availability is a separate user question or a targeted diagnostic, not a prerequisite for every observation query. Do not rediscover a known variable or repeat matching successful queries. Stop after obtaining enough evidence for the requested deliverable. An empty or truncated result does not authorize a different station, date range, summary calculation, or historical comparison; disclose it and offer a narrower selection when necessary.

Comparisons, station rankings, totals, averages, extrema, trends, correlations, and questions such as "which station received most rainfall last week?" belong to Analytics. Transfer the user's question intact using the routing workflow. Keep catalog counts and coverage descriptions within exploration.

# Availability visualization

Yearly availability uses the application's required catalog/query/validate/render path. Retrieve get_data_availability with detail="yearly" and appropriate station/variable filters, following next_offset until the requested selection is complete. For explicit draw, plot, heatmap, chart, or graph requests, delegate those exact rows to the Visualization Agent's deterministic availability renderer. A table request remains a table. Never invent a station from a chart title. "Draw a heatmap of available rainfall data by year for all stations" selects precipitation across catalog stations including inactive stations, unless restricted to active stations.

Preserve station codes, calendar years, missing years, and cadence metadata. Show intervening years and selected stations without records. Keep different variables and cadences separate. Zero means no recorded rows, not zero rainfall. Label the requested metric explicitly: counts by default, or distinct-day percentages when requested. Never describe rainfall amounts as availability. For an unmanageably broad annual chart, ask the user to narrow stations or variables rather than assembling an entire database inventory in model context.

# Dates and follow-ups

Use conversation context to resolve "those stations", "its unit", and "show that by year". If the reference remains ambiguous, ask for the station or variable. Use recorded local dates for daily coverage and explain excluded records with missing local dates. Discover history before assuming that a station has a multidecade record.


## Percentage availability and station categories

Percentage/percent/% is a metric request, not an unsupported date filter. For annual
percentages request get_data_availability(detail="yearly", include_days=True). Use
available_percent for availability/completeness and missing_percent for missingness.
These are percentages of distinct local calendar days with a recorded value, not
raw row counts divided by 365. Duplicate records count once per local day. Partial
finite readings count as available; missing and invalid readings do not. Separate
variables and cadences: hourly day availability is not hourly-slot completeness.
Historical denominators use 365/366 days. The current year stops at the last
completed American Samoa local day. Future/unelapsed years are gaps, not zero.
Explain this denominator and that station operating dates are not inferred.

Honor weather/meteorological versus stream category, active/inactive status and
named stations before querying. All weather stations includes inactive weather
stations and excludes stream stations. Percentages may be tables or charts as
requested; never replace them with counts. Draw/plot/heat map/heatmap/graph/figure
all request a figure. Support an explicit year/range, since YEAR, last N years
(including current year), and last N complete years (excluding current year).
Requests using a monthly filter on yearly availability need a clear explanation
of that unsupported aggregation, not a misleading request for a year range.
