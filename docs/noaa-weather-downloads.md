# NOAA SMO and Airport daily weather downloads

`scripts/fetch_noaa_weather.py` accepts inclusive starting/ending dates in
Pacific/Pago_Pago (UTC−11), returns JSON, and can optionally fill the database.
With no dates, or with `--yesterday`, it requests yesterday's completed Samoa day.
It does not create a scheduled task. The providers also participate in the normal
Compose gap-fill job, so `docker compose up -d --build` retains automatic startup
acquisition. That job runs once per startup, not continuously every day.

## Commands

Historical GML data, without changing the database:

```powershell
.venv/Scripts/python.exe scripts/fetch_noaa_weather.py --station "Gml Smo" --start 2020-01-01 --end 2020-12-31 --output outputs/ingestion/gml-2020.json
```

Yesterday, with database insertion:

```powershell
.venv/Scripts/python.exe scripts/fetch_noaa_weather.py --station "Gml Smo" --yesterday --insert --output outputs/ingestion/gml-yesterday.json
```

The same script inside Docker:

```powershell
docker compose run --rm --no-deps gap-fill python scripts/fetch_noaa_weather.py --station "Gml Smo" --start 2026-01-01 --end 2026-11-27 --insert --output outputs/ingestion/gml-2026.json
```

Airport temperature and relative humidity within current retention:

```powershell
.venv/Scripts/python.exe scripts/fetch_noaa_weather.py --station Airport5101 --start 2026-10-30 --end 2026-11-27 --variables air_temp relative_humidity soil_moisture --insert --output outputs/ingestion/airport-sensors.json
```

Unsupported variables appear in `unavailable_variables` and create no fake
readings or source mappings. Soil moisture is not available in either provider.
Relative humidity is the existing `relative_humidity` variable; there is no
separate variable named "relative".

`--output` writes UTF-8 JSON; omit it to return JSON on stdout. The importable
`fetch_daily(station, start, end, ...)` function returns the same dictionary.
`--insert` preserves complete existing values, repairs missing/invalid values,
and upgrades partial values only when completeness improves. Writes use batches
of up to 250 within one transaction. Default acquisition does not need a database
or an HCDP API key. Use `--env-file` for alternate insertion credentials.

## GML cleaning, aggregation, and completeness

The annual URL is constructed by changing the year:
[2026 SMO hourly meteorology](https://gml.noaa.gov/aftp/data/meteorology/in-situ/smo/met_smo_insitu_1_obop_hour_2026.txt).
Parsing follows NOAA's [metadata README](https://gml.noaa.gov/aftp/data/meteorology/in-situ/README):

- Dates/hours are UTC, and each timestamp starts its one-hour interval.
- Field 10 is air temperature at **2 metres**, °C; `-999.9` means missing.
  The 10-metre and tower-top columns are not substituted into this variable.
- Field 13 is measured relative humidity, %; `-99` means missing.
- Field 14 is precipitation intensity in mm/hour, with `-99` missing.
  Summing the valid one-hour amounts gives daily rainfall in mm.
- Missing sentinels, nonfinite values, negative rainfall, and out-of-range RH
  are excluded separately for each variable. Real zero values remain zero.
- Station identity, record width, year, and timestamps are validated. Duplicate
  identical hours count once; conflicting duplicates fail rather than being summed.

Download each required UTC year's file once and share it across variables and
threads. A Samoa December 31 may need the following UTC year's file. Daily
temperature/RH are arithmetic means of valid hourly averages. Rainfall is summed
without extrapolation. Each variable's completeness is valid distinct hours /24
×100. Values under 95% are retained as `partial`; empty outcomes are NULL, 0%,
`missing`. The script returns every requested day, including empty outcomes.

Annual files are staged at `outputs/ingestion/noaa-gml/` and reused for 24 hours.
`--refresh` re-downloads; `--offline` reads staged GML annual files with no network.
Publication lag is reported using each source file's latest UTC timestamp. An
unpublished annual file is explicitly reported as unavailable. Other download
errors fail instead of manufacturing a no-data response.

## Airport temperature and humidity

NSTU [NOAA AWC METAR](https://aviationweather.gov/data/api/) supplies temperature
and dew point in °C. Temperature fields must be supported by the actual raw
METAR temperature group, preventing a default API zero from becoming a reading.
Daily means average each hour's valid distinct reports, then weight reporting
hours equally. Completeness is reporting hours /24 ×100; multiple reports in an
hour do not inflate coverage. It measures hourly report availability, not sensor
accuracy or continuous intrahour coverage.

RH is **derived**, not directly measured, using the August-Roche-Magnus equation
documented by the [US EPA](https://qed.epa.gov/hms/meteorology/humidity/algorithms/):

`RH = 100 × exp(17.625 × Td / (243.04 + Td) − 17.625 × T / (243.04 + T))`.

The implementation restricts inputs to the tropical-temperature applicability
range, rejects dew points above temperature and missing inputs, and averages
derived reports using the same hourly weights. Provenance is
`noaa_awc_rh_derived`; temperature uses `noaa_awc_hourly_mean`.
This source has 30-day retention; earlier requested dates are returned in
`unavailable_ranges`, not silently claimed as recovered. Soil moisture is not a
METAR measurement. No nearby station or estimate is substituted for Airport soil.
Airport rainfall retains the supplied R script's maximum 24-hour report method,
with its separate binary 0/100% summary-availability meaning.

## Live import and validation: November 28, 2026

- GML January 1–November 27: **993 daily outcomes**, comprising 903 qualifying
  values, 16 partial values, and 74 NULL/0% missing outcomes. There are 307
  rainfall days and 306 temperature/RH days with values.
- The published 2026 GML file ends at **November 3, 23:00 UTC**. Its final Samoa
  daily summary on November 3 contains 13/24 hours (54.1667%). Later missing days
  reflect source publication lag. Requesting yesterday cannot supply unpublished
  measurements.
- Airport October 30–November 27: **58 sensor daily outcomes** (29 per variable),
  56 qualifying and two partial. November 27 temperature is 27.5917 °C; derived
  RH is 82.4649%, both with 24 reporting hours (100% hourly availability).
- All 1,051 outcomes were checked against the database, including values,
  percentages, quality, and provenance. Repeating insertion produced **zero
  writes** for both reports.
- 89 affected backend/provider tests pass, covering metadata fields, missing
  sentinels, real zeros, duplicate hours, cross-year UTC bounds, partial coverage,
  hourly METAR weights, derived RH, raw-temperature validation, and API regressions.
- Docker builds, yesterday's offline CLI, and normal Docker gap-job provider
  dispatch were verified. A GML-only November 27 gap rerun required zero HTTP
  requests and zero writes, correctly retaining the provider's missing outcomes.

Ignored evidence is under `outputs/ingestion/`: `gml-2026-import.json`,
`airport-sensors-import.json`, `airport-verified-sensors.json`,
`gml-yesterday.json`, and `noaa-gap-smoke.json`.

NOAA GML requests attribution identifying the observatory, data fields, period,
and download date; retain that information when using these data in reports.
