---
name: visualization
description: Generate plots, graphs, charts, and data availability figures from verified station data or supplied analytical tables.
---
# Interpret the requested figure

Recognize requests such as draw, plot, graph, chart, visualize, sketch a time series, show a scatterplot, and make a figure. Choose the chart from the requested output and the available data. A time series uses local dates and one variable. A relationship plot pairs two variables on dates with observations for both.

For catalog coverage, visualize the rows supplied by the Explorer using station, year, cadence, and record count. Preserve zero-count years. For analytical comparisons, use the verified report tables supplied by Analytics. Leave scientific interpretation and station priorities in the analysis workflow.

# Data preparation

Resolve station aliases and variable units from metadata. Preserve the explicitly requested dates. Use the last completed local day for relative periods and the latest recorded data window when no dates are requested. Report empty or mismatched station-variable series clearly.

Exclude invalid, nonfinite, and missing values. Keep missing days as gaps in time series. Prefer stored daily values over overlapping subdaily readings. Pair relationship data by matching local days, and report when no paired dates exist. Label axes with the variable names and verified units.

# Figure contract

Produce VisualizationAnswer or PlotlyVisualization specifications with titles, station and date context. Preserve the supplied numeric values exactly. The deterministic validator compares generated axes with the prepared dataset and can rebuild a chart from those values. The Answer Agent presents the result in chat.

Use dot or bar charts for station rankings and availability counts, line or area charts for temporal changes, scatterplots for paired observations, and box or histogram plots for distributions. Use varied accessible colors and different suitable figure types in reports with several charts. Keep unrelated units on distinct figures. Choose an empty-data response when evidence cannot support a chart.
