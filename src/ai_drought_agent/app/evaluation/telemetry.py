"""LangChain callbacks and replayable, content-free usage/tool accounting."""
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
from threading import RLock
from time import monotonic

from langchain_core.callbacks import BaseCallbackHandler


def read_events(path):
    if not Path(path).is_file():
        return []
    result = []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue  # A killed worker may leave one incomplete final line.
        if isinstance(event, dict):
            result.append(event)
    return result


def reported_usage(response):
    """Prefer standardized AIMessage usage; do not count it again from llm_output."""
    generations = getattr(response, "generations", []) or []
    message = getattr(generations[0][0], "message", None) if generations and generations[0] else None
    metadata = getattr(message, "response_metadata", {}) or {}
    usage = getattr(message, "usage_metadata", None)
    model = metadata.get("model_name") or metadata.get("model")
    if usage:
        return {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
                "cached_input_tokens": (usage.get("input_token_details") or {}).get("cache_read", 0),
                "cache_creation_tokens": (usage.get("input_token_details") or {}).get("cache_creation", 0),
                "reasoning_output_tokens": (usage.get("output_token_details") or {}).get("reasoning", 0)}, model
    output = getattr(response, "llm_output", {}) or {}
    raw = metadata.get("token_usage") or output.get("token_usage") or output.get("usage") or {}
    model = model or output.get("model_name") or output.get("model")
    cached = raw.get("cache_read_input_tokens", (raw.get("prompt_tokens_details") or {}).get("cached_tokens", 0))
    created = raw.get("cache_creation_input_tokens", 0)
    incoming = raw.get("prompt_tokens", raw.get("input_tokens"))
    # Anthropic raw input_tokens excludes cache reads/writes; standardized usage includes them.
    if incoming is not None and "prompt_tokens" not in raw and ("cache_read_input_tokens" in raw or "cache_creation_input_tokens" in raw):
        incoming += cached + created
    return {"input_tokens": incoming, "output_tokens": raw.get("completion_tokens", raw.get("output_tokens")),
            "cached_input_tokens": cached, "cache_creation_tokens": created,
            "reasoning_output_tokens": (raw.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)}, model


class EvaluationCallback(BaseCallbackHandler):
    """Record names, lifecycles and reported usage, never prompts/tool arguments/results."""
    run_inline = True
    raise_error = True

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.started = {}

    def emit(self, kind, **fields):
        event = {"event": kind, "timestamp": datetime.now(UTC).isoformat(), **fields}
        with self.lock, self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
            stream.flush()

    def _model_start(self, serialized, run_id, metadata, kwargs):
        params = kwargs.get("invocation_params") or {}
        values = (serialized or {}).get("kwargs") or {}
        metadata = metadata or {}
        model = metadata.get("ls_model_name") or params.get("model") or params.get("model_name") or values.get("model") or values.get("model_name") or "unknown"
        with self.lock:
            self.started[str(run_id)] = monotonic()
            self.emit("llm_start", run_id=str(run_id), model=str(model))

    def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        self._model_start(serialized, run_id, metadata, kwargs)

    def on_llm_start(self, serialized, prompts, *, run_id, metadata=None, **kwargs):
        self._model_start(serialized, run_id, metadata, kwargs)

    def on_llm_end(self, response, *, run_id, **kwargs):
        usage, model = reported_usage(response)
        started = self.started.get(str(run_id))
        self.emit("llm_end", run_id=str(run_id), model=model, usage=usage,
                  elapsed_seconds=round(monotonic() - started, 3) if started is not None else None)

    def on_llm_error(self, error, *, run_id, **kwargs):
        usage, model = reported_usage(kwargs.get("response"))
        self.emit("llm_error", run_id=str(run_id), model=model, usage=usage, error_type=type(error).__name__)

    def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        self.emit("tool_start", run_id=str(run_id), name=(serialized or {}).get("name") or kwargs.get("name") or "unknown", transport="langchain")

    def on_tool_end(self, output, *, run_id, **kwargs):
        self.emit("tool_end", run_id=str(run_id))

    def on_tool_error(self, error, *, run_id, **kwargs):
        self.emit("tool_error", run_id=str(run_id), error_type=type(error).__name__)

    def activity(self, payload, namespace=()):
        if not isinstance(payload, dict):
            return
        kind = payload.get("activity")
        if kind == "tool" and payload.get("transport") == "mcp_direct":
            self.emit("tool_" + payload.get("phase", "start"), run_id=payload["call_id"],
                      name=payload["tool"], transport="mcp_direct")
        elif kind == "skill":
            self.emit("skill", name=payload.get("skill", "unknown"))
        elif kind != "tool":
            self.emit("activity", name=kind, namespace=[part.partition(":")[0] for part in namespace])


RATE_KEYS = ("input_per_million", "output_per_million", "cached_input_per_million", "cache_creation_per_million")


