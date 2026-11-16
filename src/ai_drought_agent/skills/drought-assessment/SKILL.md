---
name: drought-assessment
description: Evaluate whether available project data shows evidence of unusually dry
meteorological conditions using approved project data and methodology.
---
# Rules
- Resolve the station and identify the precipitation variable, units, local dates, and available cadence from project tools.
- Check date coverage and quality flags. Exclude invalid observations, report gaps, and keep missing rainfall distinct from measured zero.
- Use `calculate_longest_dry_run` with a complete, chronological series of daily rainfall in millimeters. Report the threshold and the date coverage.
- Use `calculate_percent_of_normal` only with an established, comparable baseline. Use `calculate_percentile` only with historical values that match the station, units, season, and accumulation period.
- Report measured rainfall and coverage when possible. If no measured, comparable baseline is available, state that the data cannot establish whether conditions were unusually dry.
- Climatology and SPI are pending approval of project methodology.
- For hybrid questions, use the researcher for external context and cite its sources separately from local observational evidence.
- Cite an authoritative official source for any official drought declaration.
