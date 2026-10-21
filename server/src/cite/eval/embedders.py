"""Embedding model bake-off: same corpus, same questions, one index per model.

WHY A DEDICATED COMMAND
-----------------------
Comparing embedders by hand means re-indexing, remembering which index holds
which model, and -- the part everyone forgets -- re-tuning the community
similarity floor, whose scale is model-specific. Skip that last step and a model
with "tighter" cosines silently loses every community question to the floor, and
the comparison measures the floor rather than the model.

So each model gets:
  1. its own index, `<base>__<model-slug>`, built from the same data/raw/;
  2. a floor calibrated on questions that have NO community answer (address,
     file number, and permit lookups): the floor is set so that, for
     FLOOR_QUANTILE of those questions, no Reddit thread clears it;
  3. the standard `cite eval` run at that floor.

The calibration is deliberately mechanical, so a new model can be added without
anyone hand-tuning a number.
"""

from __future__ import annotations

import re
import statistics
import time
from collections.abc import Callable, Sequence
from typing import Any

from ..esindex import create_index, hybrid_search, index_embedder_info
from .score import MODES, evaluate

# Question types whose right answer is never a Reddit thread.
OFF_TOPIC_TYPES = ("address_lookup", "file_number", "permit_lookup")

# Fraction of off-topic questions that should cite no community thread at all.
FLOOR_QUANTILE = 0.75


def index_name(base: str, model_name: str) -> str:
    """'columbus_docs' + 'ollama:bge-m3' -> 'columbus_docs__bge-m3'."""
    slug = re.sub(r"[^a-z0-9]+", "-", model_name.removeprefix("ollama:").lower()).strip("-")
    return f"{base}__{slug}"


def _best_community_similarity(es, embedder, index: str, question: str) -> float | None:
    hits = hybrid_search(
        es, question, embedder, index=index, k=6, tiers=["community"],
        min_community_similarity=-1.0, pin_identifiers=False,
    )
    sims = [h["_similarity"] for h in hits if h["_similarity"] is not None]
    return max(sims) if sims else None


def calibrate_floor(
    es, embedder, index: str, questions: Sequence[dict[str, Any]], quantile: float = FLOOR_QUANTILE
) -> dict[str, Any]:
    """Pick the community floor for one embedder (see module docstring)."""
    off_topic = [
        s for q in questions if q["type"] in OFF_TOPIC_TYPES
        for s in [_best_community_similarity(es, embedder, index, q["question"])] if s is not None
    ]
    on_topic = [
        s for q in questions if q["type"] == "community"
        for s in [_best_community_similarity(es, embedder, index, q["question"])] if s is not None
    ]
    if len(off_topic) < 4:
        return {"floor": None, "off_topic_median": None, "on_topic_median": None}
    cuts = statistics.quantiles(off_topic, n=100)
    floor = cuts[min(98, max(0, round(quantile * 100) - 1))]
    return {
        "floor": round(floor, 3),
        "off_topic_median": round(statistics.median(off_topic), 3),
        "on_topic_median": round(statistics.median(on_topic), 3) if on_topic else None,
    }


def run_bakeoff(
    es,
    store,
    sources: Sequence[str],
    embedders: Sequence[Any],
    questions: Sequence[dict[str, Any]],
    base_index: str,
    build: Callable[..., tuple[int, int]],
    k: int = 5,
    rebuild: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Build (or reuse) one index per embedder and evaluate each."""
    results: dict[str, Any] = {}
    for embedder in embedders:
        name = getattr(embedder, "model_name", "?")
        index = index_name(base_index, name)
        base_info = index_embedder_info(es, base_index) or {}
        if base_info.get("embedder") == name and not rebuild:
            index = base_index  # the main index already holds this model's vectors
        seconds = None
        if rebuild or not es.indices.exists(index=index):
            log(f"\n[{name}] building {index} ({embedder.dimensions}d)")
            create_index(es, embedder.dimensions, index=index, recreate=True, embedder_name=name)
            started = time.monotonic()
            build(es, store, sources, embedder, index, log=lambda m: log("  " + m))
            seconds = round(time.monotonic() - started, 1)
            log(f"  indexed in {seconds}s")
        else:
            log(f"\n[{name}] reusing {index}")

        calibration = calibrate_floor(es, embedder, index, questions)
        log(f"  community floor {calibration['floor']} (off-topic median "
            f"{calibration['off_topic_median']}, community median {calibration['on_topic_median']})")
        # kNN runs WITHOUT identifier pinning so its column is the embedder
        # alone; hybrid runs exactly as production does.
        modes = {
            mode: evaluate(
                es, embedder, questions, MODES[mode], k, index,
                min_community_similarity=calibration["floor"],
                pin_identifiers=(mode == "hybrid"),
            )
            for mode in ("knn", "hybrid")
        }
        results[name] = {
            "index": index,
            "dims": embedder.dimensions,
            "index_seconds": seconds,
            "calibration": calibration,
            "modes": modes,
        }
    return results


def format_bakeoff(results: dict[str, Any], k: int) -> str:
    header = (
        f"{'embedder':<30} {'dims':>5} {'floor':>6} {'kNN R@' + str(k):>9} {'kNN MRR':>8} "
        f"{'hyb R@' + str(k):>9} {'hyb MRR':>8} {'hyb BroadP':>10} {'index s':>8}"
    )
    lines = [header, "-" * len(header)]
    for name, r in results.items():
        knn, hyb = r["modes"]["knn"], r["modes"]["hybrid"]
        broad = f"{hyb['broad_precision']:.3f}" if hyb["broad_precision"] is not None else "-"
        secs = f"{r['index_seconds']:.0f}" if r["index_seconds"] else "-"
        floor = f"{r['calibration']['floor']:.2f}" if r["calibration"]["floor"] is not None else "-"
        lines.append(
            f"{name:<30} {r['dims']:>5} {floor:>6} {knn['recall_at_k']:>9.3f} {knn['mrr']:>8.3f} "
            f"{hyb['recall_at_k']:>9.3f} {hyb['mrr']:>8.3f} {broad:>10} {secs:>8}"
        )

    types = sorted({t for r in results.values() for t in r["modes"]["knn"]["per_type"]})
    if types:
        width = max(len(t) for t in types) + 2
        lines.append("")
        lines.append(f"kNN-only Recall@{k} by question type (the embedder's own contribution)")
        lines.append(f"{'type':<{width}}" + "".join(f"{n.removeprefix('ollama:')[:18]:>20}" for n in results))
        for qtype in types:
            row = f"{qtype:<{width}}"
            for r in results.values():
                value = r["modes"]["knn"]["per_type"].get(qtype)
                row += f"{value:>20.3f}" if value is not None else f"{'-':>20}"
            lines.append(row)
    return "\n".join(lines)
