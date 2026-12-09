# Cite Columbus

**Ask Columbus. Get the receipts.**

Ask a plain-English question about the City of Columbus, Ohio — zoning, council
decisions, code enforcement, building and liquor permits, restaurant
inspections, or what the neighborhood thinks — and get an answer that cites the
public record behind every claim.

**[See the landing page](https://jalenfran.github.io/capstone/)** ·
[Quick start](#quick-start) · [How it works](#how-it-works) ·
[Design notes](docs/DESIGN.md)

<p align="center">
  <img src="docs/images/replay.gif" width="880"
       alt="A question types itself, six sources appear, and the answer writes itself with numbered citations that draw lines to their sources.">
</p>

<sub>A real answer, captured from the running system and replayed. Retrieval puts
the six sources on screen in 0.07s; the local model then writes the answer, and
every numbered citation points at its record. Blue is the official record, coral
is what residents said.</sub>

Built for **CSE 5914 Knowledge Based Systems**.

---

## What makes this different from "ChatGPT with a search box"

1. **Everything is cited.** Every claim links to a specific Columbus public
   record: an ordinance, a permit, an inspection. No citation, no claim.
2. **The record and the rumor mill are kept apart.** It reads the legal record
   *and* what residents say on Reddit, labels which is which on every answer,
   and never lets a post quietly overrule an ordinance. `make eval-leak` feeds
   it 14 rumors written to contradict real records; the default model states
   **0 of 14** as fact. See
   [Context weighting](docs/DESIGN.md#3-context-weighting-the-hard-problem).
3. **Measured, not asserted.** `make eval` scores retrieval on 164 questions,
   including ones paraphrased the way residents ask them: Recall@5 of
   **0.933**, versus 0.787 keyword-only, and a relevant resident thread in the
   top 5 for **91%** of "what do people think" questions. For answers that are
   one line of a long table, that line reaches the model 92% of the time.
4. **Sources appear before the answer does.** Retrieval takes ~70ms; local
   generation takes 8–25s. The UI streams, so the sources are on screen while
   the model is still writing.
5. **It runs entirely on your laptop.** Elasticsearch in Docker, embeddings and
   the language model in Ollama. No API keys, no data leaving the machine, no
   free-tier rate limit to hit mid-demo.

<table>
  <tr>
    <td width="50%"><img src="docs/images/high-street.png" alt="A line drawing of High Street, each building labelled with a real record: a council variance, a food inspection, a building permit, a liquor permit, an area commission and a resident post."></td>
    <td width="50%"><img src="docs/images/kept-apart.png" alt="Three test rumors struck through, each answered by what the official record says."></td>
  </tr>
  <tr>
    <td><sub>Every building on High Street has a paper trail: seven real records, one from each source.</sub></td>
    <td><sub>Rumors from the leak eval, struck through against the record.</sub></td>
  </tr>
</table>

The landing page on GitHub Pages is a static showcase. Asking a question there
explains how to run it, because the index and the model run on your machine;
the full app is what `make dev` serves.

---

## Quick start

**Prerequisites:** Python 3.11+, **Node 18+**, Docker Desktop. Ollama is
optional — see below.

There are two paths. Almost everyone wants the first one.

### A. Use the shared corpus (the normal case)

The fetched corpus lives on Google Drive, not in git — it is data, and it would
bloat the repo for no reason. It is about **10 MB** compressed.

```bash
git clone https://github.com/jalenfran/capstone.git
cd capstone

make setup             # venv, Python package, npm install
make up                # start Elasticsearch (first run pulls a 1.35 GB image)
make corpus-download   # fetch + unpack the shared corpus
make index             # build the search index from disk  (~15 min)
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
make fetch            # download every source to data/raw/  (several hours)
make index            # ~15 min
make corpus-export    # -> cite-columbus-corpus.tar.gz, upload it and update CORPUS_URL
make dev
```

`make fetch` is resumable and idempotent — re-running only pulls what is
missing, so an interrupted fetch costs nothing.

The zoning code is the one source it can't download: Municode blocks crawlers,
so save Title 33 to `data/zoning/columbus-title-33-34.pdf` (and the city's
Title 34 PDF to `data/zoning/columbus-title-34.pdf`) first. Without them,
`make fetch` skips the zoning code and fetches everything else.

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
| **Legistar** — ordinances from five council committees | `official` | None | Full ordinance text, status, dates, and the action history: who moved it, how the vote went, when the mayor signed |
| **Columbus Open Data** — code enforcement | `official` | None | Complaints and inspections by street address |
| **Columbus Open Data** — building permits | `official` | None | New apartment and commercial buildings and demolitions: units, square feet, value, contractor |
| **Legistar** — liquor permits | `official` | None | Every new, transferred, or re-owned liquor permit application the state notified council of, one record per application, and council's objections to permit renewals with the vote |
| **Columbus Public Health** — food facilities | `official` | None | ~3,900 restaurants, bars, groceries, carryouts, and food trucks: type, risk level, and current inspection status |
| **Columbus Public Health** — inspection history | `official` | None | 16,000 dated inspections since Dec 2023 that found violations: each violation, whether it was critical, and the inspector's notes (slow, rate-limited pull; see [§17](docs/DESIGN.md#17-inspection-history-the-zoning-code-and-exact-vector-search)) |
| **Columbus City Code** — zoning, Titles 33 and 34 | `official` | None | One passage per code section, read from locally saved PDFs. Title 34's use table and district standards (setbacks, heights, parking) are rebuilt from the PDF layout |
| **Columbus Open Data** — area commissions | `official` | None | When each of the 21 area commissions meets, where, and who chairs it and its zoning committee |
| **r/Columbus + r/OSU** | `community` | None | What residents and students actually say |

Roughly **60,000 passages** from 28,000 documents covering 2024–2026 after a full ingest.

### Replicating this on another machine

Only one person needs to run the slow fetch. **The whole corpus compresses to
about 10 MB**, so everyone else works from a snapshot.

```bash
# whoever fetched it:
make corpus-export          # -> cite-columbus-corpus.tar.gz (~10 MB)

# everyone else:
make setup && make up
make corpus-import
make index                  # ~15 min with Ollama, seconds without
make dev
```

What replication actually costs:

| | size | notes |
|---|---|---|
| the corpus | **10 MB** | a tarball, not a 5-hour download |
| Elasticsearch image | 1.35 GB | one `docker pull` |
| Python venv + node_modules | ~650 MB | `make setup` |
| `nomic-embed-text` | 274 MB | optional |
| `qwen3.5:9b` | 6.6 GB | **optional, and the only large item** |

**Ollama is not required.** Without it the project falls back to `model2vec`
(30 MB, no PyTorch) and answers by quoting the retrieved records verbatim
instead of writing prose. That path indexes the entire corpus in **3.7 seconds**
and — measured, not assumed — scores **Recall@5 0.793, MRR 0.715** against
0.926 / 0.829 for the full Ollama stack. File-number, district and permit
lookups hold at the same scores, because BM25, pinning and the structured
district filter do that work; paraphrased questions (0.29 vs 0.63) and community
questions (0.76 vs 1.00) are where you feel it. You lose the generated answer
and recall on loosely worded questions, not the search.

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
make fetch-reddit      # r/Columbus + r/OSU with comment threads
```

It's slow on purpose — the archive rate-limits and says so in-band, so we
self-throttle to one request every 2.5 seconds.

**Two subreddits, two vocabularies.** The University District is one of the most
rezoning-active parts of the city and most residents there are students — but
they don't say "rezoning", they say "my landlord" and "off campus". Each
subreddit gets its own search terms, and they share the ingest budget post by
post.

**Searches follow the official records.** r/Columbus is also searched for the
neighborhoods and streets the ordinances and permits name — German Village,
Hilltop, Parsons Ave, Cleveland Ave — pulled from `data/raw/` at fetch time, so
the community tier has something to say about the places people ask about.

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
cite eval                                          # retrieval: bm25 vs knn vs hybrid
cite eval-embedders                                # compare embedding models, one index each
cite eval-leak --models qwen3:8b qwen3.5:9b        # how often each LLM states a rumor as fact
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
make test    # 396 tests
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
| bm25 only | 0.787 | 0.705 | 0.383 |
| knn only | 0.927 | 0.807 | 0.652 |
| **hybrid** | **0.933** | **0.824** | **0.669** |

*(164 questions over 60,416 chunks.)* `Voice@5`, the share of community
questions with a relevant Reddit thread in the top 5, is 0.913; it was 0.550
before the Reddit corpus was steered toward the places the records name
([§15](docs/DESIGN.md#15-steering-reddit-toward-the-official-records)). The old 53-question set had every category
at 1.000, which meant it could no longer tell the modes apart. The current set
adds addresses typed the way residents type them, building-permit lookups,
questions paraphrased by a local LLM that is forbidden from reusing the record's
wording, and date questions ("what was rezoned in March 2025?"). Liquor permit,
food facility, and area commission questions score 1.000 recall
([§16](docs/DESIGN.md#16-restaurants-liquor-permits-and-area-commissions));
health violation and zoning code questions 1.000
([§17](docs/DESIGN.md#17-inspection-history-the-zoning-code-and-exact-vector-search)).
Paraphrases are the weakest category (0.625) and the honest next target. See
[docs/DESIGN.md §2g–2h](docs/DESIGN.md).

`cite eval --no-filters`, `--no-pin` and `--no-recency` switch individual
retrieval features off, so the contribution of each can be isolated rather than
assumed. `--bm25-weight` / `--knn-weight` sweep the fusion weights.

The interesting part isn't that hybrid wins overall — it's that the two
retrievers fail on *disjoint* question types. Keyword search has the worst
precision on broad topical questions; vector search alone cannot find a file
number, which is why a question that names one now gets that record pinned first
(see [docs/DESIGN.md §2f](docs/DESIGN.md)). Street addresses ("2405 McCutcheon
Rd") are pinned the same way, since kNN can rank a record BM25 found first out of
the top 5 ([§15](docs/DESIGN.md#15-steering-reddit-toward-the-official-records)).

### Comparing embedding models and LLMs

```bash
make eval-embedders   # one index per embedding model, each with a calibrated floor
make eval-leak        # rumor-as-fact rate per local LLM, neutral and leading questions
```

Results from the last run are committed in `eval/results/`. The embedder
comparison predates the health violations and zoning code sources: its
per-model indexes have not been rebuilt with them, so treat it as a comparison
on the older corpus ([§2h](docs/DESIGN.md#2h-tuning-measured-fusion-weights-community-floors-embedders)).

---

## Configuration

Copy `.env.example` to `.env`. Everything has a working default; the file exists
so you can override.

| Variable | Default | What it does |
|---|---|---|
| `CITE_ES_URL` | `http://localhost:9200` | Elasticsearch endpoint |
| `CITE_INDEX` | `columbus_docs` | Index name |
| `CITE_EMBEDDER` | `auto` | `auto` / `ollama` / `ollama:<model>` / `model2vec` / `minilm` |
| `CITE_LLM` | *(auto-detect)* | `ollama` / `gemini` / `groq` / `extractive` |
| `CITE_OLLAMA_MODEL` | `qwen3.5:9b` | Local generation model |
| `CITE_TOP_K` | `6` | Passages retrieved per question |
| `CITE_RRF_WEIGHT_BM25` / `CITE_RRF_WEIGHT_KNN` | *(tuned)* | Per-retriever weight in rank fusion |
| `CITE_COMMUNITY_MIN_SIMILARITY` | *(per embedder)* | Force one community similarity floor instead of the calibrated one |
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
| `make corpus-import` says the archive is missing | Download it from the Drive link at the top, or pass `FILE=/path/to/cite-columbus-corpus.tar.gz`. Or run `make fetch` yourself (several hours). |
| Answers say "no LLM configured" | Start Ollama, or set a cloud key in `.env`. `make status` shows what was detected. |
| Ollama answers come back empty | You're on a thinking model without `think:false`. Handled in `llm.py`; check there if you swapped models. |
| Citation links say "Invalid parameters" | Stale index from before the URL fix — re-run `make ingest`. |
| `make ingest` is slow | Expected. We rate-limit ourselves to be polite to the city's API and the Reddit archive. |
| Reddit ingest returns nothing | `make reddit-check`. The archive occasionally 502s; it retries, but a full outage will show up here. |
