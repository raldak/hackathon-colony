"""The test suite must not be able to empty the real cache.

The cache is file-backed and shared between the dev server, management commands and anything
deployed. Several tests call cache.clear(). Before config.testing.Runner existed, running the
suite wiped hours of assistant answers out of the live cache — which is how this test came to be
written: it happened, right before a demo.
"""

from __future__ import annotations

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase


class CacheIsolationTests(SimpleTestCase):
    def test_tests_run_against_an_in_memory_cache(self):
        backend = settings.CACHES["default"]["BACKEND"]
        self.assertIn("locmem", backend,
                      "tests must not run against the shared file cache: clearing it in a test "
                      "would empty the real one")

    def test_the_project_still_configures_a_runner_that_does_the_swap(self):
        """If this setting is dropped, the swap silently stops happening."""
        self.assertEqual(settings.TEST_RUNNER, "config.testing.Runner")

    def test_clearing_the_cache_here_cannot_reach_a_real_directory(self):
        cache.set("colony-isolation-probe", "synthetic", 60)
        self.assertEqual(cache.get("colony-isolation-probe"), "synthetic")
        cache.clear()
        self.assertIsNone(cache.get("colony-isolation-probe"))
        self.assertNotIn("LOCATION_IS_A_PATH", settings.CACHES["default"].get("LOCATION", ""))
        self.assertFalse(settings.CACHES["default"]["LOCATION"].startswith("/"),
                         "a filesystem path here means the run is clearing a real cache directory")
