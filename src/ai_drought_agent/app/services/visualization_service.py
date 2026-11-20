import ast
import json
from datetime import date

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from pydantic import BaseModel

from ai_drought_agent.app.agents.schemas.analysis import AnalysisDraft
from ai_drought_agent.app.agents.schemas.visualization import PlotlyVisualization, VisualizationRequest
from ai_drought_agent.app.config.model_factory import ModelFactory


class VisualizationCode(BaseModel):
    code: str


# Limit generated scripts to straight-line chart construction and data preparation.
_ALLOWED_NODES = (
    ast.Module, ast.Assign, ast.Expr, ast.Name, ast.Load, ast.Store, ast.Constant,
    ast.Call, ast.keyword, ast.Attribute, ast.Subscript, ast.Slice, ast.List,
    ast.Tuple, ast.Dict, ast.UnaryOp, ast.UAdd, ast.USub, ast.Invert,
    ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.BitAnd, ast.BitOr,
    ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
)

_ALLOWED_ATTRIBUTES = {
    "copy", "sort_values", "dropna", "reset_index", "loc", "iloc",
    "to_datetime", "to_numeric", "line", "bar", "scatter", "box", "histogram",
    "area", "Figure", "Scatter", "Bar", "Box", "Histogram", "add_trace",
    "update_layout", "update_traces", "update_xaxes", "update_yaxes",
}

_ALLOWED_FUNCTIONS = {"len": len}


def _compile_chart(code: str):
    tree = ast.parse(code)

    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"Unsupported visualization syntax: {type(node).__name__}")

        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise ValueError("Private names are unavailable in visualization code.")

        if isinstance(node, ast.Attribute) and (
            node.attr not in _ALLOWED_ATTRIBUTES or isinstance(node.ctx, ast.Store)
        ):
            raise ValueError(f"Unsupported visualization attribute: {node.attr}")

        if isinstance(node, ast.Call) and not isinstance(node.func, (ast.Name, ast.Attribute)):
            raise ValueError("Unsupported visualization call target.")

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id not in _ALLOWED_FUNCTIONS:
                raise ValueError(f"Unsupported visualization function: {node.func.id}")

    return compile(tree, "<visualization>", "exec")


