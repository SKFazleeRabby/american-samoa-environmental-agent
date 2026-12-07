from pydantic import BaseModel, JsonValue, ValidationError

from ai_drought_agent.app.agents.schemas.analysis import AnalysisAnswer, AnalysisTable
from ai_drought_agent.app.agents.schemas.answer import ChatAnswer
from ai_drought_agent.app.agents.schemas.research import ResearchAnswer
from ai_drought_agent.app.agents.schemas.retrieval import VerifiedDocumentCitation
from ai_drought_agent.app.agents.schemas.visualization import (
    PlotlyVisualization,
    VisualizationAnswer,
    VisualizationUnavailable,
)


def _table_text(table: AnalysisTable) -> str:
    if not table.rows:
        return "No data available."

    def line(values) -> str:
        cells = ["—" if value is None else str(value).replace("|", r"\|").replace("\n", "<br>")
                 for value in values]
        return "| " + " | ".join(cells) + " |"

    return "\n".join([line(table.columns), line(["---"] * len(table.columns)), *(line(row) for row in table.rows)])


def _schema_text(value: JsonValue, figures: list[PlotlyVisualization]) -> str:
    if isinstance(value, dict):
        if set(value) == {"columns", "rows"}:
            try:
                return _table_text(AnalysisTable.model_validate(value))
            except ValidationError:
                pass

        figure = value.get("figure")
        if isinstance(figure, dict) and isinstance(figure.get("data"), list) and isinstance(figure.get("layout"), dict):
            title = value.get("title") or "Chart"
            figures.append(PlotlyVisualization(title=str(title), figure=figure))
            details = {key: field for key, field in value.items() if key not in {"title", "figure"}}
            return f"**{title}**\n\n{_schema_text(details, figures)}" if details else f"**{title}**"

        return "\n\n".join(
            f"**{key.replace('_', ' ').replace('-', ' ').capitalize()}**\n\n{_schema_text(field, figures)}"
            for key, field in value.items()
        ) or "No details available."
    if isinstance(value, list):
        items = [_schema_text(item, figures) for item in value]
        return "\n".join("- " + item.replace("\n", "\n  ") for item in items) or "No items available."
    if value is None:
        return "Unavailable"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def _document_sources(citations: list[VerifiedDocumentCitation]) -> str:
    return "\n\n".join(
        f"{c.finding} [{c.title}, "
        + ("HTML snapshot" if "HTML snapshot" in c.version_note else f"PDF p. {c.pdf_page}")
        + f"]({c.source_url})"
        + (f" ({c.version_note})" if c.version_note else "")
        for c in citations
    )


class AnswerAgent:
    """Present a structured result in chat while preserving its tables and chart data."""

    def invoke(self, schema: BaseModel | JsonValue) -> ChatAnswer:
        if isinstance(schema, ResearchAnswer):
            sources = "\n\n".join(
                f"{source.finding} [{source.title}]({source.url})" for source in schema.sources
            )
            limitations = "\n".join(f"- {note}" for note in schema.limitations)
            return ChatAnswer(content="\n\n".join(part for part in (
                schema.summary, sources, _document_sources(schema.verified_document_citations), limitations,
            ) if part))
        if isinstance(schema, AnalysisAnswer):
            content = "\n\n".join((
                "## Summary", schema.summary,
                "## Summary Data Table", _table_text(schema.summary_table),
                "## Detailed Analysis", schema.detail_analysis,
                _document_sources(schema.verified_document_citations),
                "## Detailed Data Table", _table_text(schema.detail_table),
                "## Visualizations",
                "See the attached charts." if schema.visualizations
                else schema.visualization_note or "No visualization available.",
            ))
            return ChatAnswer(content=content, visualizations=schema.visualizations)

        if isinstance(schema, VisualizationAnswer):
            if schema.kind == 'availability':
                return ChatAnswer(
                    content=(f"Recorded data availability by year for {', '.join(schema.variables)} across "
                             f"{len(schema.station_codes)} selected stations, from {schema.start_date} through {schema.end_date}."
                             + ('\n\n' + '\n'.join(schema.notes) if schema.notes else '')),
                    visualizations=schema.visualizations,
                )
            variables = " and ".join(schema.variables)
            period = (
                f"on {schema.start_date:%B %d, %Y}" if schema.start_date == schema.end_date
                else f"from {schema.start_date:%B %d, %Y} through {schema.end_date:%B %d, %Y}"
            )
            return ChatAnswer(
                content=f"Here’s the chart for {variables} at **{schema.station_code}** {period}."
                        + ('\n\n' + '\n'.join(schema.notes) if schema.notes else ''),
                visualizations=schema.visualizations,
            )

        if isinstance(schema, VisualizationUnavailable):
            return ChatAnswer(content=schema.reason)

        figures = []
        data = schema.model_dump(mode="json") if isinstance(schema, BaseModel) else schema
        return ChatAnswer(content=_schema_text(data, figures), visualizations=figures)
