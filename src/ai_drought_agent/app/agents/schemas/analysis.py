from typing import Literal, Self

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from ai_drought_agent.app.agents.schemas.visualization import PlotlyVisualization
from ai_drought_agent.app.agents.schemas.retrieval import DocumentCitation, VerifiedDocumentCitation


class AnalysisTable(BaseModel):
    columns: list[str] = Field(description="Unique column headings, including units where known.")
    rows: list[list[str | int | FiniteFloat | bool | None]] = Field(
        description="Evidence-backed rows in column order. Keep numbers numeric and use null for missing values."
    )

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        if len(set(self.columns)) != len(self.columns) or any(not column.strip() for column in self.columns):
            raise ValueError("Table headings must be unique and nonempty.")
        if self.rows and (not self.columns or any(len(row) != len(self.columns) for row in self.rows)):
            raise ValueError("Each table row must match the column headings.")
        return self


class AnalysisContent(BaseModel):
    summary: str = Field(min_length=1, description="Direct interpretation: direction and magnitude of the main finding, why its coverage/quality permits or limits the comparison, and what it means within the supported scope. Do not merely repeat table values.")
    summary_table: AnalysisTable
    detail_analysis: str = Field(min_length=1, description="Evidence, interpretation, periods, sources, and limitations.")
    detail_table: AnalysisTable
    document_citations: list[DocumentCitation] = Field(default_factory=list)
    verified_document_citations: list[VerifiedDocumentCitation] = Field(default_factory=list)


class AnalysisChartRequest(BaseModel):
    title: str = Field(min_length=1)
    table: Literal["summary_table", "detail_table"]
    kind: Literal["bar", "line", "scatter", "dot", "box", "histogram", "area"]
    x: str = Field(description="Exact horizontal-axis column from the selected table.")
    y: str = Field(description="Exact numeric vertical-axis column from the selected table.")


class AnalysisDraft(AnalysisContent):
    charts: list[AnalysisChartRequest] = Field(
        description="Supporting charts for every numeric analysis, using exact answer-table columns. Use an empty list only when no supported numeric evidence can be plotted."
    )


class AnalysisAnswer(AnalysisContent):
    visualizations: list[PlotlyVisualization]
    visualization_note: str | None = None
