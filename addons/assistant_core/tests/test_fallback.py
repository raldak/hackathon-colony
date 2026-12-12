"""Falling back when a model is throttled.

A shared account gets rate limited on one model while the others have capacity. These tests pin
the behaviour that follows from that: move down the list, keep the error for anything else, and
never silently swallow a throttle on the last model.

No test here calls a model; the client is replaced.
"""

from __future__ import annotations

from unittest import mock

from django.test import SimpleTestCase, override_settings

from addons.assistant_core import loop


class Throttle(Exception):
    """Stands in for the SDK's RateLimitError, which is what Bedrock raises under load."""


Throttle.__name__ = "RateLimitError"


class RecognisingAThrottleTests(SimpleTestCase):
    def test_it_knows_the_names_bedrock_uses(self):
        for name in ("RateLimitError", "ThrottlingException", "TooManyRequestsException"):
            exc = type(name, (Exception,), {})()
            self.assertTrue(loop.is_throttle(exc), name)

    def test_a_429_counts_however_it_is_named(self):
        exc = Exception("slow down")
        exc.status_code = 429
        self.assertTrue(loop.is_throttle(exc))

    def test_an_ordinary_failure_does_not(self):
        self.assertFalse(loop.is_throttle(ConnectionError("network down")))
        self.assertFalse(loop.is_throttle(ValueError("bad input")))


@override_settings(COLONY_ASSISTANT_MODEL="model-a",
                   COLONY_ASSISTANT_FALLBACK_MODELS=["model-b", "model-c"])
class ModelChainTests(SimpleTestCase):
    def test_the_chain_starts_with_the_model_in_use(self):
        self.assertEqual(loop.model_chain(), ["model-a", "model-b", "model-c"])

    def test_an_explicit_model_goes_first(self):
        self.assertEqual(loop.model_chain("model-z")[0], "model-z")

    def test_a_model_that_is_also_a_fallback_is_not_tried_twice(self):
        self.assertEqual(loop.model_chain("model-b"), ["model-b", "model-c"],
                         "trying the same model again just loses time")


ANSWER = {"summary": "synthetic"}


class Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Reply:
    stop_reason = "tool_use"

    def __init__(self):
        self.usage = Block(input_tokens=1, output_tokens=1)
        self.content = [Block(type="tool_use", name=loop.SUBMIT, input=ANSWER, id="tu_1")]


@override_settings(COLONY_ASSISTANT_MODEL="model-a",
                   COLONY_ASSISTANT_FALLBACK_MODELS=["model-b"])
class FallingBackTests(SimpleTestCase):
    def run_with(self, side_effect):
        client = mock.Mock()
        client.messages.create.side_effect = side_effect
        with mock.patch.object(loop.bedrock, "client", return_value=client):
            result = loop.run(system="s", question="q", tools=[], answer_schema={},
                              answer_description="d")
        return result, client.messages.create.call_args_list

    def test_a_throttle_on_the_first_model_moves_to_the_second(self):
        result, calls = self.run_with([Throttle("busy"), Reply()])
        self.assertEqual(result.answer, ANSWER)
        self.assertEqual(result.model, "model-b",
                         "the answer says which model actually produced it")
        self.assertEqual([c.kwargs["model"] for c in calls], ["model-a", "model-b"])

    def test_no_throttle_means_no_fallback(self):
        result, calls = self.run_with([Reply()])
        self.assertEqual(result.model, "model-a")
        self.assertEqual(len(calls), 1, "a working model is not abandoned")

    def test_a_throttle_on_every_model_is_reported(self):
        client = mock.Mock()
        client.messages.create.side_effect = [Throttle("busy"), Throttle("busy")]
        with mock.patch.object(loop.bedrock, "client", return_value=client):
            with self.assertRaises(loop.Throttled):
                loop.run(system="s", question="q", tools=[], answer_schema={},
                         answer_description="d")

    def test_an_ordinary_failure_is_not_retried_on_another_model(self):
        """If the credentials are wrong, every model will say so. Fail once and say it."""
        client = mock.Mock()
        client.messages.create.side_effect = ConnectionError("network down")
        with mock.patch.object(loop.bedrock, "client", return_value=client):
            with self.assertRaises(loop.AssistantError) as caught:
                loop.run(system="s", question="q", tools=[], answer_schema={},
                         answer_description="d")
        self.assertNotIsInstance(caught.exception, loop.Throttled)
        self.assertEqual(client.messages.create.call_count, 1)
