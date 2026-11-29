from datetime import datetime
from zoneinfo import ZoneInfo

from deepagents import create_deep_agent
from deepagents.backends import StateBackend
from deepagents.backends.utils import create_file_data
from langchain.agents.structured_output import ToolStrategy
from langchain_core.messages import BaseMessage

from ai_drought_agent.app.agents.analysis_judge import AnalysisJudge
from ai_drought_agent.app.agents.schemas.analysis import AnalysisAnswer, AnalysisDraft
from ai_drought_agent.app.agents.skills import SkillActivityMiddleware, load_skill
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.graph.activity import ToolActivityMiddleware
from ai_drought_agent.app.services.visualization_service import VisualizationService
from ai_drought_agent.app.tools.web_search import web_search_tool
from ai_drought_agent.app.tools.document_tools import document_agent_tools
from ai_drought_agent.app.services.retrieval_service import EvidenceLedger


DROUGHT_SKILL = "/skills/drought-assessment/SKILL.md"
DEFAULT_MCP_URL = settings.mcp_server_url


class AnalyticsAgent:
    def __init__(self, tools, *, drought_assessment: bool = False, research_enabled: bool = False,
                 rag_required: bool = False):
        self.evidence_ledger = EvidenceLedger()
        self.rag_required = rag_required
        self.visualization = VisualizationService()
        self.judge = AnalysisJudge()
        tools = [tool for tool in tools if getattr(tool, "name", None) not in {
            "create_visualizations", "search_documents", "get_document_passage", "get_document_metadata",
        }]
        if any(getattr(tool, "name", None) == "get_observation_sample" for tool in tools):
            tools = [tool for tool in tools if getattr(tool, "name", None) != "get_observations"]
        self.skill = None
        drought_instructions = ""
        if drought_assessment:
            self.skill, drought_instructions = load_skill("drought-assessment")
        _, analysis_instructions = load_skill("analysis")
        subagents = []
        research_tools = document_agent_tools(self.evidence_ledger) if rag_required else []
        if research_enabled and settings.brave_search_api_key.get_secret_value():
            research_tools.append(web_search_tool)
        if research_tools:
            _, research_skill = load_skill("research", announce=False)
            research_instructions = (
                "For hybrid questions needing outside context, delegate that research to the "
                "researcher with a public background question. For local research, request exact chunk IDs, "
                "findings, and short quotes; copy those into document_citations. Leave "
                "verified_document_citations empty for application validation. Keep station observations and "
                "calculations within the project tools and distinguish them from external context."
            )
            subagents.append({
                "name": "researcher",
                "description": "Finds authoritative scientific or historical context for hybrid questions.",
                "system_prompt": (
                    "Research authoritative environmental sources. Use public search queries "
                    "and prioritize official agencies and primary research. Return concise "
                    "findings with source links and describe any gaps in the search evidence. "
                    "Leave interpretation of local database observations to the analytics agent.\n\n" + research_skill
                ),
                "tools": research_tools,
                "model": ModelFactory.get(settings.research_effort),
                "skills": [],
                "middleware": [ToolActivityMiddleware(), SkillActivityMiddleware("research")],
            })
        else:
            research_instructions = (
                "For requests requiring external research, explain that historical web search is unavailable."
            )
        if research_enabled and not settings.brave_search_api_key.get_secret_value():
            research_instructions += " Requested web verification is unavailable; explicitly state this limitation."

        self.agent = create_deep_agent(
            model=ModelFactory.get(settings.analytics_effort),
            tools=tools,
            system_prompt=(
                "You are the Analytics Agent for American Samoa environmental data. "
                "Apply the supplied analysis instructions. Use the requested periods. "
                f"Exclude these configured stations from all analysis, including external-source substitutions: {settings.analysis_excluded_stations or 'none'}. Their data is available only through Data Explorer. "
                "Use available-data SPI and historical comparisons supplied by tools. Report provisional status, current coverage, baseline sample counts, and available-day comparison basis; never describe these as complete-record or official drought indicators. "
                "For every analysis, including hydrology and any other station variable, finish "
                "by returning the AnalysisDraft schema. Fill the summary and detail tables with "
                "tool-backed evidence. Keep units in headings and values numeric for plotting. "
                "Choose useful chart types from line, scatter, dot, box, histogram, area, and bar. "
                "Use varied colors and chart types when the data supports them, with exact table column names. "
                "Keep missing data as null and explain gaps in the detailed analysis. "
                "Use get_observation_sample to inspect values and database summaries for complete-period statistics. "
                "For local-data-only questions, use the project tools directly without delegation. "
                + research_instructions + "\n\n" + analysis_instructions
                + ("\n\nDrought assessment instructions\n" + drought_instructions if drought_assessment else "")
            ),
            backend=StateBackend(),
            skills=["/skills/"] if drought_assessment else None,
            middleware=[ToolActivityMiddleware()],
            subagents=subagents,
            response_format=ToolStrategy(AnalysisDraft),
        )

    async def ainvoke(self, question: str, history: list[BaseMessage] | None = None) -> dict:
        self.evidence_ledger.passages.clear()
        local_date = datetime.now(ZoneInfo("Pacific/Pago_Pago")).date()
        result = await self.agent.ainvoke({
            "messages": [
                {"role": "system", "content": f"Today's local date in American Samoa is {local_date}."},
                *(history or []),
                {"role": "user", "content": question},
            ],
            "files": {DROUGHT_SKILL: create_file_data(self.skill)} if self.skill is not None else {},
        })
        draft = result.get("structured_response")
        if not isinstance(draft, AnalysisDraft):
            raise RuntimeError("The analytics model did not produce a structured report.")

        figures = self.visualization.analysis_figures(draft)
        review = await self.judge.review(question, draft, result["messages"])
        content = draft.model_dump(exclude={"charts"})
        verified, citation_issues = self.evidence_ledger.verify(draft.document_citations)
        content["verified_document_citations"] = verified
        content["document_citations"] = [c for c in draft.document_citations if any(
            v.chunk_id == c.chunk_id and v.quote == c.quote for v in verified
        )]
        if self.rag_required and not verified:
            citation_issues.append("No local-document citation was verified for this analysis.")
        if review.issues:
            for field in ("summary", "detail_analysis"):
                revision = getattr(review, f"revised_{field}")
                if revision and revision.strip():
                    content[field] = revision
            if content["summary"] == draft.summary and content["detail_analysis"] == draft.detail_analysis:
                content["detail_analysis"] += "\n\nReview limitations\n\n" + "\n".join(
                    f"- {issue}" for issue in review.issues
                )
        result["narrative_review"] = review
        if citation_issues:
            content["detail_analysis"] += "\n\nDocument evidence limitations\n\n" + "\n".join(citation_issues)
        result["structured_response"] = AnalysisAnswer(
            **content,
            visualizations=figures,
            visualization_note=None if figures else "No numeric data was available to plot.",
        )
        return result
