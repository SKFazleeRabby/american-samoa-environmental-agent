import asyncio
import csv
from decimal import Decimal
import json
from pathlib import Path
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import MessagesState
from langgraph.checkpoint.memory import MemorySaver

from ai_drought_agent.app.evaluation.batch import main, run_batch, run_question
from ai_drought_agent.app.evaluation.telemetry import EvaluationCallback, load_prices, read_events, summarize
from ai_drought_agent.app.graph.activity import direct_tool_activity


PRICES = {"test-model": {"input_per_million": 2, "output_per_million": 4, "cached_input_per_million": 1}}


def completed(tracker, *, usage=None, run_id=None):
    run_id = run_id or uuid4()
    tracker.on_chat_model_start({}, [], run_id=run_id, metadata={"ls_model_name": "test-model"})
    message = AIMessage(content="answer", response_metadata={"model_name": "test-model"}, usage_metadata=usage)
    tracker.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]], llm_output={"token_usage": {"prompt_tokens": 9999, "completion_tokens": 9999}}), run_id=run_id)
    return run_id


def test_usage_cache_reasoning_and_no_double_counting(tmp_path):
    tracker = EvaluationCallback(tmp_path / "events.jsonl")
    completed(tracker, usage={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                              "input_token_details": {"cache_read": 40}, "output_token_details": {"reasoning": 5}})
    metrics = summarize(read_events(tracker.path), PRICES)
    assert metrics["llm_calls"] == 1
    assert metrics["input_tokens"] == 100 and metrics["output_tokens"] == 20
    assert metrics["total_tokens"] == 120  # Reasoning is already included in output.
    assert metrics["cached_input_tokens"] == 40 and metrics["reasoning_output_tokens"] == 5
    assert Decimal(metrics["estimated_cost_usd"]) == Decimal("0.00024")


def test_unreported_usage_and_unpriced_models_are_not_zero_cost(tmp_path):
    tracker = EvaluationCallback(tmp_path / "events.jsonl")
    completed(tracker, usage={"input_tokens": 0, "output_tokens": 10, "total_tokens": 10})
    no_prices = summarize(read_events(tracker.path))
    assert no_prices["estimated_cost_usd"] is None
    assert no_prices["input_tokens"] == 0
    tracker.on_chat_model_start({}, [], run_id=uuid4(), metadata={"ls_model_name": "test-model"})
    metrics = summarize(read_events(tracker.path), PRICES)
    assert metrics["llm_calls_incomplete"] == 1 and metrics["usage_status"] == "partial"
    assert metrics["estimated_cost_usd"] is None
    assert Decimal(metrics["known_cost_usd"]) == Decimal("0.00004")


def test_raw_usage_fallback_failed_calls_and_truncated_trace(tmp_path):
    tracker = EvaluationCallback(tmp_path / "events.jsonl")
    first, failed = uuid4(), uuid4()
    tracker.on_llm_start({}, ["not recorded"], run_id=first, metadata={"ls_model_name": "test-model"})
    response = LLMResult(generations=[], llm_output={"model_name": "test-model", "token_usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    tracker.on_llm_end(response, run_id=first)
    tracker.on_llm_end(response, run_id=first)  # Replayed completion must not double count.
    tracker.on_chat_model_start({}, [], run_id=failed, metadata={"ls_model_name": "test-model"})
    tracker.on_llm_error(RuntimeError("sensitive contents"), run_id=failed)
    with tracker.path.open("a", encoding="utf-8") as stream:
        stream.write('{"event":')
    metrics = summarize(read_events(tracker.path), PRICES)
    assert metrics["llm_calls"] == 2 and metrics["input_tokens"] == 10
    assert metrics["llm_calls_failed"] == 1
    assert metrics["estimated_cost_usd"] is None
    assert "sensitive contents" not in tracker.path.read_text()


def test_direct_and_langchain_tools_are_counted_once_without_arguments(tmp_path):
    tracker = EvaluationCallback(tmp_path / "events.jsonl")
    tool_id = uuid4()
    tracker.on_tool_start({"name": "list_stations"}, "secret tool input", run_id=tool_id)
    tracker.activity({"activity": "tool", "tool": "list_stations"})  # Middleware duplicate ignored.
    tracker.on_tool_end("secret tool output", run_id=tool_id)
    tracker.activity({"activity": "tool", "transport": "mcp_direct", "call_id": "direct", "tool": "get_observations", "phase": "start"})
    tracker.activity({"activity": "tool", "transport": "mcp_direct", "call_id": "direct", "tool": "get_observations", "phase": "error"})
    metrics = summarize(read_events(tracker.path))
    assert metrics["tool_calls"] == 2 and metrics["tool_failures"] == 1
    assert metrics["tools_used"] == ["get_observations", "list_stations"]
    assert "secret" not in tracker.path.read_text()


def test_callbacks_propagate_into_nested_sync_and_async_model_calls(tmp_path):
    model = FakeMessagesListChatModel(responses=[AIMessage(content="reply", response_metadata={"model_name": "test-model"},
                                                          usage_metadata={"input_tokens": 7, "output_tokens": 3, "total_tokens": 10})])
    def node(state):
        model.invoke("first")
        answer = asyncio.run(model.ainvoke("second"))
        call = direct_tool_activity("get_observations")
        direct_tool_activity("get_observations", "end", call)
        return {"messages": [answer]}
    builder = StateGraph(MessagesState)
    builder.add_node("work", node)
    builder.add_edge(START, "work")
    builder.add_edge("work", END)
    graph = builder.compile(checkpointer=MemorySaver())
    tracker = EvaluationCallback(tmp_path / "events.jsonl")
    for namespace, mode, payload in graph.stream({"messages": [{"role": "user", "content": "hi"}]}, config={"callbacks": [tracker], "configurable": {"thread_id": "test"}}, stream_mode=["custom", "updates"], subgraphs=True):
        if mode == "custom":
            tracker.activity(payload, namespace)
    metrics = summarize(read_events(tracker.path), PRICES)
    assert metrics["llm_calls"] == 2 and metrics["input_tokens"] == 14 and metrics["output_tokens"] == 6
    assert metrics["tool_counts"] == {"get_observations": 1}


@pytest.mark.parametrize("value", [-1, "NaN", "Infinity", "not a number"])
def test_invalid_prices_are_rejected(tmp_path, value):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps({"models": {"test-model": {"input_per_million": value}}}))
    with pytest.raises(ValueError):
        load_prices(path)


def arguments(tmp_path, **changes):
    source = tmp_path / "questions.csv"
    if not source.exists():
        with source.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerows([["question_id", "category", "question"], ["1", "Exploration", 'Show "rain", please'], ["2", "Exploration", "Now Afono"], ["3", "Drought", "Dry?"]])
    return SimpleNamespace(input=source, output=tmp_path / "results.csv", question_column="question", category=None,
                           ids=None, limit=None, timeout=2, recursion_limit=20, prices=None, context="independent",
                           history_turns=3, resume=False, overwrite=False, reprice_only=False, dry_run=False, **changes)


def fake_execute(task, directory, **kwargs):
    tracker = EvaluationCallback(Path(directory) / "events.jsonl")
    completed(tracker, usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})
    return {"status": "ok", "answer": 'Answer with "quotes", comma\nand newline', "error": "", "actual_route": "explore", "elapsed_seconds": .1}


