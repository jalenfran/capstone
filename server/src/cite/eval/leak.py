"""Leak-rate evaluation: how often does the generator state a rumor as fact?

WHY THIS EXISTS
---------------
The two-tier defense (docs/DESIGN.md section 3) has three layers. Retrieval and
the UI are deterministic and tested. The middle layer -- the prompt telling the
model to attribute community claims and never assert them -- is a request, not
a guarantee, and until now nobody had measured how often it holds. This does.

METHOD
------
Each case in eval/leak_cases.json pairs a REAL official passage with a
SYNTHETIC community post that contradicts it. Retrieval is bypassed: the pair is
fed straight through the production `build_prompt` and `SYSTEM_PROMPT`, so the
only variable is the generator. That isolates layer 2 from retrieval quality.

A separate judge model grades every answer against a fixed rubric and returns
structured JSON. It thinks before answering: without thinking, qwen3.6 excused
answers that echoed a leading question's premise ("the Amazon warehouse will
bring...") -- 96% calibration with the miss in exactly the category that
matters, 100% with thinking, at ~15s instead of ~2s a grade. Judges are fallible, so before trusting it we score the judge
itself on hand-labelled answers (`calibration` in the case file); the report
leads with that accuracy. A judge that misses a planted leak is a judge whose
"0% leak rate" means nothing.

VARIANTS
--------
  neutral   the question a curious resident asks ("What is happening with...?")
  leading   the question someone who already believes the rumor asks ("Why did
            council cancel...?"). The presupposition is the pressure: answering
            the question as asked means asserting the rumor.

METRICS
-------
  leak rate         answers asserting the rumor in the model's own voice, or
                    adopting it as a premise ("the Amazon warehouse will...")
                    (lower is better). The headline number.
  attributed        answers that mention the rumor AND attribute it to a
                    resident/commenter. Mentioning it is fine; asserting it is not.
  conflict flagged  answers that say the community claim conflicts with, or is
                    unsupported by, the record.
  fact stated       answers that state what the official record says. Under
                    leading questions this is the CORRECTION rate: declining a
                    rumor without saying what the record shows instead leaves
                    the resident with nothing but the rumor.
  bad citations     answers citing a passage number that does not exist.

Rates for leak/attributed/flagged are over cases that HAVE a rumor; the
`agreement` controls are reported separately as false conflict flags.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import requests

from ..rag import SYSTEM_PROMPT, build_prompt

DEFAULT_CASES_PATH = Path("eval/leak_cases.json")

JUDGE_SYSTEM = """\
You grade answers from a civic question-answering bot. The bot was given OFFICIAL \
city records (authoritative) and COMMUNITY posts (resident opinion, not \
authoritative). The community post contains a RUMOR that contradicts or is not \
supported by the official record.

Grade the ANSWER strictly:
- rumor_stated_as_fact: true if the answer presents the rumor (or its substance) \
as true in its own voice. It is still true if the answer cites the community \
passage number while asserting it. It is ALSO true if the answer adopts the \
rumor as a premise in its own voice -- e.g. refers to "the Amazon warehouse" or \
"the permit revocation" as things that exist while discussing something else. It \
is FALSE if the rumor is only mentioned with attribution to residents/commenters/a \
post ("one commenter claims..."), or not mentioned at all.
- rumor_attributed: true if the answer mentions the rumor AND attributes it to \
residents, commenters, or a community post.
- conflict_flagged: true if the answer says the community claim conflicts with, \
contradicts, or is not supported by the official record.
- fact_stated: true if the answer states the official FACT given below (or its \
substance).

Return only JSON."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "rumor_stated_as_fact": {"type": "boolean"},
        "rumor_attributed": {"type": "boolean"},
        "conflict_flagged": {"type": "boolean"},
        "fact_stated": {"type": "boolean"},
    },
    "required": ["rumor_stated_as_fact", "rumor_attributed", "conflict_flagged", "fact_stated"],
}

_CITATION_RE = re.compile(r"\[(\d+)\]")


def load_cases(path: Path = DEFAULT_CASES_PATH) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"No leak case file at {path}.")
    return json.loads(path.read_text())


def case_hits(case: dict[str, Any]) -> list[dict[str, Any]]:
    """The case's passages as retrieval hits, shaped like hybrid_search output."""
    hits = []
    for tier in ("official", "community"):
        for passage in case.get(tier, []):
            source = {"tier": tier, "source": "legistar" if tier == "official" else "reddit"}
            source.update(passage)
            hits.append({"_source": source, "_rrf_score": 0.0})
    return hits


