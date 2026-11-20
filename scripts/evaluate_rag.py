"""Measure document Recall@k for a reviewed JSON evaluation set; no chat-model calls."""
import argparse
import json
from pathlib import Path

from ai_drought_agent.app.agents.schemas.retrieval import DocumentQuery
from ai_drought_agent.app.services.retrieval_service import RetrievalService


def evaluate(cases, retriever, top_k):
    results = []
    for case in cases:
        expected = set(case["expected_documents"])
        if not expected:
            raise ValueError("Recall evaluation requires at least one relevant document per case")
        result = retriever.search(DocumentQuery(query=case["query"], top_k=top_k))
        found = {p.document_id for p in result.passages}
        results.append({"id": case["id"], "status": result.status, "found": sorted(found),
                        "expected": sorted(expected), "recall": len(expected & found) / len(expected)})
    return {"cases": results, "mean_document_recall": sum(r["recall"] for r in results) / len(results) if results else None,
            "top_k": top_k, "note": "Document relevance only; this does not measure claim support, citation integrity, or abstention."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("tests/fixtures/rag_eval.json"))
    parser.add_argument("--top-k", type=int, default=6)
    args = parser.parse_args()
    payload = json.loads(args.dataset.read_text(encoding="utf-8"))
    print(json.dumps(evaluate(payload["cases"], RetrievalService(), args.top_k), indent=2))


if __name__ == "__main__":
    main()