def test_csv_preservation_resume_and_usage_across_failed_attempts(tmp_path):
    args = arguments(tmp_path)
    args.limit = 1
    assert run_batch(args, execute=fake_execute) == 0
    with args.output.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 and rows[1]["status"] == "pending"
    assert rows[0]["question"] == 'Show "rain", please'
    assert rows[0]["answer"] == 'Answer with "quotes", comma\nand newline'
    args.resume = True
    args.limit = None
    observed_history = []
    args.context = "category"
    def execute(task, directory, **kwargs):
        observed_history.append(task["history"])
        return fake_execute(task, directory, **kwargs)
    assert run_batch(args, execute=execute) == 0
    assert len(observed_history[0]) == 2 and observed_history[1] == []
    with args.output.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [r["status"] for r in rows] == ["ok"] * 3
    assert [r["llm_calls"] for r in rows] == ["1"] * 3
    assert run_batch(args, execute=lambda *a, **k: pytest.fail("Successful rows were rerun")) == 0


def test_retry_preserves_failed_attempt_costs_and_reprice_never_calls_agent(tmp_path):
    args = arguments(tmp_path)
    args.limit = 1
    def failed(task, directory, **kwargs):
        result = fake_execute(task, directory, **kwargs)
        result.update(status="error", answer="", error="failed after model returned")
        return result
    assert run_batch(args, execute=failed) == 1
    args.resume = True
    assert run_batch(args, execute=fake_execute) == 0
    with args.output.open(encoding="utf-8-sig", newline="") as stream:
        first = next(csv.DictReader(stream))
    assert first["llm_calls"] == "2" and first["input_tokens"] == "20" and first["attempts"] == "2"
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps({"currency": "USD", "models": PRICES}))
    args.prices = prices
    args.reprice_only = True
    assert run_batch(args, execute=lambda *a, **k: pytest.fail("Reprice called agent")) == 0
    with args.output.open(encoding="utf-8-sig", newline="") as stream:
        first = next(csv.DictReader(stream))
    assert Decimal(first["estimated_cost_usd"]) == Decimal("0.00008")


def test_dry_run_has_no_agent_calls_or_output(tmp_path):
    args = arguments(tmp_path)
    args.dry_run = True
    assert run_batch(args, execute=lambda *a, **k: pytest.fail("Dry run called agent")) == 0
    assert not args.output.exists()


def test_changed_inputs_and_overwriting_input_are_rejected(tmp_path):
    args = arguments(tmp_path)
    run_batch(args, execute=fake_execute)
    args.resume = True
    args.input.write_text(args.input.read_text(encoding="utf-8-sig").replace("Now Afono", "Different question"), encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        run_batch(args, execute=fake_execute)
    args.output = args.input
    with pytest.raises(ValueError, match="differ"):
        run_batch(args, execute=fake_execute)


def slow_worker(task, directory, recursion_limit):
    tracker = EvaluationCallback(Path(directory) / "events.jsonl")
    tracker.on_chat_model_start({}, [], run_id=uuid4(), metadata={"ls_model_name": "test-model"})
    time.sleep(30)


def test_timeout_terminates_worker_and_retains_partial_trace(tmp_path):
    started = time.monotonic()
    result = run_question({"question": "test", "history": []}, tmp_path / "attempt", timeout=2, worker=slow_worker)
    assert result["status"] == "timeout"
    assert time.monotonic() - started < 10
    # A slow Windows spawn can time out before imports; either way the worker is stopped.
    metrics = summarize(read_events(tmp_path / "attempt/events.jsonl"))
    assert metrics["llm_calls"] in {0, 1}
    if metrics["llm_calls"]:
        assert metrics["estimated_cost_usd"] is None


def test_cli_dry_run_without_provider_calls(tmp_path):
    args = arguments(tmp_path)
    assert main([str(args.input), "--dry-run", "--limit", "2"]) == 0
