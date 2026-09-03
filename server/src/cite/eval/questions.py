"""Build a labelled retrieval question set from the live index.

METHODOLOGY, AND ITS LIMITS
---------------------------
Two kinds of question end up in the set:

  GENERATED   sampled from real indexed ordinances, with ground truth derived
              mechanically from structured fields (street address, file number,
              From:/To: districts). The label is exact by construction: we know
              which document holds the answer because we built the question out
              of that document.

  HANDWRITTEN fixed questions phrased the way a resident would, including
              cross-tier ones, labelled by hand.

Be honest about the weakness when presenting this: **generated questions reuse
the document's own vocabulary, so they are easier than real user questions.** A
high Recall@5 on the generated slice mostly proves that exact-match retrieval
works. The handwritten `semantic` and `community` rows are the harder and more
meaningful signal.

Regenerating is deterministic given the same index and seed.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

DEFAULT_QUESTIONS_PATH = Path("eval/questions.json")

# "To rezone 106 W. CASTLE ROAD. (43207), being 5.64± acres ...
#  From: SR, Suburban Residential District, To: AR-1, Apartment Residential District."
_ADDRESS_RE = re.compile(r"To rezone\s+([A-Z0-9][^,(]{4,60}?)\.?\s*\(\d{5}\)", re.I)
_VARIANCE_ADDR_RE = re.compile(r"property located at\s+([A-Z0-9][^,(]{4,60}?)\.?\s*\(\d{5}\)", re.I)
_FROM_TO_RE = re.compile(
    r"From:\s*([^,;]+?,\s*[^,;]+?District)\s*,?\s*To:\s*([^,;]+?,\s*[^,;.]+?District)",
    re.I | re.S,
)

# Ground truth for a broad question must be the FULL set of documents that would
# satisfy it, not an arbitrary top-n. Our first version capped this at 8, which
# made the metric lie: "what parking variances has council granted?" has
# hundreds of correct answers, so retrieval returned a perfectly good parking
# variance and scored it as a miss.
BROAD_GROUND_TRUTH_CAP = 500

# (question, type, phrases -- a document matching any of them is relevant)
HANDWRITTEN: list[tuple[str, str, list[str]]] = [
    ("What parking variances has council granted?", "semantic", ["3312.49", "Required parking"]),
    ("Has anything been rezoned to allow apartments?", "semantic", ["To: AR", "Apartment Residential"]),
    ("Were any properties rezoned from commercial to residential?", "semantic", ["From: C-", "To: R"]),
    ("What is the Columbus Growth Strategy and what do people think of it?", "community", ["Growth Strategy"]),
    ("What do residents say about the ZoneIn rezoning plan?", "community", ["ZoneIN"]),
    ("Are students having problems with off-campus landlords?", "community", ["landlord"]),
    ("What complaints have been filed about building structures?", "semantic", ["Housing Code Inspection", "Structure"]),
    ("Which properties have open code enforcement cases?", "semantic", ["Code enforcement case"]),
]


def _clean(text: str) -> str:
    return " ".join(text.split()).strip(" .,")


def _fetch_ordinances(es, index: str, limit: int = 400) -> list[dict[str, Any]]:
    """The Title chunk of every legistar ordinance -- one per document."""
    resp = es.search(
        index=index,
        size=limit,
        query={"bool": {"filter": [
            {"term": {"source": "legistar"}},
            {"term": {"section": "Title"}},
        ]}},
        collapse={"field": "doc_id"},
        _source=["doc_id", "title", "text", "file_number", "status", "date"],
    )
    return [h["_source"] for h in resp["hits"]["hits"]]


def _generate(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive questions whose answer is provably this document."""
    out: list[dict[str, Any]] = []
    text = doc.get("text", "")
    doc_id = doc["doc_id"]
    file_number = (doc.get("file_number") or "").strip()

    match = _ADDRESS_RE.search(text) or _VARIANCE_ADDR_RE.search(text)
    address = _clean(match.group(1)) if match else ""

    def entry(question: str, qtype: str) -> dict[str, Any]:
        return {
            "question": question,
            "relevant_doc_ids": [doc_id],
            "type": qtype,
            "scope": "narrow",
            "origin": "generated",
        }

    if address:
        out.append(entry(f"What did Columbus City Council decide about {address.title()}?",
                         "address_lookup"))
    if file_number:
        out.append(entry(f"What is ordinance {file_number} about?", "file_number"))

    from_to = _FROM_TO_RE.search(text)
    if from_to and address:
        # Deliberately does NOT name the address -- the retriever must find the
        # property from the zoning change alone.
        #
        # This is a BROAD question, and labelling it narrow made the metric lie.
        # "Which property was rezoned to CPD?" has 22 correct answers in our
        # corpus; our first version labelled exactly one of them, so retrieval
        # returned five perfectly good CPD rezonings and scored four as misses.
        # Ground truth is resolved at build time to every document carrying that
        # target district, and the question is scored with precision@k.
        target = _clean(from_to.group(2))
        code = target.split(",")[0].strip().upper()
        out.append({
            "question": f"Which property was rezoned to {target}?",
            "relevant_doc_ids": [],           # filled in by _resolve_attribute
            "type": "district_change",
            "scope": "broad",
            "origin": "generated",
            "resolve": {"attribute": "to_district", "value": code},
        })
    return out


