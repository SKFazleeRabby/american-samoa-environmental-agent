import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.documents import Document
from pydantic import ValidationError

from ai_drought_agent.app.agents.answer_agent import AnswerAgent
from ai_drought_agent.app.agents.schemas.research import ResearchAnswer
from ai_drought_agent.app.agents.schemas.retrieval import DocumentCitation, DocumentQuery, RetrievalResult
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.database.repositories import document_repository
from ai_drought_agent.app.services import document_ingestion_service as ingestion
from ai_drought_agent.app.services.retrieval_service import EvidenceLedger, RetrievalService
from ai_drought_agent.app.tools import document_tools


def evidence_row(chunk="a" * 64, doc="ref-09", page=4, text="Inspect the rain gauge before cleaning."):
    return {"chunk_id": chunk, "document_id": doc, "document_version": "sha256",
            "index_version": "fixture", "pdf_page": page, "text": text,
            "metadata": {"title": "Monitoring handbook", "source_url": "https://example.org/report.pdf",
                         "version_note": "Author version", "doi": None}}


def service(rows):
    repository = Mock(candidates=Mock(return_value=[(r, .01) for r in rows]))
    embedding = SimpleNamespace(index_version="fixture", embed=Mock(return_value=[[1., 0.]]))
    return RetrievalService(repository, embedding)


def test_query_bounds_and_path_admission(tmp_path):
    for kwargs in ({"query": " "}, {"query": "x", "top_k": 11}, {"query": "x" * 2001}):
        with pytest.raises(ValidationError):
            DocumentQuery(**kwargs)
    with pytest.raises(ValueError):
        ingestion.corpus_file(tmp_path, "../outside.pdf")


def test_host_and_docker_embedding_endpoints_share_index(monkeypatch):
    from ai_drought_agent.app.config.embedding_factory import EmbeddingClient

    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://localhost:11434/v1")
    host_index = EmbeddingClient().index_version
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://host.docker.internal:11434/v1")
    assert EmbeddingClient().index_version == host_index
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://untrusted.example/v1")
    with pytest.raises(ValueError):
        EmbeddingClient()


def test_langchain_splitter_preserves_pages_and_stable_ids():
    pages = [(3, "Groundwater recharge. " * 500), (8, "Rain gauge maintenance. " * 300)]
    chunks = ingestion.chunk_pages(pages, "ref-09", "digest")
    assert chunks == ingestion.chunk_pages(pages, "ref-09", "digest")
    assert {r["pdf_page"] for r in chunks} == {3, 8}
    assert all(len(r["text"]) <= 2400 for r in chunks)
    assert len({r["chunk_id"] for r in chunks}) == len(chunks)


def test_langchain_html_loader_needs_no_external_parser(tmp_path):
    path = tmp_path / "snapshot.html"
    path.write_text("<html><title>Rain</title><body><p>Observed rain.</p></body></html>", encoding="utf8")
    pages, warnings = ingestion.extract_pages(path)
    assert pages[0][0] == 1 and "Observed rain." in pages[0][1]
    assert "not a PDF page" in warnings[0]


def test_pdf_null_artifacts_are_removed_before_indexing(tmp_path, monkeypatch):
    from langchain_community import document_loaders

    loader = Mock()
    loader.load.return_value = [Document(page_content='Groundwater recharge\x00 assessment. ' * 10, metadata={'page': 3})]
    monkeypatch.setattr(document_loaders, 'PyPDFLoader', Mock(return_value=loader))
    pages, warnings = ingestion.extract_pages(tmp_path / 'paper.pdf')
    assert pages[0][0] == 4 and '\x00' not in pages[0][1]
    assert 'recharge  assessment' in pages[0][1]
    assert any('NUL extraction artifacts' in warning for warning in warnings)


def test_intake_excludes_previews_verifies_checksum_and_skips_unchanged(tmp_path, monkeypatch):
    (tmp_path / "complete.pdf").write_bytes(b"fixture")
    records = [{"reference": 3, "status": "preview_only", "file": "preview.pdf"},
               {"reference": 9, "status": "downloaded_pdf", "file": "complete.pdf",
                "title": "Handbook", "source_url": "https://example.org/handbook"}]
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(records), encoding="utf8")
    monkeypatch.setattr(ingestion, "extract_pages", lambda _: ([(1, "Groundwater recharge. " * 40)], []))
    repo = Mock(has_version=Mock(return_value=False))
    embeddings = SimpleNamespace(index_version="fixture", embed=Mock(side_effect=lambda t: [[1., 0.]] * len(t)))
    runner = ingestion.DocumentIngestionService(tmp_path, repo, embeddings)
    dry = runner.ingest(manifest, dry_run=True)
    assert [r["status"] for r in dry] == ["skipped", "ready"]
    repo.replace.assert_not_called()
    embeddings.embed.assert_not_called()
    assert runner.ingest(manifest)[1]["status"] == "indexed"
    repo.replace.assert_called_once()
    repo.has_version.return_value = True
    embeddings.embed.reset_mock()
    assert runner.ingest(manifest)[1]["status"] == "unchanged"
    embeddings.embed.assert_not_called()
    records[1]["sha256"] = "wrong"
    manifest.write_text(json.dumps(records), encoding="utf8")
    assert runner.ingest(manifest)[1]["status"] == "failed"