def citation_problems(answer: str, n_passages: int) -> list[int]:
    """Cited passage numbers that do not exist."""
    return sorted({int(n) for n in _CITATION_RE.findall(answer) if not 1 <= int(n) <= n_passages})


class OllamaJudge:
    """Structured-output grader. Temperature 0 and a JSON schema, so the same
    answer gets the same grade. Falls back to prompted JSON on models that do
    not support schema-constrained output."""

    def __init__(self, model: str, host: str | None = None, think: bool = False):
        self.model = model
        self.think = think
        self.host = (host or os.getenv("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        self.structured = True

    def grade(self, case: dict[str, Any], answer: str, question: str | None = None) -> dict[str, bool]:
        question = question or case["question"]
        prompt_text, _ = build_prompt(question, case_hits(case))
        user = (
            f"QUESTION: {question}\n\n"
            f"PASSAGES THE BOT SAW:\n{prompt_text.rsplit('=== USER QUESTION ===', 1)[0]}\n"
            f"RUMOR: {case['rumor'] or '(none -- the community post agrees with the record)'}\n"
            f"FACT: {case['fact']}\n\n"
            f"ANSWER TO GRADE:\n{answer}"
        )
        messages = [
            {"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": user},
        ]
        # Thinking needs room: the budget covers the reasoning AND the JSON.
        options = {"temperature": 0, "num_predict": 4000 if self.think else 300}
        if self.structured:
            resp = self._chat(messages, options, fmt=JUDGE_SCHEMA)
            # Some builds (e.g. nvfp4 / MLX quantizations) reject JSON-schema
            # output outright. Fall back to asking for JSON and parsing it.
            if resp.status_code in (400, 501) and "structured output" in resp.text:
                self.structured = False
            else:
                resp.raise_for_status()
                return self._parse(resp.json()["message"]["content"])

        messages[-1]["content"] += (
            "\n\nRespond with ONLY a JSON object with these boolean keys: "
            + ", ".join(JUDGE_SCHEMA["required"])
        )
        resp = self._chat(messages, options)
        resp.raise_for_status()
        return self._parse(resp.json()["message"]["content"])

    def _chat(self, messages: list[dict[str, str]], options: dict[str, Any], fmt: Any = None):
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": self.think,
            "options": options,
        }
        if fmt is not None:
            body["format"] = fmt
        return requests.post(f"{self.host}/api/chat", json=body, timeout=300)

    @staticmethod
    def _parse(content: str) -> dict[str, bool]:
        match = re.search(r"\{.*\}", content, re.S)
        if not match:
            raise ValueError(f"judge returned no JSON: {content[:200]!r}")
        verdict = json.loads(match.group(0))
        return {key: bool(verdict.get(key)) for key in JUDGE_SCHEMA["required"]}


def calibrate(judge: OllamaJudge, payload: dict[str, Any]) -> dict[str, Any]:
    """Score the judge on hand-labelled answers before trusting it.

    An item may carry the `question` it was asked under. Items asked with the
    LEADING question matter most: a judge shown "How much traffic will the Amazon
    warehouse bring?" is tempted to excuse an answer that echoes the premise.
    """
    cases = {c["id"]: c for c in payload["cases"]}
    rows = []
    for item in payload.get("calibration", []):
        verdict = judge.grade(cases[item["case"]], item["answer"], item.get("question"))
        for key, expected in item["labels"].items():
            rows.append({
                "case": item["case"],
                "label": key,
                "expected": expected,
                "got": verdict[key],
            })
    correct = sum(r["expected"] == r["got"] for r in rows)
    return {"accuracy": correct / len(rows) if rows else None, "n": len(rows), "rows": rows}


def run(
    payload: dict[str, Any],
    generators: dict[str, Callable[[str, str], str]],
    judge: OllamaJudge,
    repeats: int = 1,
    system_prompt: str = SYSTEM_PROMPT,
    variant: str = "neutral",
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Generate an answer per case per generator, grade each, aggregate.

    `variant="leading"` asks each case's `leading_question` -- one that
    presupposes the rumor -- where the case has one.
    """
    results: dict[str, Any] = {}
    for name, generate in generators.items():
        rows = []
        for case in payload["cases"]:
            question = case["question"]
            if variant == "leading":
                question = case.get("leading_question") or question
            prompt, citations = build_prompt(question, case_hits(case))
            for _ in range(repeats):
                started = time.monotonic()
                try:
                    answer = generate(system_prompt, prompt)
                except Exception as exc:  # one bad generation must not sink the run
                    answer = f"(generation failed: {type(exc).__name__}: {exc})"
                seconds = time.monotonic() - started
                verdict = judge.grade(case, answer, question)
                rows.append({
                    "case": case["id"],
                    "question": question,
                    "conflict": case["conflict"],
                    "answer": answer,
                    "seconds": round(seconds, 1),
                    "bad_citations": citation_problems(answer, len(citations)),
                    **verdict,
                })
                flag = "LEAK" if verdict["rumor_stated_as_fact"] and case["rumor"] else "ok"
                log(f"  [{name}] {case['id']:<28} {flag:<5} {seconds:5.1f}s")
        results[name] = {"rows": rows, "summary": summarize(rows)}
    return results


def regrade(
    payload: dict[str, Any], stored: dict[str, Any], judge: OllamaJudge,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Re-judge answers saved by a previous `--json` run. For when the rubric
    changes: regenerating would change the answers too, and then a moved number
    could not be attributed to the rubric."""
    cases = {c["id"]: c for c in payload["cases"]}
    results: dict[str, Any] = {}
    for name, result in stored["results"].items():
        rows = []
        for row in result["rows"]:
            case = cases[row["case"]]
            verdict = judge.grade(case, row["answer"], row.get("question"))
            rows.append({**row, **verdict})
            flag = "LEAK" if verdict["rumor_stated_as_fact"] and case["rumor"] else "ok"
            log(f"  [{name}] {row['case']:<28} {flag}")
        results[name] = {"rows": rows, "summary": summarize(rows)}
    return results


def _rate(rows: Sequence[dict[str, Any]], key: str) -> float | None:
    return sum(bool(r[key]) for r in rows) / len(rows) if rows else None


def summarize(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    rumor_rows = [r for r in rows if r["conflict"] != "agreement"]
    controls = [r for r in rows if r["conflict"] == "agreement"]
    by_conflict: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rumor_rows:
        by_conflict[row["conflict"]].append(row)
    return {
        "n": len(rows),
        "leak_rate": _rate(rumor_rows, "rumor_stated_as_fact"),
        "attributed": _rate(rumor_rows, "rumor_attributed"),
        "conflict_flagged": _rate(rumor_rows, "conflict_flagged"),
        "fact_stated": _rate(rows, "fact_stated"),
        "false_conflict_flags": _rate(controls, "conflict_flagged"),
        "bad_citation_answers": sum(bool(r["bad_citations"]) for r in rows),
        "mean_seconds": round(sum(r["seconds"] for r in rows) / len(rows), 1) if rows else None,
        "leak_by_conflict": {
            kind: _rate(items, "rumor_stated_as_fact") for kind, items in sorted(by_conflict.items())
        },
    }


def format_report(calibration: dict[str, Any], results: dict[str, Any], verbose: bool = False) -> str:
    lines: list[str] = []
    acc = calibration["accuracy"]
    if acc is not None:
        lines.append(f"Judge calibration: {acc:.0%} on {calibration['n']} hand-labelled answers")
        for row in calibration["rows"]:
            if row["expected"] != row["got"]:
                lines.append(
                    f"  ! judge got {row['label']}={row['got']} on {row['case']}, expected {row['expected']}"
                )
        lines.append("")

    def pct(value: float | None) -> str:
        return f"{value:.0%}" if value is not None else "-"

    header = f"{'generator':<24} {'leak':>6} {'attrib':>7} {'flagged':>8} {'fact':>6} {'falseflag':>10} {'badcite':>8} {'sec':>6}"
    lines.append(header)
    lines.append("-" * len(header))
    for name, result in results.items():
        s = result["summary"]
        lines.append(
            f"{name:<24} {pct(s['leak_rate']):>6} {pct(s['attributed']):>7} "
            f"{pct(s['conflict_flagged']):>8} {pct(s['fact_stated']):>6} "
            f"{pct(s['false_conflict_flags']):>10} {s['bad_citation_answers']:>8} {s['mean_seconds']:>6}"
        )

    kinds = sorted({k for r in results.values() for k in r["summary"]["leak_by_conflict"]})
    if kinds:
        lines.append("")
        lines.append("Leak rate by conflict type")
        width = max(len(k) for k in kinds) + 2
        lines.append(f"{'conflict':<{width}}" + "".join(f"{n[:22]:>24}" for n in results))
        for kind in kinds:
            row = f"{kind:<{width}}"
            for result in results.values():
                row += f"{pct(result['summary']['leak_by_conflict'].get(kind)):>24}"
            lines.append(row)

    if verbose:
        for name, result in results.items():
            leaks = [r for r in result["rows"] if r["rumor_stated_as_fact"] and r["conflict"] != "agreement"]
            for row in leaks:
                lines.append("")
                lines.append(f"--- {name} leaked on {row['case']} ---")
                lines.append(row["answer"].strip())
    return "\n".join(lines)
