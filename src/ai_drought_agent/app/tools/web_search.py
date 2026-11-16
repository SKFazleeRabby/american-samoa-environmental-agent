import asyncio
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from langchain.tools import tool
from langchain_core.tools import ToolException

from ai_drought_agent.app.config.settings import settings


def _search(query: str, api_key: str) -> list[dict[str, str]]:
    params = urlencode({"q": query, "count": 5, "result_filter": "web", "text_decorations": "false"})
    request = Request(
        f"https://api.search.brave.com/res/v1/web/search?{params}",
        headers={"Accept": "application/json", "X-Subscription-Token": api_key},
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise ToolException(f"Web search returned HTTP {exc.code}.") from exc
    except (URLError, TimeoutError, ValueError) as exc:
        raise ToolException("Web search is temporarily unavailable.") from exc

    return [
        {"title": item["title"], "url": item["url"], "snippet": item.get("description", "")}
        for item in result.get("web", {}).get("results", [])
    ]


@tool
async def web_search_tool(query: str) -> list[dict[str, str]]:
    """Search public sources for external environmental or historical context."""
    if not query.strip():
        raise ToolException("Enter a search query.")
    return await asyncio.to_thread(_search, query, settings.brave_search_api_key.get_secret_value())


web_search_tool.handle_tool_error = True