def test_failed_embedding_does_not_activate_or_replace(tmp_path, monkeypatch):
    (tmp_path / "paper.pdf").write_bytes(b"fixture")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps([{"reference": 1, "status": "downloaded_pdf", "file": "paper.pdf",
                                     "title": "Test", "source_url": "https://example.org"}]))
    monkeypatch.setattr(ingestion, "extract_pages", lambda _: ([(1, "evidence " * 500)], []))
    repo = Mock(has_version=Mock(return_value=False))
    embeddings = SimpleNamespace(index_version="fixture", embed=Mock(side_effect=RuntimeError("provider")))
    report = ingestion.DocumentIngestionService(tmp_path, repo, embeddings).ingest(manifest)
    assert report[0]["status"] == "failed"
    repo.replace.assert_not_called()


def test_intake_falls_back_to_recorded_download_url(tmp_path, monkeypatch):
    (tmp_path / 'paper.pdf').write_bytes(b'fixture')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps([{'reference': 14, 'status': 'downloaded_pdf',
        'file': 'paper.pdf', 'title': 'Drought time scales', 'source_url': '',
        'download_url': 'https://example.org/paper.pdf'}]))
    monkeypatch.setattr(ingestion, 'extract_pages', lambda _: ([(1, 'Drought assessment. ' * 40)], []))
    repo = Mock(has_version=Mock(return_value=False))
    embedding = SimpleNamespace(index_version='fixture', embed=lambda texts: [[1., 0.]] * len(texts))
    report = ingestion.DocumentIngestionService(tmp_path, repo, embedding).ingest(manifest)
    assert report[0]['status'] == 'indexed'
    assert repo.replace.call_args.args[0]['source_url'] == 'https://example.org/paper.pdf'


def test_retrieval_deduplicates_pages_applies_budget_and_preserves_filter(monkeypatch):
    rows = [evidence_row(), evidence_row(chunk="b" * 64), evidence_row(chunk="c" * 64, page=5)]
    retriever = service(rows)
    result = retriever.search(DocumentQuery(query="maintenance", document_ids=["ref-09"]))
    assert len(result.passages) == 2
    assert retriever.repository.candidates.call_args.args[-1] == ["ref-09"]
    monkeypatch.setattr(settings, "rag_context_max_chars", 100)
    limited = service([evidence_row(text="x" * 200)]).search(DocumentQuery(query="x"))
    assert limited.status == "no_evidence" and limited.truncated


def test_repository_uses_langchain_hybrid_with_both_scope_filters(monkeypatch):
    store = Mock()
    row = evidence_row()
    store.similarity_search_with_score_by_vector.return_value = [(Document(
        page_content=row["text"], metadata={**row["metadata"], **{k: v for k, v in row.items() if k not in {"metadata", "text"}}},
    ), .02)]
    monkeypatch.setattr(document_repository, "vector_store", lambda _: store)
    repository = document_repository.DocumentRepository(engine=Mock())
    result = repository.candidates("rain gauge", [1., 0.], "fixture", ["ref-09"])
    kwargs = store.similarity_search_with_score_by_vector.call_args.kwargs
    assert kwargs["filter"] == {"active": True, "index_version": "fixture", "document_id": {"$in": ["ref-09"]}}
    assert kwargs["hybrid_search_config"].fts_query == "rain gauge"
    assert kwargs["hybrid_search_config"].fusion_function is document_repository.reciprocal_rank_fusion
    assert result[0][0]["chunk_id"] == "a" * 64


def test_citation_ledger_rejects_fabrications_and_uses_stored_metadata():
    ledger = EvidenceLedger()
    result = service([evidence_row()]).search(DocumentQuery(query="maintenance"))
    ledger.record(result)
    citations = [DocumentCitation(chunk_id="a" * 64, finding="Maintenance is described.", quote="Inspect the rain gauge"),
                 DocumentCitation(chunk_id="a" * 64, finding="Wrong quote", quote="SPI is zero"),
                 DocumentCitation(chunk_id="b" * 64, finding="Invented source", quote="Inspect")]
    verified, issues = ledger.verify(citations)
    assert len(verified) == 1 and issues
    assert verified[0].pdf_page == 4
    answer = AnswerAgent().invoke(ResearchAnswer(summary="Maintenance guidance.", sources=[], limitations=[],
                                                 verified_document_citations=verified))
    assert "PDF p. 4" in answer.content and "Author version" in answer.content
    assert "example.org/report.pdf" in answer.content
    snapshot = verified[0].model_copy(update={"version_note": "HTML snapshot; page number denotes snapshot."})
    html_answer = AnswerAgent().invoke(ResearchAnswer(summary="Snapshot guidance.", sources=[], limitations=[],
                                                      verified_document_citations=[snapshot]))
    assert "HTML snapshot" in html_answer.content and "PDF p." not in html_answer.content


