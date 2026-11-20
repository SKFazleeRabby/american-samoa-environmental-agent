"""Explicit setup, intake, retrieval, and index lifecycle commands."""
import argparse
import json
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from ai_drought_agent.app.agents.schemas.retrieval import DocumentQuery
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.config.embedding_factory import EmbeddingClient
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.services.document_ingestion_service import DocumentIngestionService
from ai_drought_agent.app.services.retrieval_service import RetrievalService


def readiness(*, check_database=False):
    """Inspect configuration without revealing credentials or making embedding calls."""
    root = Path(settings.rag_corpus_root)
    result = {
        "enabled": settings.rag_enabled,
        "embedding_key_configured": bool(settings.rag_embedding_api_key.get_secret_value()),
        "manifest_exists": (root / "manifest.json").is_file(),
        "index_version": EmbeddingClient().index_version,
        "database": "not_checked",
    }
    if check_database:
        probe = None
        try:
            probe = create_engine(
                make_url(settings.database_url).set(drivername="postgresql+psycopg"),
                connect_args={"connect_timeout": 5},
            )
            with probe.connect() as connection:
                connection.execute(text("SET LOCAL statement_timeout = '5000'"))
                extension = connection.execute(text(
                    "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector')"
                )).scalar()
                tables = connection.execute(text(
                    "SELECT to_regclass('public.rag_documents') IS NOT NULL "
                    "AND to_regclass('public.rag_chunks') IS NOT NULL"
                )).scalar()
                result["database"] = "ready" if extension and tables else "setup_required"
                if extension and tables:
                    result["active_documents"] = connection.execute(text(
                        "SELECT count(*) FROM rag_documents WHERE active AND index_version=:index"
                    ), {"index": result["index_version"]}).scalar()
        except Exception as exc:
            result.update(database="unavailable", error_type=type(exc).__name__)
        finally:
            if probe is not None:
                probe.dispose()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup", help="Explicitly apply the idempotent PostgreSQL RAG migration")
    status = commands.add_parser("status", help="Inspect readiness without embedding calls or secret output")
    status.add_argument("--check-db", action="store_true", help="Also perform read-only database checks")
    ingest = commands.add_parser("ingest", help="Validate/extract or index the reference manifest")
    ingest.add_argument("--manifest", type=Path)
    ingest.add_argument("--dry-run", action="store_true", help="No database writes or embedding calls")
    ingest.add_argument("--include-web", action="store_true")
    ingest.add_argument("--report", type=Path, default=Path(".rag/ingestion-report.json"))
    search = commands.add_parser("search")
    search.add_argument("query")
    search.add_argument("--top-k", type=int, default=settings.rag_top_k)
    search.add_argument("--document", action="append", default=[])
    metadata = commands.add_parser("metadata")
    metadata.add_argument("document_id")
    deactivate = commands.add_parser("deactivate", help="Exclude a reference from the configured index")
    deactivate.add_argument("document_id")
    args = parser.parse_args()
    if args.command == "status":
        print(json.dumps(readiness(check_database=args.check_db), indent=2))
    elif args.command == "setup":
        sql = Path(__file__).with_name("sql").joinpath("001_rag.sql").read_text(encoding="utf-8")
        with database.engine.begin() as connection:
            for statement in sql.split(";"):
                if statement.strip():
                    connection.exec_driver_sql(statement)
        print("RAG migration applied. Observation tables were not modified.")
    elif args.command == "ingest":
        root = Path(settings.rag_corpus_root)
        report = DocumentIngestionService(root).ingest(
            args.manifest or root / "manifest.json", dry_run=args.dry_run, include_web=args.include_web,
        )
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        counts = {status: sum(row["status"] == status for row in report) for status in sorted({r["status"] for r in report})}
        print(json.dumps({"counts": counts, "report": str(args.report)}, ensure_ascii=True))
        if counts.get("failed"):
            raise SystemExit(1)
    else:
        service = RetrievalService()
        if args.command == "search":
            result = service.search(DocumentQuery(query=args.query, top_k=args.top_k, document_ids=args.document))
            print(result.model_dump_json(indent=2, ensure_ascii=True))
        elif args.command == "metadata":
            print(json.dumps(service.repository.metadata(args.document_id, service.embeddings.index_version), indent=2, ensure_ascii=True))
        else:
            service.repository.deactivate(args.document_id, service.embeddings.index_version)
            print("Document deactivated for the configured index.")


if __name__ == "__main__":
    main()
