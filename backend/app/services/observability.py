"""Model-call timing, provider cache hits and optional Langfuse tracing.

Langfuse is enabled only when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set and
the `langfuse` package is installed; otherwise tracing is a no-op.
"""
import os
import json
import re
import time
import math
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache


@lru_cache(maxsize=1)
def _langfuse_handler():
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    try:
        from langfuse.langchain import CallbackHandler  # langfuse >= 3
    except ImportError:
        try:
            from langfuse.callback import CallbackHandler  # langfuse 2.x
        except ImportError:
            print("⚠️ 已配置 Langfuse 密钥，但未安装 langfuse 包，跳过链路追踪")
            return None
    return CallbackHandler()


def tracing_callbacks() -> list:
    handler = _langfuse_handler()
    return [handler] if handler else []


_usage: ContextVar[dict | None] = ContextVar("model_usage", default=None)


@contextmanager
def usage_scope(*, attempt=1, queue_seconds=None, merge_parent=False):
    """Collect model-call totals for the enclosed work (used by the eval harness)."""
    parent = _usage.get()
    totals = {"calls": 0, "failed_calls": 0, "seconds": 0.0, "prompt": 0, "cached": 0,
              "completion": 0, "prompt_known": 0, "completion_known": 0, "cached_known": 0,
              "events": {}, "phases": {}, "_models": [], "_phases": [],
              "_started": time.monotonic(), "_attempt": attempt, "_queue": queue_seconds}
    token = _usage.set(totals)
    try:
        yield totals
    finally:
        _usage.reset(token)
        if merge_parent and parent is not None:
            for key in ('calls', 'failed_calls', 'seconds', 'prompt', 'cached', 'completion',
                        'prompt_known', 'completion_known', 'cached_known'):
                parent[key] += totals[key]
            for field in ('events', 'phases'):
                for key, value in totals[field].items():
                    parent[field][key] = parent[field].get(key, 0) + value


@contextmanager
def phase_scope(name):
    """Top-level phases only; model/provider timings can overlap these phases."""
    totals = _usage.get()
    if totals is None:
        yield
        return
    entry = (name, time.monotonic())
    totals['_phases'].append(entry)
    try:
        yield
    finally:
        totals['_phases'].remove(entry)
        totals['phases'][name] = totals['phases'].get(name, 0) + time.monotonic() - entry[1]


def usage_snapshot():
    """Numeric attempt summary only: no prompts, model endpoints, keys or POIs."""
    totals = _usage.get()
    if totals is None:
        return None
    instant = time.monotonic()
    phases = dict(totals['phases'])
    for name, started in totals['_phases']:
        phases[name] = phases.get(name, 0) + instant - started
    model = {'calls': totals['calls'], 'failed_calls': totals['failed_calls'],
             'in_flight': len(totals['_models']),
             'seconds': round(totals['seconds'] + sum(instant-t for t in totals['_models']), 3)}
    for public, field in (('input_tokens', 'prompt'), ('output_tokens', 'completion'), ('cached_tokens', 'cached')):
        known = totals[field + '_known']
        model[public] = totals[field] if known == totals['calls'] else None
        model['reported_' + public] = totals[field]
        model[public + '_reported_calls'] = known
    return {'schema_version': 1, 'scope': 'attempt', 'attempt': totals['_attempt'],
            'processing_seconds': round(instant-totals['_started'], 3),
            'queue_seconds': round(totals['_queue'], 3) if totals['_queue'] is not None else None, 'model': model,
            'phases': {key: round(value, 3) for key, value in phases.items()},
            'events': {key: round(value, 3) for key, value in sorted(totals['events'].items())[:80]}}


def record_event(name: str, value: float = 1):
    """Numeric counters only; never collect keys, locations, prompts or URLs."""
    totals = _usage.get()
    if (totals is not None and re.fullmatch(r'[a-zA-Z0-9_]{1,80}', name)
            and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)):
        events = totals['events']
        events[name] = events.get(name, 0) + value


