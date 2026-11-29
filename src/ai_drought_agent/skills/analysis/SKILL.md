---
name: analysis
description: Analyze and compare station measurements, rank stations, calculate period statistics, and produce structured environmental reports.
---
# Plan the calculation

Resolve the requested variable, units, station aliases, and comparison period. Comparisons and superlatives such as wettest, driest, highest, lowest, most, and least require analysis. A request to draw a comparison remains an analysis request with supporting figures.

For "last week", use the previous completed Monday through Sunday in the station's local timezone. For "last seven days", use the seven completed local days before today. For "current", state the latest completed reporting window and its observation coverage. Ask for clarification when the station or date cannot be resolved from conversation history.

Honor ANALYSIS_EXCLUDED_STATIONS for all calculations and external-source substitutions. Excluded stations remain active and explorable through the application Data Explorer; do not analyze them through agent tools.

# Efficient data access

For rainfall rankings, use compare_station_rainfall with all relevant station codes in one call, or omit codes for the rainfall network. It sums stored daily rainfall in millimeters over inclusive local dates, deduplicates each daily total, and reports missing days. Rank complete totals together. Identify stations that have insufficient coverage separately and retain ties.

For other station variables use compare_stations once with the discovered canonical station list, verified variable code, metadata-appropriate sum or mean, and timezone-aware bounds. Inspect coverage and cadence before interpreting a total, especially where daily and subdaily readings coexist. Use get_observation_samples once for several stations when raw previews are needed. A truncated sample cannot establish a complete-period statistic.

# Drought

Apply drought-assessment for drought calculations and current-condition assessments when enabled by the router. Begin with calculate_area_drought(include_station_comparison=true), then review active-station area and station results. Use available-data means for provisional SPI and historical comparisons supplied by tools. Report coverage, calibration sample count, and the comparison basis. Missing days are not zero and partial accumulations are not extrapolated. Historical event lookup questions use research and web search. Ordinary rainfall rankings use the rainfall comparison calculation and its coverage.

# Structured answer

Return AnalysisDraft with summary, summary_table, detail_analysis, detail_table, and chart requests. Every numeric value must come from tool results or the deterministic service. Include known units in table headings, keep values numeric, and preserve unavailable values as null. Keep the reporting windows and baselines alongside findings.

Use one or more charts that support the comparison or pattern using table column names. Use varied accessible colors and choose line or area for dates, scatter for paired measurements, dot for station rankings, and box or histogram for distributions. Use a mix of suitable types in a report with several figures. Report limitations when no values can be plotted. Identify monitoring priorities with the metric and comparison window supporting each priority. Preserve differences among rainfall totals, rainfall percentiles, dry-spell duration, and each SPI timescale. Explain sparse samples, ties, changed station membership, and incomparable units.
