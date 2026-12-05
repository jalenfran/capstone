# server — ingestion, retrieval, and API

The Python half of the project: data ingestion, chunking, embeddings,
Elasticsearch retrieval, the RAG pipeline, the `cite` CLI, and the FastAPI app
the web front-end talks to.

Driven from the repo root (`make setup`, `make api`, `make test`). To work in
here directly:

```bash
pip install -e ".[dev]"
pytest
cite status
```

## Layout

```
src/cite/
  sources/          one module per source (an upstream API, or locally saved PDFs for the zoning code), all normalizing to SourceDocument
    base.py           SourceDocument — the shape everything becomes; `tier` lives here
    legistar.py       committee ordinances + action history (full text, no auth)
    coldata.py        code enforcement cases (ArcGIS open data)
    permits.py        building permits: new structures and demolitions (ArcGIS)
    reddit.py         community posts; Arctic Shift archive + official API backends
  eval/             evaluation harnesses
    questions.py      build a labelled question set from the live index (`cite eval-set`)
    score.py          Recall@k, MRR, precision@k across bm25 / knn / hybrid (`cite eval`)
    embedders.py      embedding bake-off with calibrated floors (`cite eval-embedders`)
    leak.py           how often the LLM states a rumor as fact (`cite eval-leak`)
  security.py       input sanitization and prompt-injection defense
  chunking.py       section-aware splitting on Legistar's own `..Section` markers
  embeddings.py     pluggable embedders (ollama / model2vec / minilm)
  esindex.py        ES mapping, indexing, hybrid retrieval, RRF fusion
  llm.py            pluggable LLMs (ollama / gemini / groq / extractive fallback)
  rag.py            the pipeline; tier-separated prompts; streaming
  api.py            FastAPI; /api/ask streams answers over SSE
  cli.py            the `cite` command
tests/              114 tests, including the Big List of Naughty Strings
```

## The one idea to know first

Every document carries a `tier`: `official` (the legally binding record) or
`community` (resident opinion). Retrieval weights them differently, the prompt
keeps them in separate labelled blocks, and the UI renders them distinctly. The
reasoning is in [../docs/DESIGN.md](../docs/DESIGN.md) §3.

## Adding a data source

Write one module in `sources/` that yields `SourceDocument`s, then register it in
`cli.py`'s `_document_stream`. Nothing else changes — chunking, indexing,
retrieval, and prompting are all tier-aware and source-agnostic.
