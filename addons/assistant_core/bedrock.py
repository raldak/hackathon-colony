"""The Claude client. Credentials come from the environment (AWS_PROFILE locally, a role on AWS)."""

from __future__ import annotations

from functools import lru_cache

from django.conf import settings


@lru_cache(maxsize=1)
def client():
    from anthropic import AnthropicBedrock   # imported lazily so the app starts without AWS set up

    return AnthropicBedrock(aws_region=settings.COLONY_ASSISTANT_REGION,
                            timeout=settings.COLONY_ASSISTANT_TIMEOUT, max_retries=2)
