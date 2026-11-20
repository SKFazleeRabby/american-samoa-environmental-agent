from pydantic import BaseModel, Field

from ai_drought_agent.app.agents.schemas.visualization import PlotlyVisualization


class ChatAnswer(BaseModel):
    content: str
    visualizations: list[PlotlyVisualization] = Field(default_factory=list)
