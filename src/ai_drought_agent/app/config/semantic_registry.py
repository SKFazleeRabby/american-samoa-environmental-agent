"""Aliases only; units and aggregation belong to variable metadata."""

VARIABLE_ALIASES = {
    "rain": "precipitation",
    "rainfall": "precipitation",
    "temperature": "air_temp",
    "air_temperature": "air_temp",
    "humidity": "relative_humidity",
    "solar": "solar_radiation",
    "soil moisture": "soil_moisture",
}


def resolve_variable_code(code: str) -> str:
    normalized = code.strip().lower()
    return VARIABLE_ALIASES.get(normalized, normalized)
