# Sprint Plan

The course runs a presentation every three weeks: four worth 100 points each,
a final worth 200, plus 100 for participation. Each sprint below is scoped to
produce something **demoable**, plus at least one "hurdle we hit and overcame"
story, because that is explicitly what the presentations are graded on.

---

## Sprint 0 — Foundation ✅ *complete (this repo)*

Already built and working:

- Legistar ingestion (full ordinance text + metadata, no PDFs)
- Columbus open data ingestion (code enforcement cases)
- Section-aware chunking; Ollama / model2vec embeddings
- Elasticsearch index with hybrid BM25 + kNN and tier-weighted RRF
- Tier-separated RAG prompt; CLI and Streamlit UI
- 67 tests including the full Big List of Naughty Strings

**Demo:** ask the bot about parking variances, get four real cited ordinances.

**Hurdle story:** *"We planned a whole PDF pipeline and deleted it on day one
after finding the Legistar JSON API."*

---

## Sprint 1 — Evaluation and retrieval quality

Presentation 1. The theme is **"we can prove it works,"** which is a stronger
demo than a second data source.

- [x] `make eval-set` builds 38 questions (generated lookups with exact ground
      truth + handwritten semantic/community); `make eval` reports Recall@5,
      MRR, and broad precision@5 across bm25 / knn / hybrid
- [x] Widened ingestion to 2024–2025 — **6,339 chunks**, both tiers live
- [x] Compared the three retrieval modes: hybrid **0.974** Recall@5 vs 0.947
      bm25-only and 0.553 knn-only. The per-type table is the slide
- [x] Fixed two defects the eval exposed: a dead `file_number` boost
      (0.062 → 1.000) and a labelling bug in our own eval set
- [x] Fixed `district_change`: structured `from_district`/`to_district`
      attributes plus vocabulary-validated query filtering. Precision@5 0.507 →
      **1.000**, isolated with `cite eval --no-filters`
- [x] Stratified the eval sampling — the category had n=1, which could not have
      detected a fix either way
- [ ] Tune RRF weights and `title` boost now that there are numbers to move

**Demo:** the eval table, and the two bugs it caught that were invisible without
measurement — the strongest possible argument for building the harness first.

---

## Sprint 2 — The community tier

Presentation 2. This is where the product stops being a document search engine.

- [x] ~~Register a Reddit script app~~ — **blocked by Reddit's new manual review.**
      Solved by reading the Arctic Shift research archive instead; 90 r/Columbus
      threads with comments are already indexed, no credentials required
- [ ] Optionally apply for official Data API access in parallel (`REDDIT_BACKEND=oauth`
      is the whole migration if it lands) — but nothing blocks on it
- [ ] Build the two-tier eval set: questions where the record and the chatter
      **disagree**
- [ ] Measure the leak rate: how often does the model state a community claim as
      fact? Report the number, even if it is bad
- [ ] Tune `tier_weights` against that measurement instead of by feel
- [ ] Add recency boosting (a 2025 ordinance should beat a 2019 one)

**Demo:** the Bethesda Ave case — the ordinance says 40 apartments approved, the
thread says it was cancelled. Show the bot leading with the record, attributing
the rumor, and flagging the conflict.

**Hurdle story:** *"Reddit closed the door mid-project — manual review for every
new app, and 403 on every unauthenticated path. We rejected Devvit (wrong
architecture), PRAW (same locked API), and proxy workarounds (circumventing an
access control), and read a public research archive instead. Here is the backend
abstraction that makes the official API a one-line switch if it ever opens."*

---

## Sprint 3 — Hardening and the adversarial demo

Presentation 3. Own the security requirement instead of waiting to be tested on it.

- [ ] Rotate the test-focused engineer role; that person's job is to break it
- [ ] Live-demo the Big List of Naughty Strings against the UI
- [ ] Build a prompt-injection corpus: plant hostile text in an indexed document
      and show the fencing hold
- [ ] Rate limiting and query cost caps
- [ ] Structured logging so failures are diagnosable during a live demo
- [ ] Error states in the UI for every dependency being down

**Demo:** try to break it live, on purpose, and fail.

---

## Sprint 4 — Polish and the showcase

Presentation 4 + final. Deliverables due: project copy, documentation, design
document, showcase poster.

- [ ] Map view — every ordinance has an address; plot them
- [ ] "What's happening near me?" — address-based neighborhood summary
- [ ] Answer streaming, so a 25-second local generation feels responsive
- [ ] One-command setup verified on a machine that has never run the project
- [ ] Showcase poster: architecture diagram, the two-tier problem, eval numbers
- [ ] Final presentation: the arc from "we'll parse PDFs" to a measured system

---

## Team practices (from the syllabus)

- **Rotating test-focused engineer** each sprint — their job is to break the
  build before the professor does
- **No pushing to `main`.** Pull requests only. `make test` must pass before merge
- **Presentation dry run** the day before, on a teammate's laptop, not the one it
  was built on
- **Every sprint needs a hurdle story.** Write it down when it happens; you will
  not remember it three weeks later
