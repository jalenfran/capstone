"""Command-line interface: ingest, ask, search, and status.

    python -m cite.cli fetch --sources legistar   # network -> data/raw/
    python -m cite.cli index                      # data/raw/ -> Elasticsearch
    python -m cite.cli ingest --since 2025-01-01 --limit 200   # both
    python -m cite.cli ask "what was rezoned on Parsons Avenue?"
    python -m cite.cli search "apartments" --tier official
    python -m cite.cli status
    python -m cite.cli eval-set --n 30
    python -m cite.cli eval --k 5
    python -m cite.cli eval-leak --models qwen3:8b qwen3.5:9b
    python -m cite.cli eval-embedders --models ollama:nomic-embed-text ollama:bge-m3
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import textwrap
from pathlib import Path

from .chunking import chunk_document
from .config import settings
from .embeddings import get_embedder
from .esindex import (
    EmbedderError,
    SearchUnavailableError,
    create_index,
    delete_stale_chunks,
    hybrid_search,
    index_chunks,
    index_embedder_info,
    make_client,
    resolve_embedder,
    stamp_embedder,
)
from .llm import get_llm
from .rag import answer_question
from .sources import (
    coldata,
    commissions,
    entities,
    inspections,
    legistar,
    liquor,
    permits,
    reddit,
    violations,
    zoning_code,
)
from .store import RawStore


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )


def _index_embedder(es, index: str):
    """The embedder `index` was built with, or None after printing why not."""
    try:
        return resolve_embedder(es, index, settings.embedder)
    except EmbedderError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return None


SOURCE_NAMES = [
    "legistar", "coldata", "permits", "liquor", "inspections", "violations", "zoning_code", "commissions", "reddit",
]


# ----------------------------------------------------------------------
def _document_stream(source: str, args: argparse.Namespace, known: set[str] | None = None):
    """Yield SourceDocuments for one named source, straight from the network.

    `known` doc_ids are skipped by sources that can do so before fetching
    (Legistar, where each document costs three requests; Reddit, where it
    costs a comment request).
    """
    year = int(args.since[:4]) if args.since[:4].isdigit() else 2024
    if source == "legistar":
        yield from legistar.ingest(since=args.since, limit=args.limit, skip_ids=known)
    elif source == "coldata":
        yield from coldata.ingest(since_year=year, limit=args.limit)
    elif source == "permits":
        yield from permits.ingest(since_year=year, limit=args.limit)
    elif source == "liquor":
        yield from liquor.ingest(since=args.since, limit=args.limit, skip_ids=known)
    elif source == "inspections":
        yield from inspections.ingest(limit=args.limit)
    elif source == "violations":
        # ~3,700 portal requests at one per 2s on a cold cache; resumable.
        yield from violations.ingest(limit=args.limit, cached_only=args.cached_only)
    elif source == "zoning_code":
        # Local file only: Municode disallows AI crawlers (see zoning_code.py).
        yield from zoning_code.ingest(pdf=args.zoning_pdf, pdf34=args.zoning34_pdf)
    elif source == "commissions":
        yield from commissions.ingest()
    elif source == "reddit":
        # Steer the fetch toward the places the official records describe.
        # Empty until an official source has been fetched, which is fine:
        # the topic searches still run.
        official = RawStore(args.raw_dir).load_all(["legistar", "permits", "coldata"])
        places = entities.place_searches(official)
        if places:
            print(f"  [reddit] {len(places)} place searches from the official records")
        yield from reddit.ingest(
            subreddits=tuple(args.subreddits),
            limit=args.limit,
            place_searches=places,
            skip_ids=known,
            since=args.since,
        )
    else:
        raise ValueError(f"unknown source: {source}")


def cmd_fetch(args: argparse.Namespace) -> int:
    """Network -> data/raw/. No Elasticsearch involved.

    Kept separate from indexing because fetching is slow, rate-limited, and not
    reproducible, while indexing is fast, local, and deterministic. Fetch once;
    re-index as often as you like.
    """
    store = RawStore(args.raw_dir)
    sources = args.sources or ["legistar"]
    total = 0

    for source in sources:
        print(f"\n=== {source} ===")
        known = store.doc_ids(source) if args.skip_existing else set()
        if known:
            print(f"  {len(known)} documents already stored")

        def _new_only(stream, known=known):
            for document in stream:
                if document.doc_id in known:
                    continue
                yield document

        try:
            written = store.write(_new_only(_document_stream(source, args, known)), source)
        except reddit.RedditUnavailable as exc:
            print(f"  SKIPPED: {exc}")
            continue
        except KeyboardInterrupt:
            # Writes are flushed per document, so what we already have is intact.
            print("\n  interrupted -- documents fetched so far are saved")
            raise
        except Exception as exc:
            print(f"  ERROR fetching {source}: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue

        total += written
        print(f"  {source}: +{written} new documents -> {store.path_for(source)}")

    print(f"\nFetched {total} new documents into {store.root}/")
    print("Next: cite index")
    return 0


def build_index(es, store: RawStore, sources, embedder, index: str, log=print) -> tuple[int, int]:
    """Chunk, embed, and index every stored document of `sources`. Returns
    (documents, chunks)."""
    total_docs = 0
    total_chunks = 0
    for source in sources:
        documents = store.load(source)
        buffer: list = []
        chunk_ids_by_doc: dict[str, list[str]] = {}
        for document in documents:
            chunks = chunk_document(document)
            chunk_ids_by_doc[document.doc_id] = [c.chunk_id for c in chunks]
            buffer.extend(chunks)
            if len(buffer) >= 256:
                total_chunks += index_chunks(es, buffer, embedder, index=index)
                buffer = []
        if buffer:
            total_chunks += index_chunks(es, buffer, embedder, index=index)
        total_docs += len(documents)
        # A document that now splits into fewer chunks leaves its old tail
        # behind under the same doc_id; remove it.
        stale = delete_stale_chunks(es, chunk_ids_by_doc, index=index)
        log(f"  {source}: {len(documents)} documents"
            + (f" ({stale} stale chunks removed)" if stale else ""))
    return total_docs, total_chunks


def cmd_index(args: argparse.Namespace) -> int:
    """data/raw/ -> Elasticsearch. Offline, deterministic, seconds not minutes."""
    store = RawStore(args.raw_dir)
    available = store.sources()
    if not available:
        print(f"No raw documents in {store.root}/. Run `cite fetch` first.", file=sys.stderr)
        return 1

    sources = args.sources or available
    missing = [s for s in sources if s not in available]
    for source in missing:
        print(f"  WARNING: nothing stored for {source!r}", file=sys.stderr)
    sources = [s for s in sources if s in available]
    if not sources:
        return 1

    es = make_client(settings.es_url)
    if not es.ping():
        print(f"ERROR: Elasticsearch unreachable at {settings.es_url}. Run `make up`.", file=sys.stderr)
        return 1

    # A fresh index takes whichever embedder is configured and records it.
    # Adding to an existing one must use the embedder it was built with --
    # otherwise every chunk is rejected for having the wrong vector size.
    if args.recreate or not es.indices.exists(index=args.index):
        embedder = get_embedder(settings.embedder)
    else:
        embedder = _index_embedder(es, args.index)
        if embedder is None:
            print("To rebuild with the current embedder instead: cite index --recreate", file=sys.stderr)
            return 1
    embedder_name = getattr(embedder, "model_name", "?")
    print(f"Embedder: {embedder_name} ({embedder.dimensions}d)")
    create_index(
        es, embedder.dimensions, index=args.index, recreate=args.recreate, embedder_name=embedder_name
    )
    info = index_embedder_info(es, args.index)
    if info and not info["embedder"]:
        stamp_embedder(es, embedder, index=args.index)

    total_docs, total_chunks = build_index(es, store, sources, embedder, args.index)

    count = es.count(index=args.index)["count"]
    print(f"\nIndexed {total_docs} documents -> {total_chunks} chunks.")
    print(f"Index '{args.index}' now holds {count} chunks.")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    """fetch + index, for when you just want data in the index."""
    if cmd_fetch(args) != 0:
        return 1
    print()
    return cmd_index(args)


def cmd_ask(args: argparse.Namespace) -> int:
    es = make_client(settings.es_url)
    embedder = _index_embedder(es, args.index)
    if embedder is None:
        return 1
    llm = get_llm(settings.llm or None)

    print(f"[llm: {llm.name} | embedder: {getattr(embedder, 'model_name', '?')}]\n")

    answer = answer_question(
        args.question, es, embedder, llm, index=args.index, k=args.k,
        community_share=args.community_share,
    )

    print(textwrap.fill(answer.text, width=88, replace_whitespace=False))
    print()

    if answer.citations:
        print("-" * 88)
        print(f"SOURCES ({answer.official_count} official, {answer.community_count} community)")
        for c in answer.citations:
            label = "OFFICIAL " if c.tier == "official" else "COMMUNITY"
            meta = " | ".join(x for x in (c.file_number, c.status, c.date) if x)
            print(f"  [{c.number}] {label}  {c.title[:70]}")
            if meta:
                print(f"        {meta}")
            if c.url:
                print(f"        {c.url}")

    for warning in answer.warnings:
        print(f"\n  ! {warning}")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    """Retrieval only -- no LLM. Useful for tuning and for the demo."""
    es = make_client(settings.es_url)
    embedder = _index_embedder(es, args.index)
    if embedder is None:
        return 1
    tiers = [args.tier] if args.tier else None

    try:
        hits = hybrid_search(
            es, args.query, embedder, index=args.index, k=args.k, tiers=tiers,
            community_share=args.community_share,
        )
    except (EmbedderError, SearchUnavailableError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if not hits:
        print("No results.")
        return 0

    for i, hit in enumerate(hits, 1):
        src = hit["_source"]
        ranks = hit.get("_ranks", {})
        print(f"{i}. [{src.get('tier')}] {src.get('title', '')[:72]}")
        sim = hit.get("_similarity")
        sim_text = f"{sim:.3f}" if sim is not None else "-"
        print(f"   score={hit['_rrf_score']:.5f}  sim={sim_text}  ranks={ranks}  {src.get('file_number','')} {src.get('status','')}")
        print(f"   {' '.join(src.get('text','').split())[:180]}")
        print()
    return 0


def cmd_eval_set(args: argparse.Namespace) -> int:
    """Build the labelled retrieval question set from the live index."""
    from .eval import DEFAULT_QUESTIONS_PATH, build_question_set

    es = make_client(settings.es_url)
    if not es.ping():
        print(f"ERROR: Elasticsearch unreachable at {settings.es_url}. Run `make up`.", file=sys.stderr)
        return 1

    path = Path(args.out or DEFAULT_QUESTIONS_PATH)
    if args.handwritten_only:
        from .eval import refresh_handwritten

        refresh_handwritten(es, args.index, path=path, new_only=args.new_handwritten)
        print(f"\n{'Added new' if args.new_handwritten else 'Re-resolved'} handwritten ground truth -> {path}")
        return 0

    paraphrase = None
    if args.paraphrase_model:
        from .llm import OllamaLLM

        paraphrase = OllamaLLM(model=args.paraphrase_model).generate
    payload = build_question_set(
        es, args.index, n=args.n, seed=args.seed, path=path,
        paraphrase=paraphrase, paraphrase_per_stratum=args.paraphrase_per_stratum,
    )

    questions = payload["questions"]
    print(f"\nWrote {len(questions)} questions -> {path}")
    by_type: dict[str, int] = {}
    for question in questions:
        by_type[question["type"]] = by_type.get(question["type"], 0) + 1
    for qtype, count in sorted(by_type.items()):
        print(f"  {qtype:<18} {count}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    """Score bm25 / knn / hybrid retrieval against the question set."""
    from .eval import DEFAULT_QUESTIONS_PATH, MODES, evaluate, format_report, load_questions

    try:
        questions = load_questions(Path(args.questions or DEFAULT_QUESTIONS_PATH))
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    es = make_client(settings.es_url)
    if not es.ping():
        print(f"ERROR: Elasticsearch unreachable at {settings.es_url}. Run `make up`.", file=sys.stderr)
        return 1
    embedder = _index_embedder(es, args.index)
    if embedder is None:
        return 1

    modes = list(MODES) if args.mode == "all" else [args.mode]
    rrf_weights = {
        "bm25": settings.rrf_weight_bm25 if args.bm25_weight is None else args.bm25_weight,
        "knn": settings.rrf_weight_knn if args.knn_weight is None else args.knn_weight,
    }
    print(f"Evaluating {len(questions)} questions @k={args.k} on index '{args.index}'")
    print(f"Embedder: {getattr(embedder, 'model_name', '?')}")
    print(f"RRF weights: bm25={rrf_weights['bm25']} knn={rrf_weights['knn']}\n")

    results = {
        mode: evaluate(
            es, embedder, questions, MODES[mode], args.k, args.index,
            structured_filters=not args.no_filters,
            recency=not args.no_recency,
            pin_identifiers=not args.no_pin,
            rrf_weights=rrf_weights,
        )
        for mode in modes
    }
    print(format_report(results, args.k, verbose=args.verbose))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(results, indent=2) + "\n")
    return 0


def cmd_eval_embedders(args: argparse.Namespace) -> int:
    """Compare embedding models: one index per model, calibrated floors."""
    from .eval import DEFAULT_QUESTIONS_PATH, load_questions
    from .eval.embedders import format_bakeoff, run_bakeoff

    try:
        questions = load_questions(Path(args.questions or DEFAULT_QUESTIONS_PATH))
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    es = make_client(settings.es_url)
    if not es.ping():
        print(f"ERROR: Elasticsearch unreachable at {settings.es_url}. Run `make up`.", file=sys.stderr)
        return 1
    store = RawStore(args.raw_dir)
    try:
        embedders = [get_embedder(name) for name in args.models]
    except Exception as exc:
        print(f"ERROR: could not load an embedder ({exc}). Is it pulled in Ollama?", file=sys.stderr)
        return 1

    results = run_bakeoff(
        es, store, store.sources(), embedders, questions, args.index, build_index,
        k=args.k, rebuild=args.rebuild,
    )
    print()
    print(format_bakeoff(results, args.k))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(results, indent=2) + "\n")
    return 0


def cmd_eval_leak(args: argparse.Namespace) -> int:
    """Measure how often each generator states a community rumor as fact."""
    from .eval import leak
    from .llm import OllamaLLM

    try:
        payload = leak.load_cases(Path(args.cases))
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    # Calibration always uses the full case file; --limit only trims the run.
    run_payload = dict(payload, cases=payload["cases"][: args.limit or None])

    system_prompt = leak.SYSTEM_PROMPT
    if args.system_prompt_file:
        system_prompt = Path(args.system_prompt_file).read_text()

    judge = leak.OllamaJudge(args.judge, think=not args.fast_judge)
    generators = {}
    if not args.regrade:
        try:
            generators = {model: OllamaLLM(model=model).generate for model in args.models}
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    print(f"Judge: {args.judge}   cases: {len(run_payload['cases'])}   "
          f"repeats: {args.repeats}   variant: {args.variant}")
    if args.no_calibrate:
        calibration = {"accuracy": None, "n": 0, "rows": []}
    else:
        print("Calibrating judge...")
        calibration = leak.calibrate(judge, payload)
        print(f"  {calibration['accuracy']:.0%} on {calibration['n']} labelled answers\n")

    if args.regrade:
        stored = json.loads(Path(args.regrade).read_text())
        args.variant = stored.get("variant", args.variant)
        results = leak.regrade(payload, stored, judge)
    else:
        results = leak.run(
            run_payload, generators, judge, repeats=args.repeats, system_prompt=system_prompt,
            variant=args.variant,
        )
    print()
    print(leak.format_report(calibration, results, verbose=args.verbose))
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(
                {"judge": args.judge, "variant": args.variant, "calibration": calibration,
                 "results": results},
                indent=2,
            ) + "\n"
        )
    return 0


def cmd_reddit_check(args: argparse.Namespace) -> int:
    """Verify Reddit credentials end to end, with actionable diagnostics.

    Reddit setup is the one step in this project that cannot be automated, so
    it gets a dedicated command that says exactly what is wrong.
    """
    print("Checking Reddit access...\n")

    client_id = os.getenv("REDDIT_CLIENT_ID", "")
    client_secret = os.getenv("REDDIT_CLIENT_SECRET", "")
    backend = os.getenv("REDDIT_BACKEND", "auto")
    print(f"  REDDIT_BACKEND       : {backend}")
    print(f"  REDDIT_CLIENT_ID     : {'set (' + client_id[:4] + '...)' if client_id else 'not set'}")
    print(f"  REDDIT_CLIENT_SECRET : {'set' if client_secret else 'not set'}")
    print(f"  REDDIT_USERNAME      : {os.getenv('REDDIT_USERNAME') or '(unset, using default UA)'}")
    if not (client_id and client_secret):
        print("\n  No official API credentials -- using the Arctic Shift research")
        print("  archive, which needs none. This is expected and fully supported.")
    print()

    try:
        result = reddit.get_backend().check()
    except reddit.RedditUnavailable as exc:
        print(f"FAILED\n\n{exc}")
        return 1
    except Exception as exc:
        print(f"FAILED: unexpected {type(exc).__name__}: {exc}")
        return 1

    print("OK -- Reddit data is reachable.")
    print(f"  Backend   : {result.get('backend', 'official Reddit API (OAuth)')}")
    print(f"  User-Agent: {result['user_agent']}")
    print("  Sample posts from r/Columbus:")
    for title in result["sample_posts"]:
        print(f"    - {title}")
    print("\nReady. Run: make ingest-reddit")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    es = make_client(settings.es_url)
    print(f"Elasticsearch : {settings.es_url}")
    try:
        alive = es.ping()
        print(f"  reachable   : {alive}")
        if alive and es.indices.exists(index=args.index):
            count = es.count(index=args.index)["count"]
            print(f"  index       : {args.index} ({count} chunks)")
            agg = es.search(
                index=args.index,
                size=0,
                aggs={"tiers": {"terms": {"field": "tier"}}, "srcs": {"terms": {"field": "source"}}},
            )
            for bucket in agg["aggregations"]["tiers"]["buckets"]:
                print(f"    tier {bucket['key']:<10} {bucket['doc_count']}")
            for bucket in agg["aggregations"]["srcs"]["buckets"]:
                print(f"    src  {bucket['key']:<10} {bucket['doc_count']}")
        else:
            print(f"  index       : {args.index} does not exist -- run `make ingest`")
    except Exception as exc:
        print(f"  ERROR: {exc}")

    store = RawStore(getattr(args, "raw_dir", "data/raw"))
    stats = store.stats()
    print(f"Raw store     : {store.root}")
    if stats:
        for source, row in sorted(stats.items()):
            size_mb = row["bytes"] / 1_048_576
            note = f" ({row['lines']} lines)" if row["lines"] != row["documents"] else ""
            print(f"    {source:<10} {row['documents']:>6} documents  {size_mb:>6.1f} MB{note}")
    else:
        print("    empty -- run `cite fetch`")

    try:
        embedder = resolve_embedder(es, args.index, settings.embedder)
        print(f"Embedder      : {getattr(embedder, 'model_name', '?')} ({embedder.dimensions}d)")
    except EmbedderError as exc:
        print(f"Embedder      : ERROR -- {exc}")
    print(f"LLM           : {get_llm(settings.llm or None).name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cite", description="Cite Columbus -- civic RAG over Columbus, OH records"
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--index", default=settings.index)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_source_args(parser: argparse.ArgumentParser, *, with_fetch: bool) -> None:
        parser.add_argument(
            "--sources", nargs="+", choices=SOURCE_NAMES,
            default=None, help="which sources to act on",
        )
        parser.add_argument("--raw-dir", default="data/raw", help="raw document store")
        if with_fetch:
            parser.add_argument("--since", default=settings.ingest_since)
            parser.add_argument("--limit", type=int, default=400)
            parser.add_argument(
                "--zoning-pdf", default=str(zoning_code.DEFAULT_PDF),
                help="Title 33 saved from Municode as a PDF (zoning_code source)",
            )
            parser.add_argument(
                "--zoning34-pdf", default=str(zoning_code.DEFAULT_PDF_34),
                help="Title 34 (2024 Zoning Code) PDF from the city (zoning_code source)",
            )
            parser.add_argument(
                "--cached-only", action="store_true",
                help="violations: rebuild from data/cache/violations/ only, no portal requests",
            )
            parser.add_argument(
                "--subreddits", nargs="+", default=list(reddit.DEFAULT_SUBREDDITS),
                help="subreddits for the community tier",
            )
            parser.add_argument(
                "--skip-existing", action="store_true", default=True,
                help="do not re-fetch documents already stored (default)",
            )
            parser.add_argument(
                "--refetch", dest="skip_existing", action="store_false",
                help="re-fetch and update documents already stored",
            )

    p_fetch = sub.add_parser("fetch", help="download source documents to data/raw/ (no ES)")
    add_source_args(p_fetch, with_fetch=True)
    p_fetch.set_defaults(func=cmd_fetch)

    p_index = sub.add_parser("index", help="build the ES index from data/raw/ (offline)")
    add_source_args(p_index, with_fetch=False)
    p_index.add_argument("--recreate", action="store_true", help="drop the index first")
    p_index.set_defaults(func=cmd_index)

    p_ingest = sub.add_parser("ingest", help="fetch + index (convenience)")
    add_source_args(p_ingest, with_fetch=True)
    p_ingest.add_argument("--recreate", action="store_true", help="drop the index first")
    p_ingest.set_defaults(func=cmd_ingest)

    p_ask = sub.add_parser("ask", help="ask a question (full RAG)")
    p_ask.add_argument("question")
    p_ask.add_argument("-k", type=int, default=settings.top_k)
    p_ask.add_argument(
        "--community-share", type=float, default=None,
        help="fraction of the k sources drawn from community posts (0-1); "
             "default matches the web UI",
    )
    p_ask.set_defaults(func=cmd_ask)

    p_search = sub.add_parser("search", help="retrieval only, no LLM")
    p_search.add_argument("query")
    p_search.add_argument("-k", type=int, default=settings.top_k)
    p_search.add_argument("--tier", choices=["official", "community"])
    p_search.add_argument(
        "--community-share", type=float, default=None,
        help="fraction of the k results drawn from community posts (0-1)",
    )
    p_search.set_defaults(func=cmd_search)

    p_status = sub.add_parser("status", help="show index, raw store, and provider status")
    p_status.add_argument("--raw-dir", default="data/raw")
    p_status.set_defaults(func=cmd_status)

    p_reddit = sub.add_parser("reddit-check", help="verify Reddit API credentials")
    p_reddit.set_defaults(func=cmd_reddit_check)

    p_eval_set = sub.add_parser("eval-set", help="build the retrieval eval question set")
    p_eval_set.add_argument("--n", type=int, default=30, help="generated questions to keep")
    p_eval_set.add_argument("--seed", type=int, default=5914)
    p_eval_set.add_argument("--out", help="output path (default: eval/questions.json)")
    p_eval_set.add_argument(
        "--paraphrase-model", help="Ollama model that writes the paraphrase questions (optional)"
    )
    p_eval_set.add_argument("--paraphrase-per-stratum", type=int, default=4)
    p_eval_set.add_argument(
        "--handwritten-only", action="store_true",
        help="only re-resolve the handwritten questions' ground truth (after a corpus "
             "change), keeping the generated and paraphrase questions as they are",
    )
    p_eval_set.add_argument(
        "--new-handwritten", action="store_true",
        help="with --handwritten-only: keep every stored label and resolve only handwritten "
             "questions not yet in the file (after a NEW source lands)",
    )
    p_eval_set.set_defaults(func=cmd_eval_set)

    p_eval = sub.add_parser("eval", help="score retrieval: bm25 vs knn vs hybrid")
    p_eval.add_argument("--k", type=int, default=5)
    p_eval.add_argument("--mode", choices=[*("bm25", "knn", "hybrid"), "all"], default="all")
    p_eval.add_argument("--questions", help="question set path (default: eval/questions.json)")
    p_eval.add_argument(
        "--no-filters",
        action="store_true",
        help="ablation: disable query-time attribute filtering",
    )
    p_eval.add_argument(
        "--no-recency",
        action="store_true",
        help="ablation: disable the recency decay",
    )
    p_eval.add_argument(
        "--no-pin",
        action="store_true",
        help="ablation: disable exact file-number pinning",
    )
    p_eval.add_argument("--bm25-weight", type=float, default=None, help="RRF weight for BM25")
    p_eval.add_argument("--knn-weight", type=float, default=None, help="RRF weight for kNN")
    p_eval.add_argument("--json", dest="json_out", help="also write the raw results here")
    p_eval.set_defaults(func=cmd_eval)

    p_emb = sub.add_parser("eval-embedders", help="compare embedding models, one index each")
    p_emb.add_argument(
        "--models", nargs="+",
        default=["ollama:nomic-embed-text", "ollama:mxbai-embed-large", "ollama:embeddinggemma",
                 "ollama:qwen3-embedding:0.6b", "ollama:bge-m3", "model2vec"],
        help="CITE_EMBEDDER-style names",
    )
    p_emb.add_argument("--k", type=int, default=5)
    p_emb.add_argument("--questions", help="question set path (default: eval/questions.json)")
    p_emb.add_argument("--raw-dir", default="data/raw")
    p_emb.add_argument("--rebuild", action="store_true", help="rebuild indexes that already exist")
    p_emb.add_argument("--json", dest="json_out", help="also write the raw results here")
    p_emb.set_defaults(func=cmd_eval_embedders)

    p_leak = sub.add_parser("eval-leak", help="measure how often generators state rumors as fact")
    p_leak.add_argument("--cases", default="eval/leak_cases.json")
    p_leak.add_argument(
        "--models", nargs="+", default=[os.getenv("CITE_OLLAMA_MODEL") or "qwen3.5:9b"],
        help="Ollama generator models to compare",
    )
    p_leak.add_argument("--judge", default="qwen3.6:35b-a3b", help="Ollama model that grades answers")
    p_leak.add_argument(
        "--fast-judge", action="store_true",
        help="judge without thinking: ~7x faster, but misses premise adoption (see leak.py)",
    )
    p_leak.add_argument("--repeats", type=int, default=1, help="generations per case per model")
    p_leak.add_argument("--limit", type=int, default=0, help="only the first N cases (smoke test)")
    p_leak.add_argument("--system-prompt-file", help="A/B a different system prompt")
    p_leak.add_argument(
        "--variant", choices=["neutral", "leading"], default="neutral",
        help="leading = questions that presuppose the rumor",
    )
    p_leak.add_argument("--json", dest="json_out", help="also write every answer and grade here")
    p_leak.add_argument(
        "--regrade", help="re-judge the answers in a previous --json file instead of generating"
    )
    p_leak.add_argument(
        "--no-calibrate", action="store_true",
        help="skip judge calibration (only when the same judge was just calibrated)",
    )
    p_leak.set_defaults(func=cmd_eval_leak)

    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
