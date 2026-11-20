from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy

from ai_drought_agent.app.agents.schemas.research import ResearchAnswer
from ai_drought_agent.app.agents.skills import load_skill
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.graph.activity import ToolActivityMiddleware
from ai_drought_agent.app.tools.web_search import web_search_tool
from ai_drought_agent.app.tools.document_tools import document_agent_tools
from ai_drought_agent.app.services.retrieval_service import EvidenceLedger


class ResearchAgent:
    async def ainvoke(self, question: str, history: list | None = None, *,
                      rag_required: bool = False, web_required: bool = True) -> ResearchAnswer:
        _, instructions = load_skill("research")
        ledger = EvidenceLedger()
        tools = []
        limitations = []
        if rag_required:
            tools.extend(document_agent_tools(ledger))
            if not settings.rag_enabled:
                limitations.append("Local document retrieval is disabled; requested local sources could not be verified.")
        if web_required:
            if settings.brave_search_api_key.get_secret_value():
                tools.append(web_search_tool)
            else:
                limitations.append("Web verification is unavailable because BRAVE_SEARCH_API_KEY is not configured.")
        if not tools:
            return ResearchAnswer(
                summary="The requested research sources are unavailable.",
                sources=[],
                limitations=limitations or ["No research capability was requested."],
            )
        agent = create_agent(
            ModelFactory.get(settings.research_effort), tools=tools,
            system_prompt=instructions + f"\nLocal retrieval required={rag_required}; web required={web_required}. "
            "Retrieve requested sources before answering. Return ResearchAnswer. Put local evidence in "
            "document_citations with exact chunk_id, finding, and a short verbatim quote. "
            "Leave verified_document_citations empty; the application verifies these. "
            "Use sources only for web evidence. State evidence gaps and do not invent citations. "
            + " ".join(limitations),
            middleware=[ToolActivityMiddleware()], response_format=ToolStrategy(ResearchAnswer),
        )
        result = await agent.ainvoke(
            {"messages": [*(history or []), ("user", question)]},
            config={"recursion_limit": max(4, settings.max_agent_steps * 2 + 2)},
        )
        answer = ResearchAnswer.model_validate(result["structured_response"])
        verified, issues = ledger.verify(answer.document_citations)
        answer.verified_document_citations = verified
        answer.document_citations = [c for c in answer.document_citations if any(v.chunk_id == c.chunk_id and v.quote == c.quote for v in verified)]
        if rag_required and not verified:
            issues.append("No local-document citation was verified for this answer.")
        answer.limitations = list(dict.fromkeys([*answer.limitations, *limitations, *issues]))
        return answer
