# Dashboard reporting with available data

The later [analysis eligibility and available-data policy](analysis-policy.md)
supersedes the strict SPI/historical rules recorded below. Those reports now use
provisional available-day means and configurable station exclusions.

Updated November 28, 2026. Descriptive rainfall panels now show available
observations, including partial daily accumulations, alongside their coverage.

Station rainfall is the sum of recorded daily accumulations within the selected
period. Network rainfall is the sum of each day's mean across stations reporting
that day. Station membership can vary daily; this is not an estimate of missing
rainfall or a geographically weighted island rainfall total. A recorded zero is
kept. A day with no readings remains NULL. The cumulative line resumes at the
next observed day without imputing the missing amount.

The API, station table, weekly panels, overview metrics, and station CSV provide:

- `record_coverage_pct`: recorded station-days divided by selected station-days ×100.
- `sampling_completeness_pct`: sum of supplied daily percentages divided by the
  same expected station-day count. Absent readings contribute zero coverage.
  If any recorded daily percentage is unknown, this metric remains NULL.
- `unknown_completeness_days`: number of recorded station-days without a known
  percentage. Legacy readings and the four manually imported Airport archive
  readings do not silently become 100% complete.
- Counts of observed/expected station-days, days without readings, days with
  incomplete coverage, and `ok`, `partial`, or `unavailable` status.

Record coverage and sampling completeness are distinct: Vaipito can have a
reading on every day while each day's sensor sampling is incomplete. Airport's
NOAA percentages retain the acquisition method's binary report-availability
meaning; they do not certify hourly sampling coverage. Mixed-network percentages
summarize supplied coverage metadata and are not a shared sensor-accuracy score.

Sensor overview cards similarly average available station-day means and expose
coverage. Daily summaries take precedence over fine-cadence means. Completeness
is unknown for fine-cadence summaries unless supplied as a daily percentage.

Visual verification also found that the global SVG icon selector outweighed the
chart sizing rules, forcing charts to 20 pixels. Its specificity was reduced so
chart and map styles can set their intended sizes without changing icon defaults.

SPI, historical percentiles, percent-of-normal, drought rankings, and confirmed
dry spells continue using qualifying observations and fixed-network scientific
inputs. Available-data descriptive means are not substituted into those methods.
Weekly reference comparisons are withheld for partial or unknown coverage.

## Verification

53 backend tests passed, covering partial accumulation, exact coverage,
NULL/zero distinction, unknown percentages, unit conversion, scientific-metric
isolation, exports, and API caching. All 25 frontend tests passed. Docker builds
and the deployed API, CSV, and browser view were verified.

Live November 18–27, 2026 results:

| Scope | Available rainfall | Record coverage | Sampling completeness |
| --- | ---: | ---: | ---: |
| Reporting-station daily means, accumulated | 68.6396 mm | 82.8571% | 77.4454% |
| Airport5101 | 46.23 mm | 80% (8/10 days) | 80% |
| Vaipito Uh | 52.07 mm | 100% (10/10 days) | 62.1181% |

The full API response took 0.33 seconds during verification. SPI remained
unavailable with its existing incomplete-input and baseline explanations.
Local evidence is saved under ignored `outputs/ingestion/` as
`dashboard-available-data.json` and `dashboard-available-data.jpg`.
