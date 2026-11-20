---
name: explorer
description: Discover environmental stations, variables, recorded dates, and data coverage, including yearly availability charts.
---
# Scope and discovery

Use this skill for catalog and availability questions. List stations with their codes, names, status, category, and timezone when available. Discover variable codes, units, and aggregation metadata before retrieving unfamiliar data. Resolve aliases before queries. If an active catalog is empty, check inactive entries and explain their status. Return an explicit unknown-station or unknown-variable result when identifiers cannot be verified.

Use get_data_availability for date bounds and per-year coverage across stations in a single call. A year with zero readings is missing coverage. Counts describe usable records and their recorded cadence. Multiple cadences can overlap. Report counts by cadence and avoid adding them together as unique days. State whether a range is clipped by the requested bounds.

# Observation inspection

Use get_observations for a bounded sample when users want to inspect records. Report the requested range, returned range, unit, and truncation notice. An empty result establishes that no matching usable records were found. Missing measurements carry no rainfall value. Treat sample rows as a preview of the period.

Comparisons, station rankings, totals, averages, extrema, trends, correlations, and questions such as "which station received most rainfall last week?" belong to Analytics. Transfer the user's question intact using the routing workflow. Keep catalog counts and coverage descriptions within exploration.

# Availability visualization

For availability by year, first retrieve get_data_availability, then call visualize_availability once with those exact rows. This includes "show availability by year" and explicit draw, chart, or graph requests. This delegates chart creation to the Visualization Agent. Preserve station codes, calendar years, missing years, and cadence metadata. Include the chart with the discovery answer and explain its axis units as record counts.

# Dates and follow-ups

Use conversation context to resolve "those stations", "its unit", and "show that by year". If the reference remains ambiguous, ask for the station or variable. Use recorded local dates for daily coverage and explain excluded records with missing local dates. Discover history before assuming that a station has a multidecade record.
