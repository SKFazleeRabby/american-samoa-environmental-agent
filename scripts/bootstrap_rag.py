"""Index admitted documents at container startup; unchanged documents are skipped."""
import json
from pathlib import Path

from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.services.document_ingestion_service import DocumentIngestionService


def main():
    if not settings.rag_enabled:
        print('RAG indexing skipped: RAG_ENABLED=false.', flush=True)
        return 0
    if not settings.rag_embedding_api_key.get_secret_value():
        print('RAG_EMBEDDING_API_KEY is required (use a placeholder for a local unauthenticated server).', flush=True)
        return 1
    root = Path(settings.rag_corpus_root)
    print('Indexing RAG corpus; active unchanged documents will be skipped.', flush=True)
    report = DocumentIngestionService(root).ingest(root / 'manifest.json')
    destination = Path('.rag/ingestion-report.json')
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    counts = {status: sum(row['status'] == status for row in report)
              for status in sorted({row['status'] for row in report})}
    print(json.dumps({'counts': counts, 'report': str(destination)}), flush=True)
    return 1 if counts.get('failed') else 0


if __name__ == '__main__':
    try:
        code = main()
    except Exception as exc:
        # Provider/database exception bodies can contain credentials.
        print(f'RAG initialization failed: {type(exc).__name__}. Check configuration and service availability.', flush=True)
        code = 1
    raise SystemExit(code)
