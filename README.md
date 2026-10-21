# 🏛️ Cite Columbus

Ask a plain-English question about the City of Columbus, Ohio — zoning, city
council decisions, code enforcement, or what the neighborhood thinks — and get a
plain-English answer with a citation to the actual public record.

> **"What parking variances has council granted?"**
>
> - **66 THURMAN AVE. (43206)** — a variance allowing only two total parking
>   spaces where the code requires eight, varying Section 3312.49 **[2]**
> - **1501 GERRARD AVE. (43212)** — a reduction from 398 parking spaces to
>   274 **[3]**
>
> *4 official records · 0 community posts — each linked to columbus.legistar.com*

Built for **CSE 5914 Knowledge Based Systems**.

---

## What makes this different from "ChatGPT with a search box"

1. **Everything is cited.** Every claim links to a specific Columbus public
   record. No citation, no claim.
2. **It knows the difference between law and gossip.** The bot reads the legal
   record *and* what residents say, and never lets the second quietly contradict
   the first. See [Context weighting](docs/DESIGN.md#3-context-weighting-the-hard-problem).
3. **Retrieval quality is measured, not asserted.** `make eval` scores it:
   Recall@5 of **1.000**, versus 0.981 keyword-only and 0.698 vector-only.
4. **Sources appear before the answer does.** Retrieval takes ~70ms; local
   generation takes 8–25s. The UI streams, so the full sources panel is on
   screen while the model is still writing.
5. **It runs entirely on your laptop.** Elasticsearch in Docker, embeddings and
   the language model in Ollama. No API keys, no data leaving the machine, no
   free-tier rate limit to hit mid-demo.

---

## Quick start

**Prerequisites:** Python 3.11+, **Node 18+**, Docker Desktop. Ollama is
optional — see below.

There are two paths. Almost everyone wants the first one.

### A. Use the shared corpus (the normal case)

The fetched corpus lives on Google Drive, not in git — it is data, and it would
bloat the repo for no reason. It is about **1 MB** compressed.

```bash
git clone git@github.com:jalenfran/capstone.git
cd capstone

make setup             # venv, Python package, npm install
make up                # start Elasticsearch (first run pulls a 1.35 GB image)
make corpus-download   # fetch + unpack the shared corpus
make index             # build the search index from disk  (~95s)
make dev               # API on :8000, UI on http://localhost:5173
```

**About five minutes**, most of it the Docker image on first run. No API keys,
no calls to the city's API, no rate limits.

`make corpus-download` pulls from
[this Drive link](https://drive.google.com/file/d/16Yt_YHMLiF3oBJpuxlMdSWs2luyy3F1f/view)
and verifies the archive before unpacking. If you would rather download it in a
browser, `make corpus-import` finds it in the current folder, `~/Downloads`, or
`~/Desktop` — or point at it directly:

```bash
make corpus-import FILE=/path/to/columbus-corpus.tar.gz
```

Nothing needs unzipping by hand. If you want to anyway,
`tar xzf columbus-corpus.tar.gz` from the repo root does the same thing.

### B. You are fetching the data yourself (one person, once)

```bash
make setup && make up
make fetch            # download every source to data/raw/  (~30 min)
make index            # ~95s
make corpus-export    # -> cite-columbus-corpus.tar.gz, upload it and update CORPUS_URL
make dev
```

`make fetch` is resumable and idempotent — re-running only pulls what is
missing, so an interrupted fetch costs nothing.

### Optional: local answer generation

Without Ollama the app still runs and still searches (see the next section); it
just quotes records instead of writing prose. To get generated answers:

```bash
ollama pull qwen3.5:9b          # 6.6 GB — or llama3.2:3b (2 GB) on a smaller machine
ollama pull nomic-embed-text    # 274 MB
make reindex                    # re-embed with the better model
```

Open <http://localhost:5173>. `make serve` builds the UI and serves everything
from one origin on `:8000` instead.

`make status` prints what is connected and how much is indexed. **Start there
when something looks wrong.** `make help` lists every task.

### If you don't want to install Ollama

The app degrades gracefully and still runs:

| What you have | Embeddings | Answers |
|---|---|---|
| Ollama *(recommended)* | `nomic-embed-text`, 768d | `qwen3.5:9b`, fully local |
| Nothing at all | `model2vec`, 256d, auto-installed | Verbatim source quotes, no generation |
| A Gemini or Groq key | `model2vec` | That provider |

Set `GEMINI_API_KEY` or `GROQ_API_KEY` in `.env` to use a cloud model. Detection
is automatic; you shouldn't have to configure anything.

**The embedding model is fixed when you build the index.** `make index` records
which model it used, and the app only ever searches that index with the same
model. If you index with Ollama, Ollama must be running to search; if it isn't,
the app reports an error (in the UI, `make status`, and `/api/health`) rather
than quietly falling back to keyword-only search. To switch between the Ollama
and no-Ollama setups, rebuild with `make reindex`.

---

## What's indexed

| Source | Tier | Auth | What it gives you |
|---|---|---|---|
| **Legistar** — council & zoning ordinances | `official` | None | Full ordinance text, votes, status, dates |
| **Columbus Open Data** — code enforcement | `official` | None | Complaints and inspections by street address |
| **r/Columbus + r/OSU** | `community` | None | What residents and students actually say |

Roughly **6,300 passages** covering 2024–2025 after a full ingest.

### Replicating this on another machine

Only one person needs to run the slow fetch. **The whole corpus compresses to
about 1 MB**, so everyone else works from a snapshot.

```bash
# whoever fetched it:
make corpus-export          # -> cite-columbus-corpus.tar.gz (~1 MB)

# everyone else:
make setup && make up
make corpus-import
make index                  # ~90s with Ollama, ~4s without
make dev
```

What replication actually costs:

| | size | notes |
|---|---|---|
| the corpus | **1 MB** | a tarball, not a 30-minute download |
| Elasticsearch image | 1.35 GB | one `docker pull` |
| Python venv + node_modules | ~650 MB | `make setup` |
| `nomic-embed-text` | 274 MB | optional |
| `qwen3.5:9b` | 6.6 GB | **optional, and the only large item** |

**Ollama is not required.** Without it the project falls back to `model2vec`
(30 MB, no PyTorch) and answers by quoting the retrieved records verbatim
instead of writing prose. That path indexes the entire corpus in **3.7 seconds**
and — measured, not assumed — scores **Recall@5 1.000, MRR 0.903** against
0.912 for the full Ollama stack. Retrieval barely notices, because BM25 and the
structured district filter do most of the work. You lose the generated answer,
not the search.

If you want generation on a smaller machine, `CITE_OLLAMA_MODEL=llama3.2:3b`
(2 GB) works fine.

### Fetch once, index often

Fetching and indexing are separate on purpose:

```bash
make fetch     # network -> data/raw/*.jsonl   slow, rate-limited, run once
make index     # data/raw/ -> Elasticsearch    ~1.5 min, no network at all
make reindex   # same, from scratch
```

`make fetch` is resumable and idempotent — re-running only pulls what is
missing. Once `data/raw/` exists you can change chunking, swap the embedding
model, or rebuild the index from scratch **offline, in about ninety seconds**,
instead of re-downloading everything.

This also makes the corpus reproducible. Before the split, two identical Reddit
ingests produced different corpora because the archive throttled differently,
which meant evaluation numbers moved for reasons unrelated to retrieval.

To share a corpus snapshot with a teammate, zip `data/raw/` — it is gitignored
because it is data, not source.

### The community tier works out of the box

**No credentials needed.** Reddit overhauled API access — every new app is now
manually reviewed, so you can't self-serve a client id. We read Reddit through
**Arctic Shift**, a public research archive (the Pushshift successor), which
needs no auth and no approval.

```bash
make reddit-check      # confirms which backend is live
make ingest-reddit     # r/Columbus + r/OSU with comment threads
```

It's slow on purpose — the archive rate-limits and says so in-band, so we
self-throttle to one request every 2.5 seconds.

**Two subreddits, two vocabularies.** The University District is one of the most
rezoning-active parts of the city and most residents there are students — but
they don't say "rezoning", they say "my landlord" and "off campus". Each
subreddit gets its own search terms and its own slice of the ingest budget.

**Civic searches run first.** r/Columbus produces hundreds of restaurant posts a
week; when the recency listing ran first it consumed the whole budget before
reaching a single zoning thread.

<details>
<summary><b>If you later get official Reddit API access</b></summary>

Apply at <https://support.reddithelp.com/hc/en-us/requests/new> → *"I'm a
Developer"* → *"I want to register to use the Reddit API"*. Describe the academic
use case specifically; vague requests are auto-denied. Once approved, put the
credentials in `.env` and set `REDDIT_BACKEND=oauth`. Both backends emit
identical documents, so nothing downstream changes.

- **Devvit is not an alternative.** Devvit apps run *inside* Reddit as community
  features and cannot export data to an external Elasticsearch index.
- **PRAW does not help either.** It wraps the same Data API and hard-fails with
  `MissingRequiredAttributeException` without a `client_id`.
</details>

---

## Usage

```bash
cite ask "what was rezoned near German Village?"   # full RAG answer with citations
cite search "apartments downtown" -k 5             # retrieval only, shows RRF scores
cite search "Lane Avenue" --tier official          # restrict to one tier
cite status                                        # index + provider status
cite reddit-check                                  # which Reddit backend is live
```

`cite search` is the tuning tool: it prints the fused score and which retriever
found each result, which makes retrieval bugs visible in a way a chat answer
never does.

---

## How it works

```
  Legistar API ──┐
  Open Data API ─┼──► normalize ──► chunk ──► embed ──► Elasticsearch
  Arctic Shift ──┘   (SourceDocument,        (768d)     (BM25 + dense vector)
                      tier: official/community)              │
                                                             ▼
                                              ┌──────────────────────────┐
   user question ──► sanitize ──► embed ──►   │  hybrid retrieval        │
                    (BLNS-hardened)           │  BM25 ⊕ kNN via weighted │
                                              │  Reciprocal Rank Fusion  │
                                              └────────────┬─────────────┘
                                                           ▼
                                              tier-separated prompt
                                              (official block ≠ community block)
                                                           ▼
                                              LLM ──► cited answer
```

Full rationale for every one of these choices — including the ones we got wrong
first — is in **[docs/DESIGN.md](docs/DESIGN.md)**.

---

## Project layout

Two applications, one repo.

```
server/             Python: ingestion, retrieval, RAG, CLI, API  (see server/README.md)
  pyproject.toml
  src/cite/
  tests/
web/                React + TypeScript + Tailwind front-end       (see web/README.md)
  package.json
  src/
eval/questions.json labelled retrieval eval set (rebuild: cite eval-set)
docs/               design document, sprint plan, viability writeup
Makefile            every task; `make help` lists them
docker-compose.yml  single-node Elasticsearch
```

Everything is driven from the root Makefile, so you rarely need to `cd` into
either half.

---

## Quality

```bash
make test    # 114 tests
make lint    # ruff + tsc + oxlint (warnings fail)
make eval    # retrieval metrics
```

The suite runs every entry of the
[Big List of Naughty Strings](https://github.com/minimaxir/big-list-of-naughty-strings)
through the sanitizer, because the course promises to test with it. Integration
tests skip themselves when Elasticsearch isn't running, and the Reddit tests
never touch the network.

### Evaluating retrieval

```bash
make eval-set    # rebuild the question set from whatever is indexed
make eval        # score it
```

Both are `cite` subcommands (`cite eval-set`, `cite eval`), so they ship with
the tool rather than living as loose scripts.

| mode | Recall@5 | MRR | BroadP@5 |
|---|---|---|---|
| bm25 only | 1.000 | **0.938** | 0.774 |
| knn only | 0.698 | 0.629 | 0.852 |
| **hybrid** | **1.000** | 0.912 | **0.852** |

Every category now sits at 1.000 recall, which means **the question set has
become too easy to discriminate between modes** — the next honest step is harder
questions, not better numbers.

`cite eval --no-filters` runs the same set with query-time attribute filtering
disabled, so the contribution of any retrieval feature can be isolated rather
than assumed.

The interesting part isn't that hybrid wins overall — it's that the two
retrievers fail on *disjoint* question types. Vector search scores 0.000 on file
number lookups; keyword search has the worst precision on broad topical
questions. See [docs/DESIGN.md §2b](docs/DESIGN.md).

---

## Configuration

Copy `.env.example` to `.env`. Everything has a working default; the file exists
so you can override.

| Variable | Default | What it does |
|---|---|---|
| `CITE_ES_URL` | `http://localhost:9200` | Elasticsearch endpoint |
| `CITE_INDEX` | `columbus_docs` | Index name |
| `CITE_EMBEDDER` | `auto` | `auto` / `ollama` / `model2vec` / `minilm` |
| `CITE_LLM` | *(auto-detect)* | `ollama` / `gemini` / `groq` / `extractive` |
| `CITE_OLLAMA_MODEL` | `qwen3.5:9b` | Local generation model |
| `CITE_TOP_K` | `6` | Passages retrieved per question |
| `REDDIT_BACKEND` | `auto` | `arctic` (no auth) / `oauth` (needs approval) |

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| UI says "Backend unavailable" | The API isn't running. `make api`, or `make dev` for both. |
| `Elasticsearch unreachable` | `make up`. If Docker isn't running, start Docker Desktop first. |
| `Index does not exist` | `make index` (or `make fetch` first if `data/raw/` is empty) |
| Changed chunking and want to see the effect | `make reindex` — offline, ~90s, no re-fetch |
| `ModuleNotFoundError: cite` | `pip install -e ./server` — or just `make setup` |
| `make setup` fails on `npm` | Node 18+ is required; `make setup` installs the web dependencies too |
| `make corpus-import` says the archive is missing | Download it from the Drive link at the top, or pass `FILE=/path/to/cite-columbus-corpus.tar.gz`. Or run `make fetch` yourself (~30 min). |
| Answers say "no LLM configured" | Start Ollama, or set a cloud key in `.env`. `make status` shows what was detected. |
| Ollama answers come back empty | You're on a thinking model without `think:false`. Handled in `llm.py`; check there if you swapped models. |
| Citation links say "Invalid parameters" | Stale index from before the URL fix — re-run `make ingest`. |
| `make ingest` is slow | Expected. We rate-limit ourselves to be polite to the city's API and the Reddit archive. |
| Reddit ingest returns nothing | `make reddit-check`. The archive occasionally 502s; it retries, but a full outage will show up here. |
