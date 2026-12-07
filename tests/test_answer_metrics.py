import json
from uuid import uuid4

import pytest
from langchain_core.messages import ToolMessage

from ai_drought_agent.app.evaluation.answer_metrics import (
    ClaimVerdict, aggregate, citation_integrity, cosine, faithfulness, load_answers, read_evidence,
)
from ai_drought_agent.app.evaluation.evidence import EvidenceCallback


def test_ollama_judge_is_independent_of_default_agent(monkeypatch):
    from ai_drought_agent.app.evaluation.answer_metrics import judge_model
    from ai_drought_agent.app.config.model_factory import ModelFactory
    monkeypatch.setattr(ModelFactory, 'get', lambda *_: pytest.fail('Default model must not be used for local grading'))
    model = judge_model('high', 'ollama')
    assert model.model_name == 'gpt-oss:20b'
    assert str(model.openai_api_base) == 'http://localhost:11434/v1'
    assert model.max_retries == 0


def test_evidence_context_budget_reserves_space_and_does_not_truncate(monkeypatch):
    from types import SimpleNamespace
    import tiktoken
    monkeypatch.setattr(tiktoken, 'get_encoding', lambda _: SimpleNamespace(encode=lambda text, **kwargs: range(len(text))))
    from ai_drought_agent.app.evaluation.answer_metrics import evidence_fits_context
    evidence = [{'tool': 'database', 'output': 'rainfall observation ' * 30000}]
    assert not evidence_fits_context(['Rainfall was recorded.'], evidence, 32768)
    assert evidence_fits_context(['Rainfall was recorded.'], [{'output': '5 mm'}], 32768)
    assert evidence[0]['output'].endswith('rainfall observation ')


def test_relevance_cosine_preserves_zero_and_rejects_invalid_embeddings():
    assert cosine([1, 0], [1, 0]) == 1
    assert cosine([1, 0], [0, 1]) == 0
    assert cosine([1, 0], [-1, 0]) == -1
    for left, right in [([], []), ([0], [1]), ([float('nan')], [1]), ([1], [1, 2])]:
        with pytest.raises(ValueError):
            cosine(left, right)


def test_faithfulness_requires_every_claim_and_does_not_reward_no_claims():
    verdicts = [ClaimVerdict(claim_index=0, supported=True, reason='observed'),
                ClaimVerdict(claim_index=1, supported=False, reason='not observed')]
    assert faithfulness(['rain 5 mm', 'no gaps'], verdicts) == .5
    assert faithfulness([], []) is None
    for invalid in [verdicts[:1], [verdicts[0], verdicts[0]]]:
        with pytest.raises(ValueError):
            faithfulness(['rain 5 mm', 'no gaps'], invalid)


def test_capture_keeps_evidence_separate_and_excludes_model_answer_tools(tmp_path):
    path = tmp_path / 'evidence.jsonl'
    callback = EvidenceCallback(path)
    identifier = uuid4()
    callback.on_tool_start({'name': 'search_documents'}, 'private query', run_id=identifier)
    callback.on_tool_end(ToolMessage(content=json.dumps({'passages': [
        {'chunk_id': 'c1', 'text': 'Rainfall was 5 mm.'}]}), tool_call_id='x'), run_id=identifier)
    callback.record('ResearchAnswer', {'summary': 'model-generated claim'})
    callback.record('create_visualizations', 'model-generated figure')
    evidence = read_evidence(path)
    assert len(evidence) == 1
    assert 'private query' not in path.read_text()
    response = {'structured_answers': {'research_answer': {'verified_document_citations': [
        {'chunk_id': 'c1', 'quote': 'Rainfall was 5 mm.'},
        {'chunk_id': 'invented', 'quote': 'Rainfall was 5 mm.'},
    ]}}}
    integrity = citation_integrity(response, evidence)
    assert integrity['citations'] == 2 and integrity['matching_quotes'] == 1


def test_merge_rejects_duplicate_completed_question_ids(tmp_path):
    content = 'question_id,status\n1,ok\n2,pending\n'
    (tmp_path / 'answers-part1.csv').write_text(content)
    (tmp_path / 'answers-part2.csv').write_text(content)
    with pytest.raises(ValueError, match='Duplicate question'):
        load_answers(tmp_path)


def test_aggregate_counts_failures_and_reports_quality_denominators():
    rows = [{'status': status, 'elapsed_seconds': str(seconds), 'actual_route': 'analysis',
             'tool_calls': '1', 'tool_failures': '0', 'llm_calls': '2',
             'input_tokens': '10', 'output_tokens': '5'} for status, seconds in [('ok', 2), ('error', 8)]]
    grades = [{'category': 'Drought', 'evaluation_status': 'scored',
               'answer_relevancy': 0.0, 'appropriateness': 1.0, 'faithfulness': None},
              {'category': 'Drought', 'evaluation_status': 'not_scored',
               'answer_relevancy': None, 'appropriateness': None, 'faithfulness': None}]
    summary = aggregate(rows, grades)
    assert summary['completion_rate'] == .5
    assert summary['quality']['answer_relevancy'] == {'mean': 0.0, 'n': 1}
    assert summary['quality']['faithfulness'] == {'mean': None, 'n': 0}
    assert summary['latency_seconds']['p50'] == 5
