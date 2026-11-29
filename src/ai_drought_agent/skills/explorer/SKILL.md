---
name: explorer
description: Discover environmental stations, variables, recorded dates, and data coverage, including yearly availability charts.
---
# Scope and discovery

Use this skill for catalog and availability questions. List stations with their codes, names, status, category, and timezone when available. Discover variable codes, units, and aggregation metadata before retrieving unfamiliar data. Resolve aliases before queries. If an active catalog is empty, check inactive entries and explain their status. Return an explicit unknown-station or unknown-variable result when identifiers cannot be verified.

Choose the smallest evidence needed. For earliest/latest dates or history length, call get_data_availability with detail="bounds". For "How far back does the rainfall data go?", use variable_code="precipitation", detail="bounds", with no station restriction. Answer from its global first_date/last_date. Do not request annual records, raw observations, a per-station inventory, a chart, or additional catalogs for this simple date question. Rain/rainfall maps to the known precipitation variable; an uncertain or unfamiliar variable still requires discovery. Use detail="summary" (the default) when the user needs per-station/variable date coverage.

Summary bounds span the entire selected scope even if rows are paginated. They do not establish continuous daily coverage. Counts describe finite recorded observations, including partial readings, by cadence. Multiple cadences can overlap; never add them together as unique days. Filter to the requested variable and stations. Follow next_offset only when the requested detail needs additional rows; never claim a page is the complete station list when next_offset is present.

For "Do you have hourly data or just daily data?" and other sampling-frequency questions, use get_data_availability(detail="cadence"). This returns only distinct recorded cadences and their bounds, not annual or per-station inventories. Interpret interval_seconds as the recording interval: 3600 is hourly, 86400 is daily, and other values must be described accurately. A recorded cadence does not imply every station/variable supports it or that coverage is complete. Do not load yearly detail or individual observations to discover cadence.

# Observation inspection

Use get_observations for a bounded sample when users want to inspect records. Report the requested range, returned range, unit, and truncation notice. An empty result establishes that no matching usable records were found. Missing measurements carry no rainfall value. Treat sample rows as a preview of the period.

Comparisons, station rankings, totals, averages, extrema, trends, correlations, and questions such as "which station received most rainfall last week?" belong to Analytics. Transfer the user's question intact using the routing workflow. Keep catalog counts and coverage descriptions within exploration.

# Availability visualization

For availability by year, retrieve get_data_availability with detail="yearly" and appropriate station/variable filters, following next_offset until the requested selection is complete. Then call visualize_availability once with those exact collected rows. This includes "show availability by year" and explicit draw, chart, or graph requests. This delegates chart creation to the Visualization Agent. Preserve station codes, calendar years, missing years, and cadence metadata. A year with zero readings is missing coverage. Include the chart with the discovery answer and explain its axis units as record counts. For an unmanageably broad annual chart, ask the user to narrow stations or variables rather than assembling an entire database inventory in context.

# Dates and follow-ups

Use conversation context to resolve "those stations", "its unit", and "show that by year". If the reference remains ambiguous, ask for the station or variable. Use recorded local dates for daily coverage and explain excluded records with missing local dates. Discover history before assuming that a station has a multidecade record.
