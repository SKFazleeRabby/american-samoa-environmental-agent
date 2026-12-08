"""Validated data selections shared by explorer planning and services."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExplorerSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date
    end_date: date
    station_codes: list[str] = Field(min_length=1, max_length=50)
    variable_codes: list[str] = Field(min_length=1, max_length=10)
    resolution: Literal["daily", "weekly", "monthly"] = "daily"
    statistic: Literal["metadata", "sum", "mean", "min", "max"] = "metadata"

    @model_validator(mode="after")
    def valid_period(self):
        if self.start_date > self.end_date or (self.end_date - self.start_date).days >= 366:
            raise ValueError("Choose an inclusive reporting period of 1–366 days.")
        if self.start_date < date(1900, 1, 1):
            raise ValueError("Dates must be on or after 1900-01-01.")
        if len(set(self.station_codes)) != len(self.station_codes) or len(set(self.variable_codes)) != len(self.variable_codes):
            raise ValueError("Station and variable codes must be unique.")
        return self


class ExplorerScope(ExplorerSelection):
    chart_type: Literal["line", "bar", "compare", "scatter"] = "line"

    @model_validator(mode='after')
    def valid_chart_variables(self):
        if self.chart_type == 'scatter' and len(self.variable_codes) != 2:
            raise ValueError('Scatterplots require exactly two variables. Use separate time series for other selections.')
        return self


class ExplorerQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    context: ExplorerScope | None = None
    selected_station: str | None = Field(default=None, max_length=100)


class ExplorerPageRequest(ExplorerSelection):
    page: int = Field(default=1, ge=1, le=50000)
    page_size: int = Field(default=8, ge=1, le=100)