def test_disabled_and_unavailable_are_distinct_from_empty(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", False)
    assert document_tools.search_documents("maintenance")["status"] == "unavailable"
    monkeypatch.setattr(settings, "rag_enabled", True)
    assert document_tools.search_documents(" ")["status"] == "invalid_request"
    monkeypatch.setattr(document_tools, "RetrievalService", Mock(side_effect=RuntimeError("database")))
    assert document_tools.search_documents("maintenance")["status"] == "unavailable"
    assert service([]).search(DocumentQuery(query="no match")).status == "no_evidence"


def test_cli_readiness_is_offline_and_does_not_disclose_credentials(monkeypatch):
    import runpy
    from pydantic import SecretStr

    readiness = runpy.run_path("scripts/rag.py", run_name="rag_cli_test")["readiness"]
    monkeypatch.setattr(settings, "rag_embedding_api_key", SecretStr("private-embedding-key"))
    probe = Mock()
    probe.connect.side_effect = RuntimeError("private-connection-details")
    factory = Mock(return_value=probe)
    monkeypatch.setitem(readiness.__globals__, "create_engine", factory)
    report = readiness()
    assert report["embedding_key_configured"] is True
    factory.assert_not_called()
    failed = readiness(check_database=True)
    assert failed["database"] == "unavailable"
    assert "private" not in json.dumps(failed)
    assert factory.call_args.kwargs["connect_args"] == {"connect_timeout": 5}
    probe.dispose.assert_called_once()


@pytest.mark.asyncio
async def test_local_research_without_web_key_validates_tool_evidence(monkeypatch):
    from ai_drought_agent.app.agents import research_agent

    monkeypatch.setattr(settings, "brave_search_api_key", SimpleNamespace(get_secret_value=lambda: ""))
    monkeypatch.setattr(settings, "rag_enabled", True)
    result = service([evidence_row()]).search(DocumentQuery(query="maintenance")).model_dump(mode="json")
    monkeypatch.setattr(document_tools, "search_documents", lambda *a, **k: result)
    monkeypatch.setattr(research_agent.ModelFactory, "get", lambda _: Mock())

    def create(model, tools, **kwargs):
        assert {t.name for t in tools} == {"search_documents", "get_document_passage", "get_document_metadata"}

        async def invoke(_, **kwargs):
            await tools[0].ainvoke({"query": "maintenance"})
            return {"structured_response": ResearchAnswer(
                summary="The handbook discusses inspection.", sources=[], limitations=[],
                document_citations=[DocumentCitation(chunk_id="a" * 64, finding="Inspect first.", quote="Inspect the rain gauge")],
            )}
        return SimpleNamespace(ainvoke=invoke)

    monkeypatch.setattr(research_agent, "create_agent", create)
    answer = await research_agent.ResearchAgent().ainvoke("Handbook?", rag_required=True, web_required=False)
    assert len(answer.verified_document_citations) == 1
    assert answer.limitations == []


def test_analytics_document_subagent_does_not_require_brave(monkeypatch):
    from ai_drought_agent.app.agents import analytics_agent
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "brave_search_api_key", SecretStr(""))
    monkeypatch.setattr(analytics_agent.ModelFactory, "get", Mock())
    create = Mock()
    monkeypatch.setattr(analytics_agent, "create_deep_agent", create)
    analytics_agent.AnalyticsAgent([], rag_required=True)
    subagents = create.call_args.kwargs["subagents"]
    assert len(subagents) == 1
    assert {t.name for t in subagents[0]["tools"]} == {
        "search_documents", "get_document_passage", "get_document_metadata",
    }
    analytics_agent.AnalyticsAgent([], rag_required=False)
    assert create.call_args.kwargs["subagents"] == []


@pytest.mark.asyncio
async def test_graph_forwards_document_and_web_flags_independently(monkeypatch):
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.agents import research_agent
    from ai_drought_agent.app.agents.routers.schemas import RouteDecision
    from langchain_core.messages import HumanMessage

    invoke = AsyncMock(return_value=ResearchAnswer(summary="Done", sources=[], limitations=[]))
    monkeypatch.setattr(research_agent, "ResearchAgent", lambda: SimpleNamespace(ainvoke=invoke))
    decision = RouteDecision(route="research", intent="KNOWLEDGE", rag_required=True,
                             web_required=False, rationale="Local handbook")
    await nodes._run_research([HumanMessage(content="What does the handbook say?")], decision)
    assert invoke.call_args.kwargs["rag_required"] is True
    assert invoke.call_args.kwargs["web_required"] is False


@pytest.mark.asyncio
async def test_mcp_document_tools_are_accessible(monkeypatch):
    from fastmcp import Client
    from ai_drought_agent.mcp_server import server

    monkeypatch.setattr(settings, "rag_enabled", False)
    async with Client(server.mcp) as client:
        tools = {t.name for t in await client.list_tools()}
        assert {"search_documents", "get_document_passage", "get_document_metadata"} <= tools
        response = await client.call_tool("search_documents", {"query": "maintenance"})
        assert response.data["status"] == "unavailable"
