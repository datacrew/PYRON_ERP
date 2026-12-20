"""Tests Performance der Kennzahlen (P6 A1): Abfragebudget konstant zur Datenmenge, Cache mit Invalidierung."""
from datetime import date
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.produktion.models import FAArbeitsgang, Rueckmeldung

from .registry import berechnen
from .tests import MAERZ, Basis, am


class PerformanceTests(Basis):
    # ------------------------------------------------ Cache
    def test_cache_mit_invalidierung(self):
        fa = self._fa()
        self._rm(fa, 9, 1, date(2020, 3, 30))
        erst = berechnen("ausschussquote", MAERZ, cache=True)
        with self.assertNumQueries(0):
            self.assertEqual(berechnen("ausschussquote", MAERZ, cache=True), erst)
        self._rm(fa, 10, 0, date(2020, 3, 30))                         # Signal erhöht die Cache-Version
        self.assertEqual(berechnen("ausschussquote", MAERZ, cache=True).wert, Decimal("5.0"))

    # ------------------------------------------------ Abfragebudget (konstant zur Datenmenge)
    def _queries(self, url, params=None):
        self.client.force_login(self.prod)
        self.client.get(url, params)                                    # Rechte-/Menü-Cache aufwärmen
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(url, params)
        self.assertEqual(r.status_code, 200, url)
        return len(ctx.captured_queries)

    def test_abfragen_konstant(self):
        params = {"von": "2020-03-01", "bis": "2020-03-31", "stichtag": "2020-03-31"}
        urls = ["/kennzahlen/", "/api/v1/kennzahlen/"]
        klein = {u: self._queries(u, params) for u in urls}
        fa = self._fa()
        ags = list(FAArbeitsgang.objects.filter(auftrag=fa))
        Rueckmeldung.objects.bulk_create([
            Rueckmeldung(arbeitsgang=ags[i % len(ags)], zeitpunkt=am(date(2020, 3, 1 + i % 30)), gut_menge=5,
                         ausschuss_menge=i % 2) for i in range(300)])
        for i in range(12):
            self._abgeschlossen(date(2020, 3, 1), date(2020, 3, 2 + i), date(2020, 3, 10))
        for u in urls:
            gross = self._queries(u, params)
            self.assertEqual(gross, klein[u], u)
            self.assertLessEqual(gross, BUDGET_QUERIES_LISTE, u)

    def test_p95_unter_budget(self):
        from apps.core.performance import BUDGET_P95_LISTE_MS, budget_ok, messen

        fa = self._fa()
        ags = list(FAArbeitsgang.objects.filter(auftrag=fa))
        Rueckmeldung.objects.bulk_create([
            Rueckmeldung(arbeitsgang=ags[i % len(ags)], zeitpunkt=am(date(2020, 3, 1 + i % 30)), gut_menge=5,
                         ausschuss_menge=i % 3) for i in range(2000)])
        self.client.force_login(self.prod)
        for url in ("/kennzahlen/?von=2020-03-01&bis=2020-03-31", "/api/v1/kennzahlen/?von=2020-03-01&bis=2020-03-31"):
            e = messen(self.client, url, wiederholungen=10, aufwaermen=1)
            self.assertTrue(budget_ok("liste", e), f"{url}: {e} (Budget p95 < {BUDGET_P95_LISTE_MS} ms)")
