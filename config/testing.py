"""Test runner.

Tests get their own database automatically; they did not get their own cache. The cache is now
file-backed and shared, so a test calling cache.clear() — several do, to keep recorded source
replies from leaking between tests — reached into the real one and emptied it. Running the suite
threw away hours of assistant answers, and on a deployed box it would empty the live cache.

So the runner swaps every cache for an in-memory one that lasts as long as the run. Tests still
clear whatever they like; there is just nothing of anyone else's in there to lose.
"""

from __future__ import annotations

from django.test.runner import DiscoverRunner
from django.test.utils import override_settings

IN_MEMORY = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "colony-tests",
    }
}


class Runner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        self._caches = override_settings(CACHES=IN_MEMORY)
        self._caches.enable()
        super().setup_test_environment(**kwargs)

    def teardown_test_environment(self, **kwargs):
        super().teardown_test_environment(**kwargs)
        self._caches.disable()
