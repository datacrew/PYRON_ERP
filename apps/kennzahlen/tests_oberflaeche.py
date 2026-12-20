"""Tests Kennzahlen-Oberfläche und REST-API inkl. Rechte (P6 A1)."""
from datetime import date

from django.contrib.auth import get_user_model

from .registry import holen
from .tests import Basis

User = get_user_model()


class OberflaecheTests(Basis):
    # ------------------------------------------------ Oberfläche
    def test_seite_und_rechte(self):
        self.client.force_login(self.prod)
        r = self.client.get("/kennzahlen/", {"von": "2020-03-01", "bis": "2020-03-31", "stichtag": "2020-03-31"})
        self.assertEqual(r.status_code, 200)
        for text in ("Kennzahlen", "Ausschussquote", "Termintreue", "Durchlaufzeit", "Auftragsfortschritt",
                     "zu wenig Daten", "tabelle-karten", 'data-label="Status"'):
            self.assertContains(r, text)
        r = self.client.get("/kennzahlen/", {"von": "kaputt"})
        self.assertContains(r, "Ungültiges Datum")
        self.client.force_login(User.objects.get(username="lager"))
        self.assertEqual(self.client.get("/kennzahlen/").status_code, 403)

    def test_menue_und_modul(self):
        from apps.core.models import Modul

        m = Modul.objects.get(code="kennzahlen")
        self.assertTrue(m.aktiv)
        self.client.force_login(self.prod)
        self.assertContains(self.client.get("/"), "/kennzahlen/")

    # ------------------------------------------------ REST-API
    def test_api_liste_paginiert_gefiltert(self):
        fa = self._fa()
        self._rm(fa, 9, 1, date(2020, 3, 30))
        self.client.force_login(self.prod)
        r = self.client.get("/api/v1/kennzahlen/", {"von": "2020-03-01", "bis": "2020-03-31",
                                                    "stichtag": "2020-03-31", "seitengroesse": 2})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual((d["count"], d["seiten"], d["seite"], len(d["results"])), (4, 2, 1, 2))
        self.assertIsNotNone(d["next"])
        aq = self.client.get("/api/v1/kennzahlen/ausschussquote/", {"von": "2020-03-01", "bis": "2020-03-31",
                                                                    "stichtag": "2020-03-31"}).json()
        self.assertEqual(aq["ergebnis"]["wert"], "10.0")
        self.assertEqual(aq["ergebnis"]["status"], "GUELTIG")
        self.assertEqual(aq["formel"], holen("ausschussquote").formel)
        nur = self.client.get("/api/v1/kennzahlen/", {"schluessel": "termintreue"}).json()
        self.assertEqual([z["schluessel"] for z in nur["results"]], ["termintreue"])
        leer = self.client.get("/api/v1/kennzahlen/termintreue/", {"von": "2020-03-01", "bis": "2020-03-31"}).json()
        self.assertIsNone(leer["ergebnis"]["wert"])
        self.assertEqual(leer["ergebnis"]["status"], "ZU_WENIG_DATEN")

    def test_api_fehler_und_rechte(self):
        self.client.force_login(self.prod)
        r = self.client.get("/api/v1/kennzahlen/", {"bis": "31.03.2020"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("JJJJ-MM-TT", r.json()["bis"][0])
        self.assertEqual(self.client.get("/api/v1/kennzahlen/", {"schluessel": "xyz"}).status_code, 400)
        self.assertEqual(self.client.get("/api/v1/kennzahlen/xyz/").status_code, 404)
        self.client.force_login(User.objects.get(username="lager"))
        self.assertEqual(self.client.get("/api/v1/kennzahlen/").status_code, 403)
        self.client.logout()
        self.assertIn(self.client.get("/api/v1/kennzahlen/").status_code, (401, 403))

    def test_modulrecht_der_kennzahl(self):
        """Eine Kennzahl mit ``modul="fibu"`` sehen nur Benutzer mit Leserecht auf die Fibu."""
        from dataclasses import replace
        from unittest import mock

        from apps.core.permissions import hat_recht

        from . import registry

        self.assertFalse(hat_recht(self.prod, "fibu"))
        fibu = replace(holen("termintreue"), modul="fibu")
        with mock.patch.dict(registry._REGISTRY, {"termintreue": fibu}):
            self.client.force_login(self.prod)
            self.assertEqual(self.client.get("/api/v1/kennzahlen/termintreue/").status_code, 404)
            self.assertEqual(self.client.get("/api/v1/kennzahlen/").json()["count"], 3)
            zeilen = self.client.get("/kennzahlen/").context["zeilen"]
            self.assertNotIn("termintreue", [z["k"].schluessel for z in zeilen])
            self.client.force_login(User.objects.get(username="admin"))
            self.assertEqual(self.client.get("/api/v1/kennzahlen/termintreue/").status_code, 200)
