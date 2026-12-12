"""
A small tool-use loop on Claude (Bedrock): the model calls our tools, then hands in a structured
answer through a final `submit_answer` tool. Every record a tool returns is remembered, so the answer's
citations can be checked against what the sources actually said in this request.

Assistants only read. They never change colony records (CLAUDE.md rule 9).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from django.conf import settings

from addons.external_sources.http import SourceError

from . import bedrock

log = logging.getLogger("colony.assistant")
SUBMIT = "submit_answer"


class AssistantError(Exception):
    """The assistant couldn't produce an answer. The message is safe to show."""


class Throttled(AssistantError):
    """The model is rate limited right now. A different model may well not be.

    Worth its own type because the answer is different: every other failure means stop and say
    so, this one means try the next model on the list.
    """


# Bedrock surfaces a throttle under several names depending on which layer raises it.
THROTTLE_NAMES = {"RateLimitError", "ThrottlingException", "ThrottlingError",
                  "TooManyRequestsException", "ServiceQuotaExceededException"}


def is_throttle(exc: Exception) -> bool:
    if type(exc).__name__ in THROTTLE_NAMES:
        return True
    status = getattr(exc, "status_code", None)
    return status == 429 or "throttl" in str(exc).lower()


def model_chain(model: str | None = None) -> list[str]:
    """The model to use, then the ones to fall back to, in order, without repeats.

    A shared account gets throttled on one model while the others have capacity, which is a
    cheap thing to survive and an expensive thing not to: it is the difference between an
    assistant that answers and one that shows an error in front of a room.
    """
    chain = [model or settings.COLONY_ASSISTANT_MODEL, *settings.COLONY_ASSISTANT_FALLBACK_MODELS]
    seen, ordered = set(), []
    for name in chain:
        if name and name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


@dataclass
class ToolOutput:
    content: object                                   # what the model sees (JSON-serializable)
    records: dict[str, dict] = field(default_factory=dict)   # citable ID -> record, e.g. "PMID:123"


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    run: Callable[[dict], ToolOutput]

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


@dataclass
class RunResult:
    answer: dict
    records: dict[str, dict]
    calls: list[dict]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


def run(*, system: str, question: str, tools: list[Tool], answer_schema: dict, answer_description: str,
        model: str | None = None) -> RunResult:
    """Run the loop, moving to the next model if the one we are on is throttled."""
    chain = model_chain(model)
    for position, candidate in enumerate(chain):
        try:
            return _run_on(candidate, system=system, question=question, tools=tools,
                           answer_schema=answer_schema, answer_description=answer_description)
        except Throttled:
            if position + 1 >= len(chain):
                raise
            log.warning("%s is throttled; falling back to %s", candidate, chain[position + 1])
    raise AssistantError("no model was available")        # unreachable: the chain is never empty


def _run_on(model: str, *, system: str, question: str, tools: list[Tool], answer_schema: dict,
            answer_description: str) -> RunResult:
    by_name = {t.name: t for t in tools}
    specs = [t.spec() for t in tools] + [{"name": SUBMIT, "description": answer_description,
                                         "input_schema": answer_schema}]
    messages: list[dict] = [{"role": "user", "content": question}]
    records: dict[str, dict] = {}
    calls: list[dict] = []
    usage_in = usage_out = 0
    nudged = False
    started = time.monotonic()
    for turn in range(settings.COLONY_ASSISTANT_MAX_TURNS):
        try:
            response = bedrock.client().messages.create(
                model=model, max_tokens=settings.COLONY_ASSISTANT_MAX_TOKENS, system=system,
                thinking={"type": "adaptive"}, output_config={"effort": settings.COLONY_ASSISTANT_EFFORT},
                tools=specs, messages=messages)
        except Exception as exc:  # SDK errors: auth expired, throttled, network
            log.warning("assistant model call failed on %s: %s", model, type(exc).__name__)
            if is_throttle(exc):
                raise Throttled(f"{model} is busy right now") from None
            raise AssistantError("the AI service couldn't be reached; try again in a minute "
                                 f"({type(exc).__name__})") from None
        usage_in += response.usage.input_tokens
        usage_out += response.usage.output_tokens
        if response.stop_reason == "refusal":
            raise AssistantError("the model declined to answer this question")
        if response.stop_reason == "max_tokens":
            raise AssistantError("the answer ran past the length limit; try a narrower question")
        messages.append({"role": "assistant", "content": response.content})
        uses = [b for b in response.content if b.type == "tool_use"]
        submitted = next((b for b in uses if b.name == SUBMIT), None)
        if submitted is not None:
            answer = submitted.input if isinstance(submitted.input, dict) else json.loads(submitted.input)
            result = RunResult(answer=answer, records=records, calls=calls, model=model, input_tokens=usage_in,
                               output_tokens=usage_out, seconds=round(time.monotonic() - started, 1))
            log.info("assistant answered: model=%s tools=%d in=%d out=%d %.1fs", model, len(calls),
                     usage_in, usage_out, result.seconds)
            return result
        if not uses:
            if nudged:
                raise AssistantError("the assistant finished without a structured answer")
            nudged = True
            messages.append({"role": "user", "content": f"Please hand in your answer with {SUBMIT}."})
            continue
        results = []
        for block in uses:
            tool = by_name.get(block.name)
            entry = {"tool": block.name, "input": block.input}
            try:
                if tool is None:
                    raise SourceError(f"there is no tool named {block.name}")
                output = tool.run(block.input)
                records.update(output.records)
                entry["returned"] = sorted(output.records)
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": json.dumps(output.content, ensure_ascii=False)})
            except SourceError as exc:
                entry["error"] = str(exc)
                results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                "content": f"Error: {exc}"})
            calls.append(entry)
        if turn == settings.COLONY_ASSISTANT_MAX_TURNS - 2:
            # One step left. Ask for the answer now rather than failing after the next search:
            # a grounded answer from what we have beats no answer at all.
            results.append({"type": "text", "text":
                            f"This is your last step: no more searches. Call {SUBMIT} now with what "
                            "you already have, and put anything still unresolved under gaps."})
        messages.append({"role": "user", "content": results})
    raise AssistantError(f"the assistant didn't finish within {settings.COLONY_ASSISTANT_MAX_TURNS} steps")