def _log_usage(message, started: float, *, failed=False) -> None:
    usage = (getattr(message, "response_metadata", None) or {}).get("token_usage") or {}
    meta = getattr(message, "usage_metadata", None) or {}
    def count(*values):
        return next((value for value in values if isinstance(value, int) and not isinstance(value, bool) and value >= 0), None)
    prompt = count(usage.get("prompt_tokens"), meta.get("input_tokens"))
    completion = count(usage.get("completion_tokens"), meta.get("output_tokens"))
    # DeepSeek reports prefix-cache hits as prompt_cache_hit_tokens.
    hit = count(usage.get("prompt_cache_hit_tokens"), (meta.get("input_token_details") or {}).get("cache_read"))
    cache = f"，缓存命中 {hit}" if hit is not None else ""
    totals = _usage.get()
    if totals is not None:
        totals['failed_calls'] += int(failed)
        totals["seconds"] += time.monotonic() - started
        for key, value in (('prompt', prompt), ('cached', hit), ('completion', completion)):
            if value is not None:
                totals[key] += value
                totals[key + '_known'] += 1
    print(f"   ⏱️ 模型调用 {time.monotonic() - started:.1f}s，输入 {prompt if prompt is not None else '未知'}{cache}，输出 {completion if completion is not None else '未知'}", flush=True)


class DayStream:
    """Track offsets into the accumulated stream, keeping incomplete objects private."""
    _dates = re.compile(r'"date"\s*:')
    _array = re.compile(r'"days"\s*:\s*\[')
    _next = re.compile(r'\s*,?\s*')
    _decoder = json.JSONDecoder()

    def __init__(self):
        self.count = self.date_offset = self.scanned = 0
        self.cursor = None
        self.finished = False

    def progress(self, text):
        # Only a new colon can complete a date key. Keep the last partial key.
        if ':' in text[self.scanned:]:
            for match in self._dates.finditer(text, self.date_offset):
                self.count += 1
                self.date_offset = match.end()
            self.date_offset = max(self.date_offset, text.rfind(':') + 1)
        self.scanned = len(text)
        return self.count

    def completed(self, text):
        if self.finished:
            return
        if self.cursor is None:
            start = self._array.search(text)
            if not start:
                return
            self.cursor = start.end()
        while True:
            pos = self._next.match(text, self.cursor).end()
            if pos >= len(text):
                return
            if text[pos] != '{':
                self.finished = True
                return
            try:
                day, self.cursor = self._decoder.raw_decode(text, pos)
            except ValueError:
                return
            yield day


async def call_model(model, messages, progress=None, *, first_day=None, day_ready=None):
    """Invoke the model; when progress is given, stream and report each itinerary day as it is written."""
    started = time.monotonic()
    totals = _usage.get()
    if totals is not None:
        totals['calls'] += 1
        totals['_models'].append(started)
    response = None
    try:
        response = await _invoke_model(model, messages, progress, first_day, day_ready)
        return response
    finally:
        if totals is not None:
            totals['_models'].remove(started)
        _log_usage(response, started, failed=response is None)


async def _invoke_model(model, messages, progress=None, first_day=None, day_ready=None):
    if progress is None or not hasattr(model, "astream"):
        response = await model.ainvoke(messages)
        return response
    full = None
    stream = DayStream()
    days_seen = 0
    async for chunk in model.astream(messages):
        full = chunk if full is None else full + chunk
        content = full.content if isinstance(full.content, str) else ""
        if (day_ready or first_day) and isinstance(chunk.content, str) and '}' in chunk.content:
            for day in stream.completed(content):
                if first_day:
                    await first_day(day)
                    first_day = None
                if day_ready:
                    await day_ready(day)
        days = stream.progress(content)
        if days > days_seen:
            days_seen = days
            await progress(f"正在写出行程：第 {days} 天")
    from langchain_core.messages import AIMessage
    if full is None:
        return AIMessage(content="")
    response = AIMessage(
        content=full.content, tool_calls=full.tool_calls, id=full.id,
        response_metadata=full.response_metadata, usage_metadata=full.usage_metadata,
    )
    return response
