# Week 2 email to Dr. Vernier

*The syllabus asks for a paragraph describing the planned project, how
Elasticsearch will be used, and implementation ideas. Draft below — replace the
team name and roster, then send.*

---

**Subject:** CSE 5914 Project Proposal — [Team Name]

Dr. Vernier,

Our team ([names]) is building **Cite Columbus**, a retrieval-augmented
question answering system for City of Columbus public records. A resident can ask
something like *"what was rezoned on Parsons Avenue this year?"* or *"are they
approving apartments near German Village?"* and get a plain-English answer with a
citation linking to the actual city ordinance.

**How we use Elasticsearch.** It is our vector store and our keyword engine at
once. We index each document chunk with both an `english`-analyzed text field and
a 768-dimension `dense_vector`, then run BM25 and kNN searches independently and
fuse the two ranked lists with Reciprocal Rank Fusion. We implemented RRF
ourselves rather than using the built-in retriever, partly because it is not
available under the free Basic license and partly because doing it by hand lets
us fold in a source-weighting step. The hybrid approach matters for this corpus:
users search for exact street addresses and case numbers, where BM25 wins
decisively, but also for concepts like "apartments," which never appear in an
ordinance that says "multi-unit residential dwellings."

**Data sources and implementation.** Everything is Python. We initially planned to
scrape meeting PDFs, but found that Columbus's Legistar system exposes a public,
unauthenticated JSON API that returns the full plain text of every ordinance plus
structured metadata (status, committee, dates, file number) — so we deleted the
PDF pipeline entirely. We supplement it with code enforcement cases from the
Columbus open data portal, and with posts from r/Columbus for community context.
Embeddings and generation both run locally through Ollama (`nomic-embed-text` and
`qwen3.5:9b`), so the project needs no API keys and no resident's question leaves
the machine. The interface is Streamlit, with a CLI we use for tuning.

**The problem we are most interested in.** Our two corpora disagree about what
"true" means. A Legistar ordinance is the legally binding record; a Reddit comment
is an opinion, and sometimes a confidently wrong one. A naive RAG pipeline blends
them into one authoritative-sounding voice, which for a civic tool is actively
harmful. We tag every document with a source tier and defend the boundary in three
places: down-weighting community sources during rank fusion, giving the two tiers
separate labeled blocks in the prompt with instructions never to merge them, and
rendering official records and community opinion with visually distinct badges in
the UI. We have a test that seeds a real ordinance against a contradicting Reddit
post and asserts the legal record wins.

We have a working prototype indexing about 1,200 chunks from real 2025 Columbus
records, with 67 tests passing — including every entry of the Big List of Naughty
Strings, since you mentioned you would test our input handling. Happy to demo it
whenever it is useful.

Thanks,
[Name], on behalf of [Team Name]
