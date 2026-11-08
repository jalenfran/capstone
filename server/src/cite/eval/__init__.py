"""Retrieval evaluation: building a labelled question set, and scoring against it.

Exposed through the CLI as `cite eval-set` and `cite eval`. It lives in the
package rather than in loose scripts so it is importable, testable, and shipped
with the tool instead of being a thing you have to know the path to.
"""

from .questions import (
    DEFAULT_QUESTIONS_PATH,
    build_question_set,
    load_questions,
    refresh_handwritten,
)
from .score import MODES, evaluate, format_report

__all__ = [
    "DEFAULT_QUESTIONS_PATH",
    "MODES",
    "build_question_set",
    "evaluate",
    "format_report",
    "load_questions",
    "refresh_handwritten",
]