def _resolve_attribute(es, index: str, question: dict[str, Any]) -> list[str]:
    """Ground truth for an attribute question: every document carrying it."""
    spec = question["resolve"]
    resp = es.search(
        index=index,
        size=BROAD_GROUND_TRUTH_CAP,
        query={"bool": {"filter": [{"term": {f"attributes.{spec['attribute']}": spec["value"]}}]}},
        collapse={"field": "doc_id"},
        _source=["doc_id"],
    )
    return [h["_source"]["doc_id"] for h in resp["hits"]["hits"]]


def _resolve_handwritten(es, index: str, log=print) -> list[dict[str, Any]]:
    """Attach ground truth to the handwritten questions by searching the index."""
    resolved: list[dict[str, Any]] = []
    for question, qtype, phrases in HANDWRITTEN:
        resp = es.search(
            index=index,
            size=BROAD_GROUND_TRUTH_CAP,
            query={"bool": {
                "should": [{"match_phrase": {"text": p}} for p in phrases],
                "minimum_should_match": 1,
            }},
            collapse={"field": "doc_id"},
            _source=["doc_id"],
        )
        doc_ids = [h["_source"]["doc_id"] for h in resp["hits"]["hits"]]
        if not doc_ids:
            log(f"  ! no ground truth for {question!r} -- skipping")
            continue
        resolved.append({
            "question": question,
            "relevant_doc_ids": doc_ids,
            "type": qtype,
            "scope": "broad",
            "origin": "handwritten",
            "match_phrases": phrases,
        })
        log(f"  {question[:52]:<54} {len(doc_ids):>4} relevant docs")
    return resolved


def build_question_set(
    es,
    index: str,
    n: int = 30,
    seed: int = 5914,
    path: Path = DEFAULT_QUESTIONS_PATH,
    log=print,
) -> dict[str, Any]:
    """Generate the question set and write it to `path`."""
    ordinances = _fetch_ordinances(es, index)
    log(f"Found {len(ordinances)} legistar ordinances in the index")

    by_type: dict[str, list[dict[str, Any]]] = {}
    for doc in ordinances:
        for question in _generate(doc):
            by_type.setdefault(question["type"], []).append(question)

    # Sample EVENLY across question types rather than taking a flat random
    # slice. A flat sample follows the natural distribution of the corpus, and
    # `district_change` questions are rare (they need both an address and a
    # parseable From:/To: clause) -- our first eval set ended up with exactly
    # ONE of them out of 38. A category with n=1 cannot distinguish a fix from
    # noise, which is precisely the category we most needed to measure.
    random.seed(seed)
    per_type = max(1, n // max(1, len(by_type)))
    generated: list[dict[str, Any]] = []
    for qtype in sorted(by_type):
        pool = by_type[qtype]
        random.shuffle(pool)
        generated.extend(pool[:per_type])
        log(f"  {qtype:<18} {min(per_type, len(pool)):>3} of {len(pool)} available")

    # Resolve full ground truth for attribute-based questions, and drop any
    # whose target district no longer exists in the index.
    resolved_generated: list[dict[str, Any]] = []
    for question in generated:
        if "resolve" in question:
            doc_ids = _resolve_attribute(es, index, question)
            if not doc_ids:
                continue
            question["relevant_doc_ids"] = doc_ids
            question.pop("resolve")
        resolved_generated.append(question)
    generated = resolved_generated

    log(f"Generated {len(generated)} questions from ordinances")

    handwritten = _resolve_handwritten(es, index, log=log)
    log(f"Resolved {len(handwritten)} handwritten questions")

    payload = {
        "_note": (
            "Generated questions reuse each document's own vocabulary and are "
            "therefore easier than real user questions; the handwritten "
            "'semantic' and 'community' rows are the meaningful signal."
        ),
        "seed": seed,
        "index": index,
        "questions": generated + handwritten,
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def load_questions(path: Path = DEFAULT_QUESTIONS_PATH) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(
            f"No question set at {path}. Build one with: cite eval-set"
        )
    return json.loads(path.read_text())["questions"]
