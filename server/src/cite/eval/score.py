"""Score retrieval against a labelled question set.

WHAT THIS MEASURES
------------------
Retrieval only -- not answer quality. Retrieval is the half that can be scored
objectively: either the ordinance that answers the question came back in the top
k, or it did not. Answer quality needs human judgement.

  Recall@k     fraction of questions where at least one relevant document was
               retrieved. "Did the right ordinance get in front of the model at
               all?" -- if it did not, no prompt can rescue the answer.
  MRR          mean reciprocal rank of the first relevant document. Rewards
               position 1 over position 6, which matters because an LLM attends
               unevenly across a long context.
  Precision@k  fraction of returned documents that are relevant. This is the
               metric that means something for BROAD questions ("what parking
               variances exist?"), where hundreds of documents are correct and
               recall is trivially satisfied. Reported for `scope: broad` only.
  Voice@k      for `community` questions only: fraction where a relevant
               COMMUNITY passage is in the top k. Recall alone cannot see this
               -- "what do people think about tax abatements?" is a hit on a
               council ordinance that mentions one, with no resident in sight.

Running all three retrieval modes is what makes the hybrid decision falsifiable
rather than a design assertion. See docs/DESIGN.md section 2b.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from ..esindex import hybrid_search
from .questions import ANSWER_PHRASES

MODES: dict[str, tuple[str, ...]] = {
    "bm25": ("bm25",),
    "knn": ("knn",),
    "hybrid": ("bm25", "knn"),
}


def evaluate(
    es,
    embedder,
    questions: Sequence[dict[str, Any]],
    retrievers: Sequence[str],
    k: int,
    index: str,
    structured_filters: bool = True,
    recency: bool = True,
    pin_identifiers: bool = True,
    rrf_weights: dict[str, float] | None = None,
    min_community_similarity: float | None = None,
) -> dict[str, Any]:
    """Run one retrieval mode over the whole question set.

    `structured_filters=False` disables query-time attribute filtering,
    `recency=False` disables the age decay, and `pin_identifiers=False` disables
    exact file-number pinning. All exist for the same reason: to isolate what a
    feature actually contributes rather than crediting it for gains that came
    from elsewhere. `rrf_weights` overrides the configured fusion weights.
    """
    hits_at_k = 0
    reciprocal_ranks: list[float] = []
    per_type: dict[str, list[int]] = defaultdict(list)
    per_type_precision: dict[str, list[float]] = defaultdict(list)
    broad_precisions: list[float] = []
    misses: list[dict[str, Any]] = []
    community_voices: list[int] = []
    answers: list[int] = []

    for question in questions:
        expected = set(question["relevant_doc_ids"])
        results = hybrid_search(
            es,
            question["question"],
            embedder,
            index=index,
            k=k,
            retrievers=retrievers,
            # `{}` skips query understanding; `None` runs it.
            attributes=None if structured_filters else {},
            recency_half_life_days=None if recency else 0,
            pin_identifiers=pin_identifiers,
            rrf_weights=rrf_weights,
            min_community_similarity=min_community_similarity,
        )
        retrieved = [h["_source"]["doc_id"] for h in results]

        if question.get("type") == "community":
            community_voices.append(int(any(
                h["_source"].get("tier") == "community" and h["_source"]["doc_id"] in expected
                for h in results
            )))

        phrases = question.get("answer_phrases") or ANSWER_PHRASES.get(question["question"])
        if phrases:
            seen = " ".join(" ".join(h["_source"].get("text", "").split()) for h in results).lower()
            answers.append(int(any(" ".join(p.split()).lower() in seen for p in phrases)))

        rank = next((i for i, d in enumerate(retrieved, 1) if d in expected), None)
        hits_at_k += int(rank is not None)
        reciprocal_ranks.append(1.0 / rank if rank else 0.0)
        per_type[question.get("type", "unknown")].append(int(rank is not None))

        # For broad questions "did we get one right" is trivial; what matters is
        # how much of the page is on-topic.
        if question.get("scope") == "broad" and retrieved:
            precision = sum(1 for d in retrieved if d in expected) / len(retrieved)
            broad_precisions.append(precision)
            per_type_precision[question.get("type", "unknown")].append(precision)

        if rank is None:
            misses.append({
                "question": question["question"],
                "expected": sorted(expected)[:3],
                "got": retrieved[:3],
            })

    total = len(questions) or 1
    return {
        "recall_at_k": hits_at_k / total,
        "mrr": sum(reciprocal_ranks) / total,
        "n": len(questions),
        "per_type": {t: sum(v) / len(v) for t, v in sorted(per_type.items())},
        "per_type_precision": {
            t: sum(v) / len(v) for t, v in sorted(per_type_precision.items())
        },
        "broad_precision": (
            sum(broad_precisions) / len(broad_precisions) if broad_precisions else None
        ),
        "community_voice": (
            sum(community_voices) / len(community_voices) if community_voices else None
        ),
        # Of the questions with an answer line, the share whose retrieved
        # chunks (what the model reads) contain it. See questions.ANSWER_PHRASES.
        "answer_at_k": sum(answers) / len(answers) if answers else None,
        "answer_n": len(answers),
        "misses": misses,
    }


def format_report(results: dict[str, dict[str, Any]], k: int, verbose: bool = False) -> str:
    """Render the comparison table the sprint demo actually shows."""
    modes = list(results)
    lines: list[str] = []

    header = f"{'mode':<10} {'Recall@' + str(k):>10} {'MRR':>8} {'BroadP@' + str(k):>10}"
    lines.append(header)
    lines.append("-" * len(header))
    for mode in modes:
        r = results[mode]
        precision = f"{r['broad_precision']:.3f}" if r["broad_precision"] is not None else "-"
        lines.append(f"{mode:<10} {r['recall_at_k']:>10.3f} {r['mrr']:>8.3f} {precision:>10}")

    all_types = sorted({t for r in results.values() for t in r["per_type"]})
    if all_types:
        width = max(len(t) for t in all_types) + 2
        lines.append("")
        lines.append(f"Recall@{k} by question type")
        lines.append(f"{'type':<{width}}" + "".join(f"{m:>10}" for m in modes))
        lines.append("-" * (width + 10 * len(modes)))
        for qtype in all_types:
            row = f"{qtype:<{width}}"
            for mode in modes:
                value = results[mode]["per_type"].get(qtype)
                row += f"{value:>10.3f}" if value is not None else f"{'-':>10}"
            lines.append(row)

    # Precision by type, for the broad question types where recall is trivially
    # satisfied and "how much of the page is on-topic" is the real question.
    precision_types = sorted({t for r in results.values() for t in r["per_type_precision"]})
    if precision_types:
        width = max(len(t) for t in precision_types) + 2
        lines.append("")
        lines.append(f"Precision@{k} by question type (broad questions only)")
        lines.append(f"{'type':<{width}}" + "".join(f"{m:>10}" for m in modes))
        lines.append("-" * (width + 10 * len(modes)))
        for qtype in precision_types:
            row = f"{qtype:<{width}}"
            for mode in modes:
                value = results[mode]["per_type_precision"].get(qtype)
                row += f"{value:>10.3f}" if value is not None else f"{'-':>10}"
            lines.append(row)

    if any(results[m].get("community_voice") is not None for m in modes):
        lines.append("")
        lines.append(f"Voice@{k}: a relevant community passage in the top {k} (community questions)")
        row = f"{'community':<12}"
        for mode in modes:
            value = results[mode].get("community_voice")
            row += f"{value:>10.3f}" if value is not None else f"{'-':>10}"
        lines.append(row)

    if any(results[m].get("answer_at_k") is not None for m in modes):
        n = next(results[m]["answer_n"] for m in modes if results[m].get("answer_n"))
        lines.append("")
        lines.append(f"Answer@{k}: the answering line is in a retrieved chunk ({n} questions)")
        row = f"{'answer':<12}"
        for mode in modes:
            value = results[mode].get("answer_at_k")
            row += f"{value:>10.3f}" if value is not None else f"{'-':>10}"
        lines.append(row)

    if verbose:
        for mode in modes:
            misses = results[mode]["misses"]
            if not misses:
                continue
            lines.append("")
            lines.append(f"--- {mode}: {len(misses)} misses ---")
            for miss in misses:
                lines.append(f"  Q: {miss['question']}")
                lines.append(f"     expected: {miss['expected']}")
                lines.append(f"     got     : {miss['got']}")

    if "hybrid" in results and len(modes) > 1:
        best_single = max(
            (results[m]["recall_at_k"] for m in modes if m != "hybrid"), default=0.0
        )
        delta = results["hybrid"]["recall_at_k"] - best_single
        verdict = "hybrid wins" if delta > 0 else ("tie" if delta == 0 else "hybrid LOSES")
        lines.append("")
        lines.append(f"Hybrid vs best single retriever: {delta:+.3f} Recall@{k}  ({verdict})")

    return "\n".join(lines)
