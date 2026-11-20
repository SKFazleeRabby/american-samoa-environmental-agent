import plotly.io as pio

from ai_drought_agent.app.agents.schemas.visualization import VisualizationRequest
from ai_drought_agent.app.services.visualization_service import VisualizationService


def main():
    request = VisualizationRequest(
        question="Plot daily rainfall for these example observations",
        goal="Daily rainfall time series in millimeters",
        columns=["day", "rainfall_mm"],
        rows=[
            {"day": "2026-01-03", "rainfall_mm": 6.5},
            {"day": "2026-01-01", "rainfall_mm": 0},
            {"day": "2026-01-02", "rainfall_mm": 12.0},
        ],
    )
    figure_json = VisualizationService().execute_visualizations(request)
    pio.from_json(figure_json).show(renderer="browser")


if __name__ == "__main__":
    main()
