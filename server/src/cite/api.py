"""HTTP API for the web front-end.

    make api     (or: uvicorn cite.api:app --reload --port 8000)

WHY SERVER-SENT EVENTS
----------------------
A local model takes 8-25 seconds to write an answer. Retrieval takes about
70 milliseconds. Holding a blank screen for the full generation -- which is what
a plain request/response endpoint forces -- wastes the fact that we know the
sources almost immediately.

So `/api/ask` streams. It emits the citations first, then answer tokens as they
are produced. The UI can render the entire sources panel while the model is
still writing, which makes the wait feel like work happening rather than a hang.

SSE rather than WebSockets because the traffic is one-directional and SSE
survives proxies, reconnects on its own, and needs no protocol handshake.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import settings
from .esindex import (
    DEFAULT_COMMUNITY_SHARE,
    EmbedderError,
    SearchUnavailableError,
    hybrid_search,
    make_client,
    resolve_embedder,
)
from .llm import get_llm
from .rag import answer_question_stream
from .security import sanitize_query

log = logging.getLogger(__name__)

app = FastAPI(
    title="Cite Columbus API",
    version="0.1.0",
    description="Civic RAG over City of Columbus public records.",
    docs_url="/docs" if settings.api_docs else None,
    redoc_url="/redoc" if settings.api_docs else None,
    openapi_url="/openapi.json" if settings.api_docs else None,
)


# ----------------------------------------------------------------------
# Security headers
# ----------------------------------------------------------------------
# The policy the built UI needs and nothing more: its own scripts, Google Fonts,
# inline style attributes (React sets them), and the data: favicon. The docs
# pages load Swagger/ReDoc from a CDN, so they are exempt from the CSP; set
# CITE_API_DOCS=0 to turn them off outright.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


class SecurityHeadersMiddleware:
    """Add security headers to every response.

    Plain ASGI rather than @app.middleware("http"): it edits the response's
    start message and passes the body through untouched, so the /api/ask event
    stream is never buffered.
    """

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_docs = scope.get("path", "").startswith(_DOCS_PATHS)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                extra = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                ]
                if not is_docs:
                    extra.append((b"content-security-policy", CONTENT_SECURITY_POLICY.encode()))
                headers += [(k, v) for k, v in extra if k not in present]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeadersMiddleware)


def _json_safe(value: Any) -> Any:
    """Replace NaN and Infinity, which JSON cannot represent, with strings."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    return value


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's usual 422, made safe to serialize.

    The default handler echoes the rejected input, so `"community_weight": NaN`
    produced an error body JSON cannot encode and the client got a 500 instead
    of a 422.
    """
    return JSONResponse(status_code=422, content={"detail": _json_safe(jsonable_encoder(exc.errors()))})

# The Vite dev server runs on a different origin. In production the frontend is
# built to static files and served from this same origin, so this is dev-only
# convenience rather than a permanent hole.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


# ----------------------------------------------------------------------
# Lazily-built singletons
# ----------------------------------------------------------------------
_backends: dict[str, Any] = {}
# FastAPI runs these sync endpoints in a thread pool, so two first requests
# arriving together would otherwise both build everything (and both probe
# Ollama).
_backends_lock = threading.Lock()

# How often to retry the real LLM while serving the extractive fallback.
LLM_RETRY_SECONDS = 30.0
_llm_retry_at = 0.0


def _llm_fallback_reason(llm: Any) -> str | None:
    """Why `llm` is a stand-in for the provider we wanted, or None if it is not."""
    return getattr(llm, "fallback_reason", None)


def backends():
    """Elasticsearch client, embedder, and LLM. Built once, reused.

    The embedder is the one the index was built with (resolve_embedder), never
    a silent substitute. Nothing is cached until all three exist, so a failed
    start -- Elasticsearch or Ollama not up yet -- is retried on the next
    request instead of being stuck half-built.

    The LLM never fails to build -- get_llm() degrades to extractive -- so
    while it is a fallback, the real provider is retried every
    LLM_RETRY_SECONDS. Otherwise an Ollama that was down for the first request
    meant extractive answers until the API was restarted.
    """
    global _llm_retry_at
    with _backends_lock:
        if not _backends:
            es = make_client(settings.es_url)
            embedder = resolve_embedder(es, settings.index, settings.embedder)
            llm = get_llm(settings.llm or None)
            log.info(
                "backends ready: embedder=%s llm=%s",
                getattr(embedder, "model_name", "?"),
                getattr(llm, "name", "?"),
            )
            if _llm_fallback_reason(llm):
                log.warning("serving extractive answers: %s", _llm_fallback_reason(llm))
            _llm_retry_at = time.monotonic() + LLM_RETRY_SECONDS
            _backends.update(es=es, embedder=embedder, llm=llm)
        elif _llm_fallback_reason(_backends["llm"]) and time.monotonic() >= _llm_retry_at:
            _llm_retry_at = time.monotonic() + LLM_RETRY_SECONDS
            llm = get_llm(settings.llm or None)
            if not _llm_fallback_reason(llm):
                log.info("LLM recovered: %s", getattr(llm, "name", "?"))
                _backends["llm"] = llm
        return _backends["es"], _backends["embedder"], _backends["llm"]


def _client_error(exc: Exception) -> str:
    """What a client may be told about `exc`.

    EmbedderError and SearchUnavailableError are written for users (which model
    to start, `make up`). Anything else can carry internal hostnames, URLs or
    paths, so it is logged in full and reported only by type.
    """
    if isinstance(exc, (EmbedderError, SearchUnavailableError)):
        return str(exc)
    return f"{type(exc).__name__} (details are in the API log)"


# ----------------------------------------------------------------------
# Schemas
# ----------------------------------------------------------------------
Tier = Literal["official", "community"]


# allow_inf_nan=False on the weights: reject NaN and Infinity explicitly rather
# than relying on ge/le comparisons (NaN compares false with everything). The
# 422 for them is made JSON-safe by validation_error() above.
class AskRequest(BaseModel):
    question: str = Field(max_length=2000)
    k: int = Field(default=settings.top_k, ge=1, le=12)
    tiers: list[Tier] | None = Field(default=None, max_length=2)
    community_weight: float = Field(
        default=DEFAULT_COMMUNITY_SHARE,
        ge=0.0,
        le=1.0,
        allow_inf_nan=False,
        description="Fraction of the k sources drawn from community posts; 0 means none.",
    )


class SearchRequest(BaseModel):
    query: str = Field(max_length=2000)
    k: int = Field(default=6, ge=1, le=25)
    tiers: list[Tier] | None = Field(default=None, max_length=2)
    community_weight: float = Field(
        default=DEFAULT_COMMUNITY_SHARE, ge=0.0, le=1.0, allow_inf_nan=False
    )


# ----------------------------------------------------------------------
# Routes
# ----------------------------------------------------------------------

@app.get("/api/health")
def health() -> JSONResponse:
    """Readiness check for Docker or a load balancer: 200 only when the app can
    give real answers, 503 with the reason otherwise.

    "degraded" means search works but answers are extractive because the LLM
    is down; that is 503 too, so a platform stops routing to (or restarts) an
    instance quietly serving worse answers. CITE_LLM=extractive is a choice,
    not a fallback, and reports ok.
    """
    try:
        es, embedder, llm = backends()
        if not es.ping():
            return JSONResponse(
                {"status": "unavailable", "error": "Elasticsearch is unreachable."},
                status_code=503,
            )
    except Exception as exc:
        log.warning("health check failed: %s", exc)
        return JSONResponse(
            {"status": "unavailable", "error": _client_error(exc)}, status_code=503
        )
    fallback = _llm_fallback_reason(llm)
    if fallback:
        return JSONResponse(
            {"status": "degraded", "llm": getattr(llm, "name", "?"), "error": fallback},
            status_code=503,
        )
    return JSONResponse({
        "status": "ok",
        "llm": getattr(llm, "name", "?"),
        "embedder": getattr(embedder, "model_name", "?"),
    })


@app.get("/api/status")
def status() -> dict[str, Any]:
    """Everything the UI needs to render its status rail and empty states.

    Never raises: a degraded backend must produce a UI that explains what is
    wrong, not a spinner that hangs forever.
    """
    payload: dict[str, Any] = {
        "elasticsearch": {"url": settings.es_url, "reachable": False},
        "index": {"name": settings.index, "exists": False, "chunks": 0, "tiers": {}, "sources": {}},
        "llm": None,
        "embedder": None,
    }

    # Reachability first, independently of backends(): checking the embedder
    # needs Elasticsearch, and "search is offline" is the more useful message.
    es = _backends.get("es") or make_client(settings.es_url)
    try:
        payload["elasticsearch"]["reachable"] = bool(es.ping())
    except Exception:
        return payload

    if not payload["elasticsearch"]["reachable"]:
        return payload

    try:
        _, embedder, llm = backends()
    except Exception as exc:
        # Most often the index's embedder (e.g. Ollama) is not running. Keep
        # going so the corpus numbers still render alongside the error.
        log.warning("backend init failed: %s", exc)
        payload["error"] = f"backend init failed: {_client_error(exc)}"
    else:
        payload["llm"] = getattr(llm, "name", None)
        if _llm_fallback_reason(llm):
            payload["error"] = (
                f"Answers are quoting records verbatim: {_llm_fallback_reason(llm)}. "
                f"Retrying every {LLM_RETRY_SECONDS:.0f}s."
            )
        payload["embedder"] = {
            "name": getattr(embedder, "model_name", "?"),
            "dimensions": getattr(embedder, "dimensions", 0),
        }

    try:
        if not es.indices.exists(index=settings.index):
            return payload
        payload["index"]["exists"] = True
        payload["index"]["chunks"] = es.count(index=settings.index)["count"]
        aggs = es.search(
            index=settings.index,
            size=0,
            aggs={
                "tiers": {"terms": {"field": "tier"}},
                "sources": {"terms": {"field": "source"}},
            },
        )
        payload["index"]["tiers"] = {
            b["key"]: b["doc_count"] for b in aggs["aggregations"]["tiers"]["buckets"]
        }
        payload["index"]["sources"] = {
            b["key"]: b["doc_count"] for b in aggs["aggregations"]["sources"]["buckets"]
        }
    except Exception as exc:
        log.warning("index status failed: %s", exc)
        payload.setdefault("error", _client_error(exc))

    return payload


def _sse(events: Iterator[dict[str, Any]]) -> Iterator[str]:
    """Serialize events as SSE frames."""
    for event in events:
        yield f"data: {json.dumps(event)}\n\n"


@app.post("/api/ask")
def ask(request: AskRequest) -> StreamingResponse:
    """Stream an answer. Citations arrive first, then tokens.

    Input is sanitized inside the RAG layer, so a hostile question produces a
    normal (possibly empty) answer rather than an error.
    """
    try:
        es, embedder, llm = backends()
    except Exception as exc:
        log.warning("backends unavailable: %s", exc)
        # Same event shape as any other failure, so the UI shows the reason in
        # place of the answer instead of a generic "request rejected (500)".
        events: Iterator[dict[str, Any]] = iter([
            {"type": "error", "code": "backend_unavailable", "message": _client_error(exc)}
        ])
    else:
        events = answer_question_stream(
            request.question,
            es,
            embedder,
            llm,
            index=settings.index,
            k=request.k,
            tiers=request.tiers,
            community_share=request.community_weight,
        )

    return StreamingResponse(
        _sse(events),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # stop nginx buffering the stream
        },
    )


@app.post("/api/search")
def search(request: SearchRequest) -> dict[str, Any]:
    """Retrieval only -- no generation. Exposes the fusion internals so the UI
    can show *why* a passage was retrieved, which is the useful thing to look at
    when tuning or demoing."""
    try:
        es, embedder, _ = backends()
    except Exception as exc:
        log.warning("backends unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=_client_error(exc)) from exc
    clean = sanitize_query(request.query)
    if clean.is_empty:
        return {"query": "", "results": [], "warnings": clean.notes}

    try:
        hits = hybrid_search(
            es, clean.text, embedder, index=settings.index, k=request.k, tiers=request.tiers,
            community_share=request.community_weight,
        )
    except (EmbedderError, SearchUnavailableError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "query": clean.text,
        "warnings": clean.notes,
        "results": [
            {
                "doc_id": h["_source"].get("doc_id"),
                "tier": h["_source"].get("tier"),
                "source": h["_source"].get("source"),
                "title": h["_source"].get("title"),
                "snippet": " ".join((h["_source"].get("text") or "").split())[:280],
                "url": h["_source"].get("url"),
                "date": h["_source"].get("date"),
                "passed_date": h["_source"].get("passed_date"),
                "status": h["_source"].get("status"),
                "file_number": h["_source"].get("file_number"),
                "score": h.get("_rrf_score"),
                "similarity": h.get("_similarity"),
                "ranks": h.get("_ranks", {}),
            }
            for h in hits
        ],
    }


# ----------------------------------------------------------------------
# Static front-end (production)
# ----------------------------------------------------------------------
# In development the UI is served by Vite on :5173 and proxies /api here. In
# production `npm run build` emits web/dist and we serve it from this same
# origin, which removes CORS from the picture entirely.
def _find_web_dist() -> Path | None:
    """Locate the built front-end by walking up from this file.

    Hardcoding a parent depth breaks the moment the package moves (it did:
    src/cite -> server/src/cite). Walking up finds it regardless of nesting and
    returns None when the UI has simply not been built yet.
    """
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "web" / "dist"
        if candidate.is_dir():
            return candidate
    return None


_DIST = _find_web_dist()

if _DIST is not None:
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(_DIST / "index.html")

    @app.get("/{path:path}")
    def spa(path: str) -> FileResponse:
        """Serve real files; fall back to index.html so client routing works.

        Anything under /api never reaches here -- those routes are registered
        first and FastAPI matches in declaration order.
        """
        candidate = (_DIST / path).resolve()
        if candidate.is_file() and candidate.is_relative_to(_DIST):
            return FileResponse(candidate)
        return FileResponse(_DIST / "index.html")
else:  # pragma: no cover - only when the UI has not been built
    @app.get("/")
    def index_missing() -> dict[str, str]:
        return {
            "message": "UI not built. Run `make web-build`, or `make dev` for hot reload.",
            "api_docs": "/docs",
        }
