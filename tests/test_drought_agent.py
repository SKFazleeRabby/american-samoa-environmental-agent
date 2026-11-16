from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from langchain.tools import tool
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import SecretStr

from ai_drought_agent.app.agents.analytics_agent import DROUGHT_SKILL, AnalyticsAgent
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.tools import web_search
from ai_drought_agent.mcp_server.server import mcp, observations


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def tool_call(name, **args):
    return AIMessage(content="", tool_calls=[{"id": name, "name": name, "args": args}])


@pytest.mark.asyncio
async def test_drought_tools():
    async with Client(mcp) as client:
        names = {tool.name for tool in await client.list_tools()}
        assert {
            "calculate_percent_of_normal", "calculate_percentile", "calculate_longest_dry_run",
        } <= names
        assert names.isdisjoint({"calculate_climatology", "calculate_spi"})
        assert (await client.call_tool("calculate_percent_of_normal", {"observed": 25, "normal": 50})).data == 50
        assert (await client.call_tool("calculate_percentile", {
            "historical_values": [10, 20, 20, 30], "current_value": 20,
        })).data == 75
        assert (await client.call_tool("calculate_longest_dry_run", {"daily_precip_mm": [0, 0.3, 2, 0.1]})).data == 2
        with pytest.raises(ToolError, match="historical_values cannot be empty"):
            await client.call_tool("calculate_percentile", {"historical_values": [], "current_value": 20})


@pytest.mark.asyncio
@pytest.mark.parametrize("hybrid", [False, True])
async def test_analytics_loads_skill_and_isolates_research(monkeypatch, hybrid):
    key = SecretStr("test-token" if hybrid else "")
    monkeypatch.setattr(settings, "brave_search_api_key", key)
    requested_queries = []

    def search_response(request, *, timeout):
        requested_queries.extend(parse_qs(urlsplit(request.full_url).query)["q"])
        assert request.get_header("X-subscription-token") == "test-token"
        return BytesIO(b'{"web":{"results":[{"title":"Historical report","url":"https://example.gov/report"}]}}')

    monkeypatch.setattr(web_search, "urlopen", search_response)
    daily_rainfall = [0.0, 0.3, 2.0, 0.1]
    monkeypatch.setattr(observations, "get_series", lambda *_: [{"value": value} for value in daily_rainfall])
    dates = {"start": "2026-01-01", "end": "2026-01-05"}
    responses = [
        tool_call("read_file", file_path=DROUGHT_SKILL),
        tool_call("get_observations", station_code="Airport5101", variable_code="precip", **dates),
        tool_call("calculate_longest_dry_run", daily_precip_mm=daily_rainfall),
    ]
    if hybrid:
        responses.append(tool_call("task", subagent_type="researcher", description="Find public drought history"))
    responses.append(AIMessage(content="There is insufficient local baseline evidence."))

    analytics_model = ScriptedModel(responses=responses)
    research_model = ScriptedModel(responses=[
        tool_call("web_search_tool", query="American Samoa historical drought"),
        AIMessage(content="Historical report at https://example.gov/report"),
    ])
    monkeypatch.setattr(
        ModelFactory, "get",
        lambda effort: research_model if effort == settings.research_effort else analytics_model,
    )

    async with Client(mcp) as client:
        @tool
        async def get_observations(station_code: str, variable_code: str, start: str, end: str) -> list:
            """Retrieve local rainfall observations."""
            return (await client.call_tool("get_observations", {
                "station_code": station_code, "variable_code": variable_code, "start": start, "end": end,
            })).data

        @tool
        async def calculate_longest_dry_run(daily_precip_mm: list[float]) -> int:
            """Calculate the longest dry run."""
            return (await client.call_tool("calculate_longest_dry_run", {"daily_precip_mm": daily_precip_mm})).data

        question = (
            "Compare NSTU's dry period with a documented historical drought." if hybrid
            else "Does NSTU show evidence of unusually dry conditions?"
        )
        result = await AnalyticsAgent([get_observations, calculate_longest_dry_run]).ainvoke(question)

    tool_messages = {message.name: message for message in result["messages"] if isinstance(message, ToolMessage)}
    assert "measured, comparable baseline" in tool_messages["read_file"].text
    assert "0.3" in tool_messages["get_observations"].text
    assert tool_messages["calculate_longest_dry_run"].text == "2"
    assert ("task" in tool_messages) == hybrid
    assert "web_search_tool" not in tool_messages
    if hybrid:
        assert "https://example.gov/report" in tool_messages["task"].text
        assert requested_queries == ["American Samoa historical drought"]
    else:
        assert requested_queries == []
