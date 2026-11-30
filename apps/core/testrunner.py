"""Testläufer: leert den Django-Cache vor jedem Test.

Django-Testfälle rollen ihre Transaktion am Ende zurück; dabei laufen keine Signale. Ohne Leeren könnten
gecachte Rechte, Module oder Kennzahlen aus einem Test in den nächsten durchschlagen.
"""
from django.core.cache import cache
from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner

_original_setup_and_call = SimpleTestCase._setup_and_call


def _setup_and_call_mit_cache_leeren(self, *args, **kwargs):
    cache.clear()
    return _original_setup_and_call(self, *args, **kwargs)


class ErpTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        SimpleTestCase._setup_and_call = _setup_and_call_mit_cache_leeren

    def teardown_test_environment(self, **kwargs):
        SimpleTestCase._setup_and_call = _original_setup_and_call
        super().teardown_test_environment(**kwargs)
