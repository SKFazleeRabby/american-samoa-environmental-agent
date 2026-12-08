---
name: analysis
description: Analyze and compare station measurements, rank stations, calculate period statistics, and produce structured environmental reports.
---
# Plan the calculation

Resolve the requested variable, units, station aliases, and comparison period. Comparisons and superlatives such as wettest, driest, highest, lowest, most, and least require analysis. A request to draw a comparison remains an analysis request with supporting figures.

Stay within the requested operation. Showing recorded measurements for a station and period belongs to Explorer; a named month alone does not request a sum. Do not add historical normals, percentiles, SPI, dry spells, or research to an ordinary retrieval or period-total question. Supporting charts use the requested analysis evidence. Historical dates are not a request for historical baseline analysis.

For "last week", use the previous completed Monday through Sunday in the station's local timezone. For "last seven days", use the seven completed local days before today. For "current", state the latest completed reporting window and its observation coverage. Ask for clarification when the station or date cannot be resolved from conversation history.

Honor ANALYSIS_EXCLUDED_STATIONS for all calculations and external-source substitutions. Excluded stations remain active and explorable through the application Data Explorer; do not analyze them through agent tools.

# Efficient data access

For rainfall rankings, use compare_station_rainfall with all relevant station codes in one call, or omit codes for the rainfall network. It sums stored daily rainfall in millimeters over inclusive local dates, deduplicates each daily total, and reports missing days. Rank complete totals together. Identify stations that have insufficient coverage separately and retain ties.

Use compare_station_rainfall for a single station's requested rainfall total too: pass a one-element canonical station list and the requested inclusive local dates. Its result already includes accumulation and coverage. Do not also call summarize_variable, get_data_availability, or observation samples unless a specific unresolved issue needs them. Do not use summarize_variable's default mean for a rainfall total.

Reuse verified identifiers and evidence for the same selection in conversation history. Rainfall maps to precipitation (mm); do not list variables solely to rediscover that mapping. Resolve an unfamiliar station once; do not load the full station catalog unless resolution is uncertain or the question concerns the network. For other unfamiliar variables discover metadata before choosing aggregation. Empty results establish a limitation; do not substitute another period or station. Once the requested calculation and its coverage are supported, stop collecting evidence and submit the report.

For other station variables use compare_stations once with the discovered canonical station list, verified variable code, metadata-appropriate sum or mean, and timezone-aware bounds. Inspect coverage and cadence before interpreting a total, especially where daily and subdaily readings coexist. Use get_observation_samples once for several stations when raw previews are needed. A truncated sample cannot establish a complete-period statistic.

# Drought

Apply drought-assessment for drought calculations and current-condition assessments when enabled by the router. Begin with calculate_area_drought(include_station_comparison=true), then review active-station area and station results. Use available-data means for provisional SPI and historical comparisons supplied by tools. Report coverage, calibration sample count, and the comparison basis. Missing days are not zero and partial accumulations are not extrapolated. Historical event lookup questions use research and web search. Ordinary rainfall rankings use the rainfall comparison calculation and its coverage.

# Structured answer

Return AnalysisDraft with summary, summary_table, detail_analysis, detail_table, and chart requests. Every numeric value must come from tool results or the deterministic service. Include known units in table headings, keep values numeric, and preserve unavailable values as null. Keep the reporting windows and baselines alongside findings.

Every numeric analysis includes a useful supporting chart from existing evidence and exact table column names. Plot the main measurement comparison first; include a separate coverage chart when the comparison depends on coverage and those values are already in a table. Choose line or area for dates, scatter for paired measurements, dot or bar for station comparisons, and box or histogram for distributions. Keep unlike units on separate axes/figures. The application builds a deterministic fallback if chart requests are absent or invalid. Return charts=[] only when there is no supported numeric evidence to plot. Do not fetch additional variables or periods merely to populate a report or chart. Empty detail tables are acceptable when a summary fully answers the question.

Write like an analyst explaining a finding: state what differs and by how much, why the coverage/quality permits or limits that comparison, and what the finding means within this selection. Do not merely repeat values already in the tables. Descriptive differences, ratios and percentages may be calculated from verified inputs; state which value is the reference denominator. Distinguish observed contrasts from their cause or statistical significance. Full day coverage reduces missing-day bias, but does not prove measurement accuracy or full intraday completeness. Inspect partial-day counts as well as observed days before calling totals complete. Avoid describing a single month as unusually wet/dry without a suitable baseline, extrapolating station totals to the whole island, or exposing tool/JSON implementation details as explanations.

Identify monitoring priorities only when requested, with supporting metrics and periods. Preserve differences among rainfall totals, rainfall percentiles, dry-spell duration, and each SPI timescale. Explain relevant gaps, ties, changed station membership, and incomparable units without expanding the task.
