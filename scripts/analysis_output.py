from pathlib import Path
from tempfile import mkdtemp

from plotly.io import write_html

from ai_drought_agent.app.agents.schemas.answer import ChatAnswer


def print_chat_answer(answer: ChatAnswer) -> None:
    print(answer.content)
    if answer.visualizations:
        print()
        folder = Path(mkdtemp(prefix="american-samoa-analysis-"))
        for index, chart in enumerate(answer.visualizations, 1):
            path = folder / f"figure-{index}.html"
            write_html(chart.figure, path, include_plotlyjs="directory", auto_open=False)
            print(f"- [{chart.title}]({path.as_uri()})")
