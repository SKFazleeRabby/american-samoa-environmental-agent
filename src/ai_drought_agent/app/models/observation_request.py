"""Contracts for the chat Explorer's required observation-retrieval path."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_drought_agent.app.models.explorer import ExplorerSelection


class ObservationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    station_codes: list[str] = Field(default_factory=list)
    variable_codes: list[str] = Field(default_factory=list)
    start_date: date | None = None
    end_date: date | None = None
    interval_seconds: Literal[3600, 86400] | None = 86400
    clarification: str = ''


class ObservationSelection(ExplorerSelection):
    interval_seconds: Literal[3600, 86400] | None = 86400


class ObservationResult(BaseModel):
    status: Literal['ok', 'empty', 'invalid_selection', 'validation_failed', 'query_failed']
    selection: ObservationSelection | None = None
    rows: list[dict] = Field(default_factory=list)
    truncated: bool = False
    detail: str = ''

    @model_validator(mode='after')
    def consistent_evidence(self):
        if self.status in {'ok', 'empty'} and self.selection is None:
            raise ValueError('Successful or empty results require the executed selection.')
        if self.status == 'ok' and not self.rows:
            raise ValueError('An ok result requires observation rows.')
        if self.status != 'ok' and self.rows:
            raise ValueError('Only validated ok results may expose observation rows.')
        return self
