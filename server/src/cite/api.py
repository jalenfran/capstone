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
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import settings
from .esindex import (
    DEFAULT_COMMUNITY_SHARE,
    EmbedderError,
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
)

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


def backends():
    """Elasticsearch client, embedder, and LLM. Built once, reused.

    The embedder is the one the index was built with (resolve_embedder), never
    a silent substitute. Nothing is cached until all three exist, so a failed
    start -- Elasticsearch or Ollama not up yet -- is retried on the next
    request instead of being stuck half-built or stuck on a fallback.
    """
    if not _backends:
        es = make_client(settings.es_url)
        embedder = resolve_embedder(es, settings.index, settings.embedder)
        llm = get_llm(settings.llm or None)
        log.info(
            "backends ready: embedder=%s llm=%s",
            getattr(embedder, "model_name", "?"),
            getattr(llm, "name", "?"),
        )
        _backends.update(es=es, embedder=embedder, llm=llm)
    return _backends["es"], _backends["embedder"], _backends["llm"]


# ----------------------------------------------------------------------
# Schemas
# ----------------------------------------------------------------------
Tier = Literal["official", "community"]


class AskRequest(BaseModel):
    question: str = Field(max_length=2000)
    k: int = Field(default=settings.top_k, ge=1, le=12)
    tiers: list[Tier] | None = None
    community_weight: float = Field(
        default=DEFAULT_COMMUNITY_SHARE,
        ge=0.0,
        le=1.0,
        description="Fraction of the k sources drawn from community posts; 0 means none.",
    )


class SearchRequest(BaseModel):
    query: str = Field(max_length=2000)
    k: int = Field(default=6, ge=1, le=25)
    tiers: list[Tier] | None = None
    community_weight: float = Field(default=DEFAULT_COMMUNITY_SHARE, ge=0.0, le=1.0)


# ----------------------------------------------------------------------
# Routes
# ----------------------------------------------------------------------

@app.get("/api/health")
def health() -> JSONResponse:
    """Readiness check for Docker or a load balancer: 200 only when search can
    actually answer, 503 with the reason otherwise."""
    try:
        es, _, _ = backends()
        if not es.ping():
            raise RuntimeError(f"Elasticsearch unreachable at {settings.es_url}")
    except Exception as exc:
        return JSONResponse({"status": "unavailable", "error": str(exc)}, status_code=503)
    return JSONResponse({"status": "ok"})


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
        payload["error"] = f"backend init failed: {exc}"
    else:
        payload["llm"] = getattr(llm, "name", None)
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
        payload.setdefault("error", str(exc))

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
            {"type": "error", "code": "backend_unavailable", "message": str(exc)}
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
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    clean = sanitize_query(request.query)
    if clean.is_empty:
        return {"query": "", "results": [], "warnings": clean.notes}

    try:
        hits = hybrid_search(
            es, clean.text, embedder, index=settings.index, k=request.k, tiers=request.tiers,
            community_share=request.community_weight,
        )
    except EmbedderError as exc:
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
