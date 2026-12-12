"""A stand-in for Claude on Bedrock, so tests never call the model or any outside site."""

from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field


@dataclass
class Block:
    type: str
    name: str = ""
    input: dict = field(default_factory=dict)
    id: str = ""
    text: str = ""


@dataclass
class Usage:
    input_tokens: int = 100
    output_tokens: int = 50


@dataclass
class Reply:
    content: list
    stop_reason: str = "tool_use"
    usage: Usage = field(default_factory=Usage)


def tool_use(name: str, **inputs) -> Block:
    tool_use.counter = getattr(tool_use, "counter", itertools.count(1))
    return Block(type="tool_use", name=name, input=inputs, id=f"tu_{next(tool_use.counter)}")


def answer(**fields) -> Block:
    return tool_use("submit_answer", **fields)


def text(body: str) -> Block:
    return Block(type="text", text=body)


class FakeClient:
    """Returns the queued replies in order. Records every request the loop made."""

    def __init__(self, replies: list[Reply]):
        self.replies = list(replies)
        self.requests: list[dict] = []
        self.messages = self

    def create(self, **kwargs):
        # The loop keeps mutating one messages list, so record a snapshot: otherwise every
        # recorded request would point at the final state and tests would read it wrong.
        self.requests.append(copy.deepcopy(kwargs))
        if not self.replies:
            raise AssertionError("the loop asked the model more times than the test queued replies")
        return self.replies.pop(0)

    def sent_text(self) -> str:
        """Everything this client was ever asked to send, as one string, for leak checks."""
        return repr(self.requests)
