"""Resumable CSV runs of the existing routed LangGraph workflow.

Each question runs in a fresh process, giving timeouts a real process boundary.
Successful answers are not rerun on resume. Trace files retain earlier attempts.
"""
import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import csv
from datetime import UTC, datetime
from decimal import Decimal
import hashlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import tempfile
from time import monotonic
from uuid import uuid4

from ai_drought_agent.app.evaluation.telemetry import EvaluationCallback, load_prices, read_events, summarize


ROOT = Path(__file__).resolve().parents[4]
METRIC_FIELDS = ["llm_calls", "llm_calls_succeeded", "llm_calls_failed", "llm_calls_incomplete",
                 "input_tokens", "output_tokens", "total_tokens", "cached_input_tokens", "cache_creation_tokens", "reasoning_output_tokens", "usage_status",
                 "estimated_cost_usd", "known_cost_usd", "cost_status", "tool_calls", "tools_used",
                 "tool_counts", "tool_failures", "skills_used", "nodes_visited", "llm_details"]
RESULT_FIELDS = ["input_row_number", "question_hash", "answer", "status", "error", "actual_route",
                 "attempts", "elapsed_seconds", "finished_at", "context_row_numbers", *METRIC_FIELDS,
                 "trace_directory", "response_json_path"]


def _json(path, payload):
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _safe_error(exc):
    message = str(exc)
    try:
        from ai_drought_agent.app.config.settings import settings
        from sqlalchemy.engine import make_url
        secrets = [value.get_secret_value() for value in vars(settings).values() if hasattr(value, "get_secret_value")]
        secrets += [settings.database_url, make_url(settings.database_url).password]
        for secret in sorted((s for s in secrets if s), key=len, reverse=True):
            message = message.replace(secret, "[REDACTED]")
    except Exception:
        pass
    message = re.sub(r"(\w+://)[^\s/@:]+:[^\s/@]+@", r"\1[REDACTED]@", message)
    return f"{type(exc).__name__}: {message[:2000]}"


def _answer(state):
    answer = state.get("chat_answer") or {}
    if answer.get("content"):
        return answer["content"]
    for message in reversed(state.get("messages", [])):
        if getattr(message, "type", None) == "ai":
            text = getattr(message, "text", "")
            text = text() if callable(text) else text
            if text:
                return str(text)
    raise RuntimeError("The workflow finished without an assistant answer.")


def graph_worker(task, directory, recursion_limit):
    directory = Path(directory)
    os.chdir(ROOT)  # Settings use the project's .env, even when launched elsewhere.
    with (directory / "worker.log").open("w", encoding="utf-8") as log, redirect_stdout(log), redirect_stderr(log):
        tracker = EvaluationCallback(directory / "events.jsonl")
        callbacks = [tracker]
        if os.getenv('EVALUATION_CAPTURE_EVIDENCE') == '1':
            from ai_drought_agent.app.evaluation.evidence import EvidenceCallback
            evidence = EvidenceCallback(directory / 'evidence.jsonl')
            evidence.capture_direct_visualization_tools()
            callbacks.append(evidence)
        tracker.emit("attempt_start")
        result = {"answer": "", "status": "error", "error": "", "actual_route": ""}
        try:
            from ai_drought_agent.app.graph.workflow import graph
            inputs = {"messages": [*task["history"], {"role": "user", "content": task["question"]}]}
            config = {"configurable": {"thread_id": f"batch-{uuid4()}"}, "callbacks": callbacks,
                      "recursion_limit": recursion_limit, "tags": ["csv-evaluation"]}
            for namespace, mode, payload in graph.stream(inputs, config=config, stream_mode=["custom", "updates"], subgraphs=True):
                if mode == "custom":
                    tracker.activity(payload, namespace)
                elif mode == "updates" and not namespace and isinstance(payload, dict):
                    for node, update in payload.items():
                        if not node.startswith("__"):
                            tracker.emit("node", name=node)
                        if isinstance(update, dict) and update.get("route") is not None:
                            route = update["route"]
                            result["actual_route"] = getattr(route, "route", None) or (route.get("route", "") if isinstance(route, dict) else str(route))
            state = graph.get_state(config).values
            result.update(answer=_answer(state), status="ok")
            result["structured_answers"] = {key: state[key] for key in (
                "chat_answer", "analysis_answer", "research_answer", "visualization_answer"
            ) if state.get(key) is not None}
        except Exception as exc:
            result["error"] = _safe_error(exc)
            tracker.emit("attempt_error", error_type=type(exc).__name__)
        finally:
            result["context_row_numbers"] = task["context_row_numbers"]
            _json(directory / "response.json", result)
            tracker.emit("attempt_finished", status=result["status"])


