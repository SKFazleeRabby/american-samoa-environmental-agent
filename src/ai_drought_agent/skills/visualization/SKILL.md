---
name: visualization
description: Generate plots, graphs, charts, and data availability figures from verified station data or supplied analytical tables.
---
# Interpret the requested figure

Recognize requests such as draw, plot, graph, chart, visualize, sketch a time series, show a scatterplot, and make a figure. Choose the chart from the requested output and the available data. A time series uses local dates and one variable. A relationship plot pairs two variables on dates with observations for both.

For catalog coverage, visualize the rows supplied by the Explorer using station, year, cadence, and record count. Preserve zero-count years. For analytical comparisons, use the verified report tables supplied by Analytics. Leave scientific interpretation and station priorities in the analysis workflow.

Yearly availability is a multi-station metadata operation, not a single-station measurement plan. For "Draw a heatmap of available rainfall data by year for all stations", select catalog stations and precipitation, retrieve all pages of yearly availability, and render a heatmap directly. Never use a chart title or generated slug as a station identifier. All stations includes inactive stations unless the user requests active stations only.

The heatmap uses years on x and station/variable/cadence groups on y. Colors show recorded rows by default, or verified available/missing-day percentages when requested. Fill intervening years with zero counts and retain selected stations with no records. Keep different cadences separate. The default metric is recorded rows. Percentage requests require the distinct-day evidence described below. Reject unsupported temporal filters rather than silently discarding them.

# Data preparation

Resolve station aliases and variable units from metadata. Preserve the explicitly requested dates. Use the last completed local day for relative periods and the latest recorded data window when no dates are requested. Report empty or mismatched station-variable series clearly.

Exclude invalid, nonfinite, and missing values. Keep missing days as gaps in time series. Prefer stored daily values over overlapping subdaily readings. Pair relationship data by matching local days, and report when no paired dates exist. Label axes with the variable names and verified units.

Explicit named-month, ISO-date and last-N-day windows must be preserved even if the model planner omits or changes them; never silently substitute the latest data. Identical duplicate daily readings count once; conflicting daily readings remain a gap rather than being silently averaged. Validate the planner's station against the catalog and request/history before resolving any unknown alias. Measurement charts support one station and at most 366 days; clarify requests outside that scope.

# Figure contract

Produce VisualizationAnswer or PlotlyVisualization specifications with titles, station and date context. Preserve the supplied numeric values exactly. The deterministic validator compares generated axes with the prepared dataset and can rebuild a chart from those values. The Answer Agent presents the result in chat.

Use dot or bar charts for station rankings and availability counts, line or area charts for temporal changes, scatterplots for paired observations, and box or histogram plots for distributions. Use varied accessible colors and different suitable figure types in reports with several charts. Keep unrelated units on distinct figures. Choose an empty-data response when evidence cannot support a chart.


## Preserve the requested metric, chart and scope

For percentage availability use distinct recorded-day evidence returned by
get_data_availability(detail="yearly", include_days=True). Render available_percent
or missing_percent with a 0–100 color/axis scale. Do not relabel record counts as
percentages or divide raw rows by 365. A leap year has 366 calendar days. Current
year coverage ends at the last completed American Samoa day; future years are gaps.
State that this measures days with any recorded observation (partial values count),
not sampling-slot completeness or rainfall amount. Keep cadences separate and do
not infer station operating lifetimes. Honor weather/stream category and station
status; include selected stations with no records. Preserve calendar-year filters.

Recognize heat map as heatmap, line graph, grouped bar/column chart and annual/by
year/per year/every year wording. Interpret percentage separately from time range.
Use the same selection and rendering rules through Explorer and direct visualization.

For a single station measurement variable, preserve explicit line, area, bar,
histogram, box plot or scatterplot intent. Histograms and box plots summarize the
provided daily values and do not replace missing days with zero. A box plot uses
one group for the selected station. A two-variable relationship is a scatterplot
of matched local days. Do not silently replace a requested bar/distribution with
a line, or a requested unsupported pie/3D chart with a different chart. Return a
specific supported-alternative explanation when a chart cannot be represented.