def load_prices(path=None):
    if path is None:
        return {}
    payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if payload.get("currency", "USD") != "USD" or not isinstance(payload.get("models"), dict):
        raise ValueError("Pricing must have currency USD and a models object.")
    for model, prices in payload["models"].items():
        if not isinstance(prices, dict):
            raise ValueError(f"Invalid pricing for {model}")
        for key in RATE_KEYS:
            value = prices.get(key)
            if value is not None:
                try:
                    rate = Decimal(str(value))
                except InvalidOperation:
                    raise ValueError(f"Invalid {key} for {model}") from None
                if not rate.is_finite() or rate < 0:
                    raise ValueError(f"{key} for {model} must be finite and nonnegative.")
    return payload["models"]


def price_call(call, prices):
    rates = prices.get(call["model"], prices.get(call.get("requested_model"), {}))
    usage = call.get("usage", {})
    incoming, outgoing = usage.get("input_tokens"), usage.get("output_tokens")
    cached, created = usage.get("cached_input_tokens", 0) or 0, usage.get("cache_creation_tokens", 0) or 0
    known = Decimal(0)
    missing = []
    if any(value is not None and (not isinstance(value, int) or value < 0) for value in (incoming, outgoing, cached, created)):
        return None, known, ["invalid_usage"]
    if incoming is None:
        missing.append("input_usage")
    if outgoing is None:
        missing.append("output_usage")
    if incoming is not None and (incoming < 0 or cached < 0 or created < 0 or cached + created > incoming):
        return None, known, ["invalid_usage"]
    components = [(max(0, incoming - cached - created) if incoming is not None else None, "input_per_million"),
                  (cached, "cached_input_per_million"), (created, "cache_creation_per_million"),
                  (outgoing, "output_per_million")]
    for tokens, key in components:
        if tokens is None or tokens == 0:
            continue
        if rates.get(key) is None:
            missing.append(key)
        else:
            known += Decimal(str(tokens)) * Decimal(str(rates[key])) / Decimal(1000000)
    if call["status"] == "running":
        missing.append("unfinished_call")
    return (None if missing else known), known, missing


def summarize(events, prices=None):
    calls, tools, skills, nodes = {}, {}, set(), []
    for event in events:
        kind, run_id = event.get("event"), event.get("run_id")
        if kind == "llm_start":
            calls.setdefault(run_id, {"run_id": run_id, "model": event["model"], "requested_model": event["model"], "status": "running", "usage": {}})
        elif kind in {"llm_end", "llm_error"}:
            call = calls.setdefault(run_id, {"run_id": run_id, "model": "unknown", "requested_model": "unknown"})
            call.update(status="ok" if kind == "llm_end" else "error", usage=event.get("usage") or {})
            call["elapsed_seconds"] = event.get("elapsed_seconds")
            if event.get("model"):
                call["model"] = event["model"]
        elif kind == "tool_start":
            tools.setdefault(run_id, {"name": event["name"], "status": "running", "transport": event.get("transport")})
        elif kind in {"tool_end", "tool_error"} and run_id in tools:
            tools[run_id]["status"] = "ok" if kind == "tool_end" else "error"
        elif kind == "skill":
            skills.add(event["name"])
        elif kind == "node":
            nodes.append(event["name"])
    known_cost = Decimal(0)
    complete_cost = True
    for call in calls.values():
        cost, known, missing = price_call(call, prices or {})
        call.update(estimated_cost_usd=str(cost) if cost is not None else None, cost_missing=missing)
        known_cost += known
        complete_cost &= cost is not None
    def total(field):
        values = [call.get("usage", {}).get(field) for call in calls.values()]
        known = [v for v in values if v is not None]
        return sum(known) if known else (0 if not calls else None)
    with_usage = sum(c.get("usage", {}).get("input_tokens") is not None and c.get("usage", {}).get("output_tokens") is not None for c in calls.values())
    statuses = Counter(call["status"] for call in calls.values())
    incoming, outgoing = total("input_tokens"), total("output_tokens")
    return {"llm_calls": len(calls), "llm_calls_succeeded": statuses["ok"], "llm_calls_failed": statuses["error"],
            "llm_calls_incomplete": statuses["running"], "input_tokens": total("input_tokens"), "output_tokens": total("output_tokens"),
            "total_tokens": (incoming or 0) + (outgoing or 0) if incoming is not None or outgoing is not None else None,
            "cached_input_tokens": total("cached_input_tokens"), "cache_creation_tokens": total("cache_creation_tokens"), "reasoning_output_tokens": total("reasoning_output_tokens"),
            "usage_status": "no_calls_observed" if not calls else "complete" if with_usage == len(calls) else "partial" if with_usage else "unreported",
            "estimated_cost_usd": str(known_cost) if complete_cost else None, "known_cost_usd": str(known_cost),
            "cost_status": "estimated" if complete_cost and calls else "no_calls_observed" if not calls else "incomplete",
            "tool_calls": len(tools), "tools_used": sorted({t["name"] for t in tools.values()}),
            "tool_counts": dict(Counter(t["name"] for t in tools.values())), "tool_failures": sum(t["status"] == "error" for t in tools.values()),
            "skills_used": sorted(skills), "nodes_visited": nodes, "llm_details": list(calls.values())}
