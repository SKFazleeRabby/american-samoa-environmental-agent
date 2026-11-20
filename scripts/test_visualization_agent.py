"""Run the Day 11 visualization prompts against the project's MCP server."""

import argparse
import asyncio
import json
import sys

from fastmcp import Client
from plotly.graph_objects import Figure

from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent


EXAMPLES = (
    ("Plot daily temperature at NSTU for the last 30 days.", "lines"),
    ("Make a visualization that best shows the relationship between temperature and humidity at NSTU.",
     "markers"),
)


def has_points(axis):
    if isinstance(axis, dict):
        return bool(axis.get("bdata"))
    return axis is not None and len(axis) > 0


async def run_examples(args):
    agent = VisualizationAgent(Client(args.mcp_url, init_timeout=10, timeout=90))
    examples = [(args.question, None)] if args.question else EXAMPLES
    failed = False
    for question, expected_mode in examples:
        print(question, file=sys.stderr)
        try:
            answer = await agent.ainvoke(question)
            figure_spec = answer.visualizations[0].figure
            figure = Figure(figure_spec)
            if expected_mode and not any(
                trace.type in {"scatter", "scattergl"}
                and expected_mode in (trace.mode or "").split("+")
                and has_points(trace.x) and has_points(trace.y)
                for trace in figure.data
            ):
                raise ValueError(f"Expected a populated {expected_mode} trace.")
        except Exception as exc:
            print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
            failed = True
            continue
        json.dump(figure_spec, sys.stdout)
        print()
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?", help="Run a custom question instead of the Day 11 examples.")
    parser.add_argument("--mcp-url", default="http://localhost:8001/mcp")
    return asyncio.run(run_examples(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
