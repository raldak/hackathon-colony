"""
Answering one Line Explorer question.

Only the researcher's typed question leaves the app, together with public identifiers from the
sources. No colony record, mouse ID, lab name or person is ever sent (CLAUDE.md rule 10).
"""

from __future__ import annotations

import hashlib
import logging

from django.conf import settings
from django.core.cache import cache

from addons.assistant_core import citations
from addons.assistant_core.loop import run

from . import prompt
from .tools import TOOLS

log = logging.getLogger("colony.assistant")

MAX_QUESTION = 300
ANSWER_CACHE_SECONDS = 24 * 3600


class QuestionRejected(Exception):
    """The question isn't one we'll send out. The message is shown to the researcher."""


def clean_question(raw: str) -> str:
    """A line name and a plain-language question. Nothing from the colony goes out."""
    question = " ".join(str(raw or "").split())
    if len(question) < 2:
        raise QuestionRejected("ask about a line, for example 'Vil1-cre' or 'where is Myh6-cre active?'")
    if len(question) > MAX_QUESTION:
        raise QuestionRejected(f"keep the question under {MAX_QUESTION} characters; "
                               "ask about one line at a time")
    return question


def _cache_key(question: str, model: str) -> str:
    digest = hashlib.sha256(f"{model}\n{question.lower()}".encode()).hexdigest()
    return f"line-explorer:v1:{digest}"


def explore(raw_question: str, *, use_cache: bool = True) -> dict:
    """Answer one question. Raises QuestionRejected or AssistantError; both messages are showable."""
    question = clean_question(raw_question)
    key = _cache_key(question, settings.COLONY_ASSISTANT_MODEL)
    if use_cache:
        hit = cache.get(key)
        if hit is not None:
            return {**hit, "cached": True}
    result = run(system=prompt.SYSTEM, question=question, tools=TOOLS,
                 answer_schema=prompt.ANSWER_SCHEMA, answer_description=prompt.ANSWER_DESCRIPTION)
    answer, problems = citations.validate(result.answer, set(result.records), prompt.CLAIM_LISTS)
    if problems:
        log.warning("line explorer: %d citation problem(s) for %r", len(problems), question[:80])
    payload = {
        "question": question,
        "answer": answer,
        "flagged_citations": problems,
        "sources": {
            "alleles": [r for r in result.records.values() if r.get("kind") == "mgi"],
            "papers": [r for r in result.records.values() if r.get("kind") == "paper"],
        },
        "searches": result.calls,
        "model": result.model,
        "tokens": {"input": result.input_tokens, "output": result.output_tokens},
        "seconds": result.seconds,
        "cached": False,
    }
    cache.set(key, payload, ANSWER_CACHE_SECONDS)
    return payload