def run_question(task, directory, *, timeout=300, recursion_limit=80, worker=graph_worker):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    process = multiprocessing.get_context("spawn").Process(target=worker, args=(task, str(directory), recursion_limit))
    started = monotonic()
    result = None
    try:
        process.start()
        last_report = started
        while process.is_alive():
            remaining = timeout - (monotonic() - started)
            if remaining <= 0:
                result = {"status": "timeout", "answer": "", "error": f"Question exceeded {timeout:g} seconds; worker stopped."}
                break
            process.join(min(.25, remaining))
            if monotonic() - last_report >= 15:
                metrics = summarize(read_events(directory / "events.jsonl"))
                print(f"  {monotonic() - started:.0f}s · {metrics['llm_calls']} LLM calls · {metrics['tool_calls']} tool calls", flush=True)
                last_report = monotonic()
    except KeyboardInterrupt:
        result = {"status": "interrupted", "answer": "", "error": "Interrupted by user."}
    finally:
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
                process.join(5)
                if process.is_alive():
                    process.kill()
                    process.join(5)
            else:
                process.join()
            process.close()
    if result is None:
        try:
            result = json.loads((directory / "response.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            result = {"status": "error", "answer": "", "error": "Worker exited without a response. See worker.log."}
    result["elapsed_seconds"] = round(monotonic() - started, 3)
    return result


def read_input(path, question_column="question"):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        if not fields or question_column not in fields or len(set(fields)) != len(fields):
            raise ValueError(f"Input needs unique headers including {question_column!r}.")
        if set(fields) & set(RESULT_FIELDS):
            raise ValueError("Input already has evaluation columns. Use the original questions CSV.")
        rows = list(reader)
    if not rows or any(None in row or any(v is None for v in row.values()) for row in rows):
        raise ValueError("Input must have data rows with the same number of cells as headers.")
    return fields, rows


def fingerprint(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def write_results(path, fields, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=path.stem + "-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=[*fields, *RESULT_FIELDS], extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({key: json.dumps(value, ensure_ascii=False, separators=(",", ":")) if isinstance(value, (list, dict)) else value for key, value in row.items()})
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if Path(temporary).exists():
            Path(temporary).unlink()


def row_metrics(directory, prices):
    events = []
    for file in sorted(Path(directory).glob("attempt-*/events.jsonl")):
        events.extend(read_events(file))
    return summarize(events, prices)


def initial_results(input_rows, output, fields, resume):
    rows = [{**row, **dict.fromkeys(RESULT_FIELDS, ""), "status": "pending", "attempts": 0,
             "input_row_number": index, "question_hash": fingerprint(row)} for index, row in enumerate(input_rows, 1)]
    if not resume:
        return rows
    with output.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != [*fields, *RESULT_FIELDS]:
            raise ValueError("Existing result headers differ; use a new output file.")
        previous = list(reader)
    if len(previous) != len(rows):
        raise ValueError("The input row count changed; use a new output file.")
    for index, prior in enumerate(previous):
        if prior["question_hash"] != rows[index]["question_hash"] or prior["input_row_number"] != str(index + 1):
            raise ValueError(f"Input row {index + 1} changed; use a new output file.")
        rows[index].update(prior)
    return rows


def run_batch(args, *, execute=run_question):
    source, output = args.input.resolve(), args.output.resolve()
    if source == output:
        raise ValueError("Output must differ from the input CSV.")
    fields, original = read_input(source, args.question_column)
    if args.context == "category" and "category" not in fields:
        raise ValueError("Category context needs a category column in the input CSV.")
    selected = [i for i, row in enumerate(original) if (not args.category or row.get("category", "") in args.category)
                and (not args.ids or row.get("question_id", str(i + 1)) in args.ids)]
    if not selected:
        raise ValueError("No questions match the requested categories/IDs.")
    prices = load_prices(args.prices)
    if args.dry_run:
        selected = selected[:args.limit] if args.limit else selected
        print(f"Dry run: {len(selected)} questions selected from {len(original)}; no models or tools will run.")
        for index in selected[:5]:
            print(f"  {original[index].get('question_id', index + 1)}: {original[index][args.question_column]}")
        return 0
    if args.reprice_only and not args.resume:
        raise ValueError("--reprice-only requires --resume.")
    if args.resume and not output.is_file():
        raise ValueError("No results file exists to resume.")
    if output.exists() and not args.resume and not args.overwrite:
        raise ValueError("Output already exists. Use --resume or choose a new output path.")
    log_root = output.with_suffix(".logs")
    if log_root.exists() and not args.resume:
        # Preserve older traces when explicitly starting a new evaluation output.
        log_root = output.parent / f"{output.stem}-{uuid4().hex[:8]}.logs"
    rows = initial_results(original, output, fields, args.resume)
    for row in rows:
        if int(row["attempts"] or 0):
            directory = Path(row["trace_directory"])
            if not directory.is_dir() or len(list(directory.glob("attempt-*"))) < int(row["attempts"]):
                raise ValueError("Previous attempt logs are missing. Keep the logs directory with its CSV or use a new output.")
            row.update(row_metrics(directory, prices))
    pending = [index for index in selected if rows[index]["status"] != "ok"]
    if args.limit:
        pending = pending[:args.limit]
    if args.reprice_only:
        pending = []
    write_results(output, fields, rows)
    interrupted = False
    for position, index in enumerate(pending, 1):
        row = rows[index]
        question = original[index][args.question_column]
        print(f"[{position}/{len(pending)}] {original[index].get('question_id', index + 1)} ({original[index].get('category', '')}): {question}", flush=True)
        eligible = [i for i in range(index) if rows[i]["status"] == "ok" and original[i].get("category") == original[index].get("category")]
        context_rows = eligible[-args.history_turns:] if args.context == "category" and args.history_turns else []
        history = [message for i in context_rows for message in (
            {"role": "user", "content": original[i][args.question_column]}, {"role": "assistant", "content": rows[i]["answer"]}
        )]
        directory = Path(row["trace_directory"]) if row["trace_directory"] else log_root / f"row-{index + 1:06d}"
        attempt = max(int(row["attempts"] or 0), len(list(directory.glob("attempt-*")))) + 1
        attempt_dir = directory / f"attempt-{attempt:03d}"
        attempt_dir.mkdir(parents=True, exist_ok=False)
        row.update(status="running", attempts=attempt, trace_directory=str(directory))
        write_results(output, fields, rows)  # A parent crash cannot silently lose the started attempt.
        task = {"question": question, "history": history, "context_row_numbers": [i + 1 for i in context_rows]}
        if not question.strip():
            result = {"status": "invalid", "answer": "", "error": "Question is empty.", "elapsed_seconds": 0}
        else:
            result = execute(task, attempt_dir, timeout=args.timeout, recursion_limit=args.recursion_limit)
        row.update({key: result.get(key, "") for key in ("status", "answer", "error", "actual_route")})
        row["elapsed_seconds"] = round(float(row["elapsed_seconds"] or 0) + result.get("elapsed_seconds", 0), 3)
        row["finished_at"] = datetime.now(UTC).isoformat()
        row["context_row_numbers"] = task["context_row_numbers"]
        row["response_json_path"] = str(attempt_dir / "response.json")
        _json(row["response_json_path"], result)
        row.update(row_metrics(directory, prices))
        write_results(output, fields, rows)
        cost = row["estimated_cost_usd"]
        print(f"  {row['status']} · {row['llm_calls']} LLM calls · {row['tool_calls']} tools · input={row['input_tokens']} output={row['output_tokens']} · estimated USD={cost if cost is not None else 'unknown/incomplete'}", flush=True)
        if row["status"] == "interrupted":
            interrupted = True
            break
    costs = [row.get("estimated_cost_usd") for row in rows if row["status"] != "pending"]
    totals = {"questions": len(rows), "statuses": dict(Counter(row["status"] for row in rows)),
              "llm_calls": sum(int(row.get("llm_calls") or 0) for row in rows),
              "reported_input_tokens": sum(int(row.get("input_tokens") or 0) for row in rows),
              "reported_output_tokens": sum(int(row.get("output_tokens") or 0) for row in rows),
              "estimated_cost_usd": str(sum((Decimal(str(c)) for c in costs), Decimal(0))) if all(c not in (None, "") for c in costs) else None,
              "known_cost_usd": str(sum((Decimal(str(row.get("known_cost_usd") or 0)) for row in rows), Decimal(0))),
              "exclusions": ["Embedding usage", "External API/search fees", "Service-side model calls", "Unreported provider-internal retries"]}
    _json(output.with_suffix(".summary.json"), totals)
    print(f"Saved {output}", flush=True)
    if interrupted:
        return 130
    return 1 if any(rows[index]["status"] not in {"ok", "pending"} for index in selected) else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run question CSV through the existing agent graph and save answers, tools, usage and estimated costs.")
    parser.add_argument("input", nargs="?", type=Path, default=ROOT / "system-test-questions-200.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/system-tests/system-test-results.csv")
    parser.add_argument("--question-column", default="question")
    parser.add_argument("--category", action="append", help="Exact category; repeat to select more than one")
    parser.add_argument("--ids", nargs="+", help="Question IDs to run")
    parser.add_argument("--limit", type=int, help="Maximum new/retried questions in this invocation")
    parser.add_argument("--timeout", type=float, default=300, help="Hard timeout per question in seconds (default: 300)")
    parser.add_argument("--recursion-limit", type=int, default=80)
    parser.add_argument("--prices", type=Path, help="JSON prices per million tokens, keyed by exact model ID")
    parser.add_argument("--context", choices=["independent", "category"], default="independent")
    parser.add_argument("--history-turns", type=int, default=3, help="Prior successful turns to replay in category context mode")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true", help="Skip successful rows; retry others, retaining prior usage")
    mode.add_argument("--overwrite", action="store_true", help="Start fresh; old log directories are preserved")
    parser.add_argument("--reprice-only", action="store_true", help="With --resume, recalculate logged costs without any agent calls")
    parser.add_argument("--dry-run", action="store_true", help="Validate and list selected questions without model or tool calls")
    args = parser.parse_args(argv)
    if (args.limit is not None and args.limit < 1) or not math.isfinite(args.timeout) or args.timeout <= 0 or not 0 <= args.history_turns <= 25 or args.recursion_limit < 1:
        parser.error("Use a positive limit, timeout and recursion limit, and 0–25 history turns.")
    try:
        return run_batch(args)
    except KeyboardInterrupt:
        print("\nInterrupted. Progress is saved; rerun with --resume.", flush=True)
        return 130
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
