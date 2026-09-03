# Viability Assessment

*Written after building a working end-to-end prototype, not before.*

**Verdict: viable, and easier than we planned for.** The riskiest assumption in
the original pitch turned out to be wrong in our favor, and the hardest remaining
problem is the interesting one.

---

## What we validated by building it

| Assumption in the original pitch | Reality | Impact |
|---|---|---|
| "Columbus publishes minutes as PDFs; we'll need `pdfplumber`" | **False.** Legistar exposes a public JSON API with full ordinance text and structured metadata | Deleted an entire sprint of work |
| "Use Elasticsearch as the vector store" | Confirmed. 768d dense vectors + BM25, 1,197 chunks indexed locally | Course requirement satisfied |
| "Free-tier LLM API (Gemini/Groq)" | Unnecessary. Fully local via Ollama | No keys, no quotas, no privacy question |
| "Pull community sentiment from the Columbus subreddit" | **True, but not via Reddit's API.** Reddit now manually reviews every new app, and all unauthenticated paths 403 | Solved by reading the Arctic Shift research archive instead — no credentials |
| "Context weighting will be the main hurdle" | **True.** Still the hardest part, and now the most interesting | See below |

---

## Measured results

Everything below is from the working prototype on real data, not projection.

- **6,339 chunks** indexed from real Columbus records spanning 2024–2025: 400
  ordinances, 800 code enforcement cases, and 140 r/Columbus + r/OSU threads with
  their comments — **5,685 official / 654 community**, so both tiers are live.
- **Retrieval measured, not asserted**: Recall@5 of **0.974** and MRR **0.934**
  for hybrid search over a 38-question eval set, versus 0.947 for keyword-only
  and 0.553 for vector-only. `make eval` reproduces it.
- **~25 seconds** end-to-end for a full local RAG answer (retrieval + 9B model
  generation) on a laptop. Retrieval alone is well under a second.
- **0.81 cosine similarity** between *"what was rezoned on Rathmell Road?"* and
  the matching ordinance.
- **106 tests passing**, including all ~500 entries of the Big List of Naughty
  Strings and 39 network-free tests covering both Reddit backends.
- Answers are **correct and cited**. Asked which council variances were granted
  for parking requirements in 2025, the bot returned four real ordinances with
  their file numbers, addresses, the specific code sections varied, and links to
  columbus.legistar.com. We spot-checked them against the public record.

---

## What is genuinely hard

**Context weighting is the real research problem**, exactly as the original pitch
predicted. Down-weighting community sources during retrieval and separating the
tiers in the prompt is implemented and tested. But the prompt layer is a
*prompt* — it is not a guarantee, and a confident block of retrieved text can
still pull a small local model off-script. Measuring that leak rate is Sprint 3
work, and it is a better presentation topic than anything else in the project.

**Evaluation is unsolved.** We have no ground-truth question set yet, so
"retrieval got better" is currently a judgment call. Building ~30 hand-labeled
questions is the highest-value unglamorous work available and is scheduled for
Sprint 2.

**The two-tier behaviour now works on real data.** Asked *"What is the ZoneIn
rezoning plan and how do residents feel about it?"*, the bot answered under a
**"Community Feelings (Community Voices)"** heading, attributed every resident
claim ("one resident asked…", "a commenter clarified…"), and volunteered the
epistemic gap unprompted: *"the official records provided do not mention data
centers or the specific 'ZoneIn' initiative name, while community voices discuss
these topics but do not cite specific ordinance numbers."* That is exactly the
behaviour the design targets, observed rather than hoped for.

**Recency and coverage.** We index a slice (2025, two committees), not the whole
corpus. Ingestion is incremental and re-runnable — chunk ids are deterministic —
but nothing refreshes automatically yet.

---

## Risks, honestly

| Risk | Likelihood | Mitigation |
|---|---|---|
| Legistar API changes or rate-limits us | Low | Ingestion sits behind `SourceDocument`, so a PDF fallback is one module. Re-ingest is idempotent (deterministic chunk ids), and we self-throttle to 4 req/sec |
| Arctic Shift archive goes away or slows down | Medium | Both Reddit backends sit behind one factory, so official API access (if approved) is a one-line switch. Code enforcement data keeps a second source live regardless |
| Reddit API approval never arrives | **High** | Already mitigated — the archive is the default and needs no approval. Nothing in the project blocks on it |
| Local LLM too slow on a teammate's laptop | Medium | Model is configurable; `qwen3.5:4b` and `llama3.2:3b` are already pulled. Cloud providers and the extractive fallback both work |
| Bot presents a rumor as law | **Low but high-impact** | Three-layer defense (§3 of DESIGN.md), tested. This is the risk worth talking about |
| Scope creep into a general "Columbus assistant" | High | Keep the question narrow: *what did the city decide about this place, and what do people say about it?* |

---

## Recommendation

Proceed. The foundation is built and working; the remaining sprints are about
**depth over breadth** — evaluation, the community tier, and measuring how well
the legal/opinion separation actually holds. Resist adding a fourth and fifth
data source. One well-evaluated bot that never confuses a rumor for an ordinance
is a far better final presentation than a broad one that sometimes does.
