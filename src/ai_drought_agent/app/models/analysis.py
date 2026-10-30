from typing import Any
from pydantic import BaseModel, Field


class AnalysisResult(BaseModel):
    findings: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=list)
    table_row: list[dict[str, Any]] = Field(default_factory=list)
    visualization_row: list[dict[str, Any]] = Field(default_factory=list)
    methodology: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    provenance: list[dict[str, Any]] = Field(default_factory=list)

