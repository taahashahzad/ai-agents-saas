"""Request-local instrumentation. Only allowlisted metadata enters the trace."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from math import isfinite
import re
import logging
from threading import Thread
from time import perf_counter
from uuid import uuid4

from google.api_core import exceptions as firestore_errors
from openai import APITimeoutError, RateLimitError

from app.core.errors import AppError

_safe_identifier = re.compile(r"[A-Za-z0-9_.:@-]{1,160}", re.ASCII)
_encoder = None
logger = logging.getLogger(__name__)


def identifier(value):
    return value if isinstance(value, str) and _safe_identifier.fullmatch(value) else None


def millis(start):
    return round((perf_counter() - start) * 1000, 2)


def category(exc, fallback="execution_failed"):
    if isinstance(exc, (TimeoutError, APITimeoutError, firestore_errors.DeadlineExceeded)):
        return "timeout"
    if isinstance(exc, (RateLimitError, firestore_errors.ResourceExhausted)):
        return "rate_limit"
    if isinstance(exc, firestore_errors.GoogleAPICallError):
        return "firestore"
    if isinstance(exc, AppError):
        if (exc.code.startswith(("widget_", "session_")) or fallback == "widget_session") \
                and exc.status_code not in (401, 429) and exc.status_code < 500:
            return "widget_session"
        if exc.status_code in (401, 403):
            return "authentication" if exc.status_code == 401 else "authorization"
        if exc.status_code == 429:
            return "rate_limit"
        if exc.status_code < 500:
            return "request_rejected"
    return fallback


class Trace:
    def __init__(self, channel):
        self.id, self.channel = uuid4().hex, channel
        self.intelligence = []
        self.started = perf_counter()
        self.occurred_at = datetime.now(timezone.utc)
        self.identity = dict.fromkeys(("business_id", "agent_id", "conversation_id", "deployment_id"))
        self.db = None
        self.operations, self.retrievals, self.stages, self.errors = [], [], [], []
        self.failed = False
        self.http_status = None
        self.context_tokens = None
        self.context_supplied = None
        self.add_stage("request_received", self.started, duration=0)

    def add_stage(self, name, start, *, error=None, duration=None):
        self.stages.append({
            "name": name, "offset_ms": round((start - self.started) * 1000, 2),
            "duration_ms": millis(start) if duration is None else duration,
            "success": error is None, "error_category": error,
        })

    def report_error(self, error, operation, *, terminal=False):
        event = {"category": error, "operation": operation}
        if event not in self.errors:
            self.errors.append(event)
        self.failed |= terminal


current: ContextVar[Trace | None] = ContextVar("platform_trace", default=None)


def intelligence(decision, **metadata):
    trace = current.get()
    if trace is not None and len(trace.intelligence) < 20:
        trace.intelligence.append({"decision": decision, **metadata})


def bind(*, db=None, business_id=None, agent_id=None, conversation_id=None, deployment_id=None):
    trace = current.get()
    if trace is None:
        return
    if db is not None:
        trace.db = db
    for key, value in (("business_id", business_id), ("agent_id", agent_id),
                       ("conversation_id", conversation_id), ("deployment_id", deployment_id)):
        if (safe := identifier(value)) is not None:
            trace.identity[key] = safe


def fail(error, operation, *, terminal=True):
    if (trace := current.get()) is not None:
        trace.report_error(error, operation, terminal=terminal)


@contextmanager
def stage(name, fallback="execution_failed"):
    trace = current.get()
    if trace is None:
        yield
        return
    start = perf_counter()
    error = None
    try:
        yield
    except Exception as exc:
        error = category(exc, fallback)
        trace.report_error(error, name)
        raise
    finally:
        trace.add_stage(name, start, error=error)


def _token(value):
    return value if type(value) is int and 0 <= value < 10**10 else None


class ProviderCall:
    def __init__(self, operation, model):
        self.operation = operation
        self.model = identifier(model) or "unknown"
        self.started = perf_counter()
        self.usage = None
        self.provider_request_id = None
        self.provider_completion_id = None
        self.first_token_ms = None
        self.audio_seconds = None

    def observe(self, response):
        self.model = identifier(getattr(response, "model", None)) or self.model
        self.provider_request_id = identifier(getattr(response, "_request_id", None)) or self.provider_request_id
        self.provider_completion_id = identifier(getattr(response, "id", None)) or self.provider_completion_id
        if (usage := getattr(response, "usage", None)) is not None:
            self.usage = usage

    def row(self, error):
        embedding = self.operation.endswith("_embedding")
        input_tokens = _token(getattr(self.usage, "prompt_tokens", None))
        output_tokens = _token(getattr(self.usage, "completion_tokens", None))
        if self.operation.startswith("voice_"):
            input_tokens = _token(getattr(self.usage, "input_tokens", None))
            output_tokens = _token(getattr(self.usage, "output_tokens", None))
        cached = _token(getattr(getattr(self.usage, "prompt_tokens_details", None), "cached_tokens", None))
        return {
            "provider": "openai", "model": self.model, "operation": self.operation,
            "provider_request_id": self.provider_request_id, "provider_completion_id": self.provider_completion_id,
            "input_tokens": input_tokens, "output_tokens": None if embedding else output_tokens,
            "cached_input_tokens": min(cached, input_tokens) if cached is not None and input_tokens is not None else None,
            "total_tokens": _token(getattr(self.usage, "total_tokens", None)),
            "usage_available": input_tokens is not None and (embedding or output_tokens is not None),
            "duration_ms": millis(self.started), "first_token_ms": self.first_token_ms,
            "success": error is None, "error_category": error,
            **({"audio_seconds": self.audio_seconds} if self.audio_seconds is not None else {}),
        }


@contextmanager
def provider_call(operation, model):
    trace = current.get()
    call = ProviderCall(operation, model)
    error = None
    try:
        yield call
    except BaseException as exc:
        error = "interrupted" if isinstance(exc, GeneratorExit) else category(
            exc, "embedding_provider" if operation.endswith("_embedding") else "openai")
        if trace is not None:
            trace.report_error(error, operation)
        raise
    finally:
        if trace is not None:
            row = call.row(error)
            trace.operations.append(row)
            # Document embedding batches are recorded individually as provider calls.
            if operation != "document_embedding":
                trace.add_stage(operation, call.started, error=error, duration=row["duration_ms"])


def retrieval(*, model, top_k, embedding_ms, vector_ms=None, sources=(), filter_ok=None, complete=False):
    trace = current.get()
    if trace is None:
        return
    hits = [{
        "chunk_id": identifier(source.chunk_id),
        "document_id": identifier(source.document_id),
        "knowledge_entry_id": identifier(source.knowledge_entry_id),
        "score": round(source.score, 5) if isfinite(source.score) else None,
    } for source in sources[:20]]
    trace.retrievals.append({
        "embedding_model": identifier(model), "top_k": top_k,
        "embedding_ms": embedding_ms, "retrieval_ms": vector_ms, "filter_ok": filter_ok,
        "complete": complete, "chunk_count": len(hits) if complete else None,
        "empty": not hits if complete else None, "hits": hits,
    })


def warm_context_tokenizer(model):
    def load():
        global _encoder
        try:
            import tiktoken
            _encoder = tiktoken.encoding_for_model(model)
        except Exception as exc:
            logger.warning("platform_context_tokenizer_unavailable error_type=%s", type(exc).__name__)

    Thread(target=load, name="context-tokenizer", daemon=True).start()


def context_metadata(sources, rendered_context):
    if (trace := current.get()) is not None:
        trace.context_supplied = bool(sources)
        if not sources:
            trace.context_tokens = 0
        elif _encoder is not None:
            try:
                trace.context_tokens = len(_encoder.encode_ordinary(rendered_context))
            except Exception:
                trace.context_tokens = None
