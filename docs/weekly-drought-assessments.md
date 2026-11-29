# Calculated weekly drought assessments

The dashboard uses our calculated SPI-3 USDM-equivalent category, not the official
published USDM designation. It updates by Tuesday assessment date rather than by
the most recently completed calendar month. The unrestricted date picker and
10/30/90-day presets control the observation range. Only drought calculations
use the last eligible Tuesday inside that range; the assessment week is the
preceding Tuesday through Monday, labelled by the assessment Tuesday. Ranges
without an eligible Tuesday show unavailable drought indicators. Today may be
selected for observations; partial and missing records retain completeness.

USDM reference: https://droughtmonitor.unl.edu/DmData/OCONUSDroughtStatus.aspx
The assessment cutoff is Tuesday 12:00 UTC (01:00 American Samoa). Our stored
daily observations can safely include completed local days only, through Monday.
They end at Tuesday 11:00 UTC, one hour before the official cutoff. Response
metadata exposes both cutoffs and `cutoff_lag_hours=1`. Airport rainfall retains
the observation-date convention of its reported 24-hour accumulation. This is
an explicitly labelled daily-data approximation, not an hourly reconstruction.

For the November 24, 2026 assessment:

| Measure | Inclusive observation dates |
| --- | --- |
| Drought assessment week and drought-report confirmed dry spells | November 17–23, 2026 |
| Rainfall, sensors, station summaries and observation charts | Selected date range |
| SPI-3 and paired historical percentile | August 24–November 23, 2026 |
| SPI-6 and paired historical percentile | May 24–November 23, 2026 |
| SPI-12 and paired historical percentile | November 24, 2025–November 23, 2026 |

SPI windows subtract 3, 6, or 12 calendar months from the exclusive end date,
clamping the day where a destination month is shorter. Historical windows use
the same seasonal end date and calendar-month lookback in each 1991–2020
reference year. Leap-day ends clamp to February 28 in non-leap years. Each SPI
result carries its matched empirical percentile and percentile category. The
historical chart uses the SPI-3 window; it no longer compares a ten-day
percentile with a three-month SPI. Empirical ranks and fitted gamma SPI can
still disagree even with identical windows.

Available-day station means, partial records, analysis exclusions, baseline
counts and completeness reporting retain the existing available-data policy.
All computed drought categories remain provisional. Aligning dates does not
reproduce the official USDM's expert synthesis of indicators and impacts.
Weekly history recomputes from current stored observations and can change after
historical backfills; these are not immutable published assessments.

`GET /api/v1/dashboard?start_date=2026-11-21&end_date=2026-11-28`
keeps observations on November 21-28 and selects November 24 drought conditions.
November 19-26 and November 10-26 also select November 24; November 10-20
selects November 17. Metadata separates `start_date`/`end_date` from
`assessment_date`, `drought_week_start`, and `drought_week_end`.

Without date parameters the API defaults to ten days ending today in Samoa.
The explicit `assessment_date` endpoint remains available for a standalone
weekly report. Legacy API clients can request `weekly_drought=false` or an
explicit `ending_month`; the dashboard uses the default weekly drought policy.
All observation and baseline values come from database repositories, with no
synthetic values, interpolation, or missing-to-zero substitution.

## Verified November 24 assessment

The deployed local database returned the following on November 28, 2026 Samoa
time. These are calculated indicators, using the six eligible active stations.

| Window | SPI | SPI category | Matched percentile | Percentile category | Record coverage |
| --- | ---: | --- | ---: | --- | ---: |
| 3 months | -1.3816 | D2 | 6.67% | D2 | 86.59% |
| 6 months | -0.4190 | None | 26.67% | D0 | 84.96% |
| 12 months | -0.0273 | None | 50.00% | None | 88.95% |

The main card therefore shows D2. The previously mismatched completed-month
SPI and ten-day percentile are no longer the dashboard's weekly assessment.
Different timescales and fitted versus empirical distributions can still give
different categories. Full API output is saved locally in
`outputs/ingestion/weekly-assessment-2026-11-24.json` (ignored by Git).

Validation: 77 backend regression tests and 27 frontend tests passed. The Docker
production build succeeded. Live API and browser checks confirmed November 17
D1, November 24 D2, matching SPI-3/percentile dates, all three SPI cutoffs, and
the latest-assessment default. Browser proof is saved locally as
`outputs/ingestion/weekly-assessment-dashboard.jpg`.

## Arbitrary observation range verification

After separating observation ranges from drought dates, 83 backend tests and
28 frontend tests passed, and the production Docker build succeeded. Direct
database verification read 25,792 recorded rainfall rows across six eligible
stations and recomputed all three SPI values and their percentiles, matching
the deployed API within 1e-12 for SPI and exactly for percentile.

| Selected range in 2026 | Drought assessment | Selected-range rainfall | SPI-3 | Category |
| --- | --- | ---: | ---: | --- |
| November 21–28 | November 24 | 64.085 mm | -1.381627 | D2 |
| November 19–26 | November 24 | 62.966 mm | -1.381627 | D2 |
| November 10–26 | November 24 | 90.888 mm | -1.381627 | D2 |
| November 10–20 | November 17 | 32.307 mm | -1.234064 | D1 |

The local verification artifact is
`outputs/ingestion/selected-range-drought-verification.json` (ignored by Git).
The new date-range UI visual check was blocked by a browser security-review
timeout; the earlier screenshot above shows the prior weekly-only controls.
