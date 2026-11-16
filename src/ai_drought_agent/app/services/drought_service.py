from math import isnan


class DroughtService:
    def percent_of_normal(self, observed: float, normal: float) -> float | None:
        return None if normal == 0 else (observed / normal) * 100.0

    def percentile(self, historical_values: list[float], current_value: float) -> float:
        """Return the weak percentile rank, including observations tied with the score."""
        if not historical_values or isnan(current_value) or any(map(isnan, historical_values)):
            return float("nan")

        at_or_below = sum(value <= current_value for value in historical_values)
        return (at_or_below / len(historical_values)) * 100.0

    def longest_dry_run(self, daily_precip_mm: list[float], threshold_mm: float = 1.0) -> int:
        longest = 0
        current = 0
        for value in daily_precip_mm:
            current = current + 1 if value < threshold_mm else 0
            longest = max(longest, current)
        return longest
