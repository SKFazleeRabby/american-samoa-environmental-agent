from datetime import date
from typing import Any

from pydantic import BaseModel, Field


class VisualizationRequest(BaseModel):
    question: str
    goal: str
    rows: list[dict] | None = None
    columns: list[str]


class PlotlyVisualization(BaseModel):
    title: str
    figure: dict[str, Any] = Field(description="Plotly figure specification.")


class VisualizationAnswer(BaseModel):
    station_code: str
    start_date: date
    end_date: date
    variables: list[str]
    visualizations: list[PlotlyVisualization]


class VisualizationUnavailable(BaseModel):
    reason: str