class VisualizationService:
    def analysis_figures(self, draft: AnalysisDraft) -> list[PlotlyVisualization]:
        """Render Plotly figures from the exact values in the analysis tables."""
        tables = {"summary_table": draft.summary_table, "detail_table": draft.detail_table}
        figures = []
        for chart in draft.charts:
            table = tables[chart.table]
            if chart.x == chart.y or chart.x not in table.columns or chart.y not in table.columns:
                continue
            x_index, y_index = table.columns.index(chart.x), table.columns.index(chart.y)
            pairs = [(row[x_index], row[y_index]) for row in table.rows if row[x_index] is not None]
            if not any(type(y) in (int, float) for _, y in pairs):
                continue
            x = [value for value, _ in pairs]
            y = [value if type(value) in (int, float) else None for _, value in pairs]
            kind = chart.kind
            if kind == "bar" and any(figure.figure["data"][0]["type"] == "bar" for figure in figures):
                kind = "dot"
            figures.append(self.render_values(chart.title, kind, chart.x, chart.y, x, y, color_index=len(figures)))
        if figures:
            return figures

        # A report with measured numeric values still gets a figure if its chart request is invalid.
        for table in (draft.detail_table, draft.summary_table):
            for y_index, label in enumerate(table.columns):
                if not any(type(row[y_index]) in (int, float) for row in table.rows):
                    continue
                x_index = next((i for i in range(len(table.columns)) if i != y_index and
                                any(isinstance(row[i], str) for row in table.rows)), None)
                x_label = table.columns[x_index] if x_index is not None else "Observation"
                x = [row[x_index] if x_index is not None else i for i, row in enumerate(table.rows, 1)]
                y = [row[y_index] if type(row[y_index]) in (int, float) else None for row in table.rows]
                kind = "dot"
                try:
                    for value in x:
                        date.fromisoformat(str(value)[:10])
                    kind = "line"
                except ValueError:
                    if all(type(value) in (int, float) for value in x):
                        kind = "scatter"
                return [self.render_values(f"{label} by {x_label}", kind, x_label, label, x, y)]
        return []

    @staticmethod
    def render_values(
        title: str, kind: str, x_label: str, y_label: str, x: list, y: list, *, color_index: int = 0,
    ) -> PlotlyVisualization:
        palette = px.colors.qualitative.Safe
        color = palette[color_index % len(palette)]
        category_colors = [palette[sum(map(ord, str(value))) % len(palette)] for value in x]
        if kind == "bar":
            trace = go.Bar(x=x, y=y, marker_color=category_colors)
        elif kind == "box":
            trace = go.Box(x=x, y=y, marker_color=color, boxpoints="all")
        elif kind == "histogram":
            trace = go.Histogram(x=y, marker_color=color)
            x_label, y_label = y_label, "Observation count"
        else:
            trace = go.Scatter(
                x=x, y=y, mode="lines+markers" if kind in {"line", "area"} else "markers",
                connectgaps=False, fill="tozeroy" if kind == "area" else None,
                line_color=color, marker_color=category_colors if kind == "dot" else color, marker_size=9,
            )
        fig = go.Figure(trace)
        fig.update_layout(title=title, xaxis_title=x_label, yaxis_title=y_label, template="plotly_white")
        return PlotlyVisualization(title=title, figure=json.loads(fig.to_json()))

    def generate_code(self, vis_request: VisualizationRequest) -> VisualizationCode:
        model = ModelFactory.get("medium").with_structured_output(VisualizationCode)

        return model.invoke(
            "Return executable Python in the code field. Use the supplied DataFrame df "
            "and only the listed columns. pandas (pd), Plotly Express (px), and Plotly "
            "Graph Objects (go) are already available. Assign the final Plotly figure "
            "to fig. Use the plotly_white template and label axes using known units. "
            "For a time series, parse and sort the timestamps. Keep missing measurements "
            "as gaps in line charts and use separate traces for different stations. "
            "Use a varied accessible color palette. Choose line or area for time series, "
            "scatter for relationships, dot plots for rankings, and box or histogram for distributions. "
            "Preserve observations and their units. Use no imports, loops, comprehensions, "
            "file access, or display calls. Use only these attributes and methods: "
            f"{', '.join(sorted(_ALLOWED_ATTRIBUTES))}.\n"
            f"Question: {vis_request.question}\n"
            f"Goal: {vis_request.goal}\n"
            f"Columns: {vis_request.columns!r}"
        )

    def execute_visualizations(self, vis_request: VisualizationRequest) -> str:
        if not vis_request.rows:
            raise ValueError("No data rows are available to visualize.")

        if not vis_request.columns or len(set(vis_request.columns)) != len(vis_request.columns):
            raise ValueError("Provide a nonempty list of unique chart columns.")

        data = pd.DataFrame.from_records(vis_request.rows)
        missing = set(vis_request.columns) - set(data.columns)

        if missing:
            raise ValueError(f"Columns missing from chart data: {sorted(missing)}")

        response = self.generate_code(vis_request)
        namespace = {
            "__builtins__": _ALLOWED_FUNCTIONS.copy(),
            "df": data.loc[:, vis_request.columns],
            "pd": pd,
            "px": px,
            "go": go,
        }

        try:
            exec(_compile_chart(response.code), namespace)
        except (SyntaxError, NameError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"Invalid generated visualization code: {exc}") from exc

        fig = namespace.get("fig")

        if not isinstance(fig, go.Figure):
            raise ValueError("Generated visualization code must assign a Plotly figure to fig.")

        return fig.to_json()
