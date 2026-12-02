"""Tests zu Feature 19 „API-Pagination & Filter (standardisiert)“ (apps/core/api_standard.py)."""
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.belege.models import Beleg
from apps.fibu.models import OffenerPosten
from apps.stammdaten.models import Artikel

SCHLUESSEL = {"count", "next", "previous", "seite", "seiten", "seitengroesse", "results"}


class _Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        with override_settings(DEBUG=True):
            call_command("erzeuge_lastdaten", "--faktor", "0.00125", stdout=StringIO())  # 125 Belege
        cls.user = get_user_model().objects.create_superuser("api19", "api19@example.invalid", "geheim12345")

    def setUp(self):
        self.client.force_login(self.user)

    def get(self, url, erwartet=200, **params):
        antwort = self.client.get(url, params)
        self.assertEqual(antwort.status_code, erwartet, f"{url} {params}: {antwort.content[:300]}")
        return antwort.json()


class PaginierungTests(_Basis):
    def test_antwortformat_rueckwaertskompatibel_und_erweitert(self):
        d = self.get("/api/v1/belege/")
        self.assertEqual(set(d), SCHLUESSEL)
        self.assertEqual(d["count"], Beleg.objects.count())
        self.assertEqual((d["seite"], d["seitengroesse"], len(d["results"])), (1, 50, 50))
        self.assertEqual(d["seiten"], -(-d["count"] // 50))
        self.assertIsNone(d["previous"])
        self.assertIn("seite=2", d["next"])

    def test_seitengroesse_und_alias(self):
        d = self.get("/api/v1/belege/", seitengroesse=10, seite=3)
        self.assertEqual((d["seite"], d["seitengroesse"], len(d["results"])), (3, 10, 10))
        self.assertIn("seite=2", d["previous"])
        d = self.get("/api/v1/belege/", page=2, page_size=10)
        self.assertEqual((d["seite"], len(d["results"])), (2, 10))
        self.assertIn("seite=3", d["next"])
        self.assertNotIn("page=", d["next"].replace("page_size=", ""))  # Alias wird in Links ersetzt
        d = self.get("/api/v1/belege/", seitengroesse=2, seite=2)
        self.assertNotIn("seite=", d["previous"])  # Seite 1 ohne Parameter

    def test_maximum_und_letzte_seite(self):
        d = self.get("/api/v1/belege/", seitengroesse=100000)
        self.assertEqual(d["seitengroesse"], 500)
        d = self.get("/api/v1/belege/", seite="letzte", seitengroesse=50)
        self.assertEqual(d["seite"], d["seiten"])
        self.assertIsNone(d["next"])

    def test_ungueltige_werte_deutsch(self):
        for wert in ("abc", "0", "-5"):
            d = self.get("/api/v1/belege/", erwartet=400, seitengroesse=wert)
            self.assertIn("Ungültige Seitengröße", d["seitengroesse"][0])
        d = self.get("/api/v1/belege/", erwartet=404, seite=999)
        self.assertIn("gibt es nicht", d["detail"])
        self.get("/api/v1/belege/", erwartet=404, seite="x")

    def test_seiten_stabil_ohne_doppelte(self):
        ids, seite = [], 1
        while True:
            d = self.get("/api/v1/belege/", seitengroesse=7, seite=seite, sortierung="status")
            ids += [b["id"] for b in d["results"]]
            if not d["next"]:
                break
            seite += 1
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), set(Beleg.objects.values_list("pk", flat=True)))


class FilterTests(_Basis):
    def test_auswahl_einzeln_und_mehrfach(self):
        d = self.get("/api/v1/belege/", belegart="RECHNUNG", seitengroesse=500)
        self.assertEqual(d["count"], Beleg.objects.filter(belegart="RECHNUNG").count())
        self.assertTrue(all(b["belegart"] == "RECHNUNG" for b in d["results"]))
        d = self.get("/api/v1/belege/", status="ENTWURF,FREIGEGEBEN")
        self.assertEqual(d["count"], Beleg.objects.filter(status__in=["ENTWURF", "FREIGEGEBEN"]).count())

    def test_ungueltige_filter_400_je_parameter(self):
        d = self.get("/api/v1/belege/", erwartet=400, belegart="FOO", partner="abc", datum_von="31.12.2026")
        self.assertEqual(set(d), {"belegart", "partner", "datum_von"})
        self.assertIn("zulässig: ANGEBOT", d["belegart"][0])
        self.assertIn("ganze Zahl", d["partner"][0])
        self.assertIn("JJJJ-MM-TT", d["datum_von"][0])
        d = self.get("/api/v1/artikel/", erwartet=400, aktiv="vielleicht")
        self.assertIn("ja/nein", d["aktiv"][0])

    def test_datumsbereich_und_id(self):
        beleg = Beleg.objects.order_by("belegdatum").first()
        tag = beleg.belegdatum.isoformat()
        d = self.get("/api/v1/belege/", datum_von=tag, datum_bis=tag, seitengroesse=500)
        self.assertEqual(d["count"], Beleg.objects.filter(belegdatum=beleg.belegdatum).count())
        d = self.get("/api/v1/belege/", partner=beleg.partner_id, seitengroesse=500)
        self.assertEqual(d["count"], Beleg.objects.filter(partner=beleg.partner_id).count())

    def test_bool_und_methode(self):
        self.assertEqual(self.get("/api/v1/artikel/", aktiv="ja")["count"], Artikel.objects.filter(aktiv=True).count())
        offen = self.get("/api/v1/offene-posten/", offen="1")["count"]
        ausgeglichen = self.get("/api/v1/offene-posten/", offen="nein")["count"]
        self.assertEqual(offen, OffenerPosten.objects.exclude(offen=0).count())
        self.assertEqual(offen + ausgeglichen, OffenerPosten.objects.count())

    def test_alte_parameternamen_bleiben(self):
        # Buchungsjournal: von/bis wie bisher, zusätzlich datum_von/datum_bis
        alt = self.get("/api/v1/buchungen/", von="2000-01-01", bis="2100-12-31")["count"]
        neu = self.get("/api/v1/buchungen/", datum_von="2000-01-01", datum_bis="2100-12-31")["count"]
        self.assertEqual(alt, neu)
        self.get("/api/v1/buchungen/", erwartet=400, von="gestern")

    def test_suche_und_unbekannte_parameter(self):
        d = self.get("/api/v1/artikel/", q="last-", seitengroesse=500)
        self.assertGreaterEqual(d["count"], Artikel.objects.filter(artikelnummer__istartswith="LAST-").count())
        self.assertGreater(d["count"], 0)
        self.assertTrue(all("last-" in f"{a['artikelnummer']} {a['bezeichnung']} {a['ean']}".lower()
                            for a in d["results"]))
        self.get("/api/v1/belege/", irgendwas="1", format="json")

    def test_detail_ignoriert_listenfilter(self):
        beleg = Beleg.objects.first()
        self.get(f"/api/v1/belege/{beleg.pk}/", belegart="FOO", sortierung="unsinn")


class SortierungTests(_Basis):
    def test_auf_und_absteigend_mit_alias(self):
        auf = [b["nummer"] for b in self.get("/api/v1/belege/", sortierung="nummer", seitengroesse=500)["results"]]
        ab = [b["nummer"] for b in self.get("/api/v1/belege/", ordering="-nummer", seitengroesse=500)["results"]]
        self.assertEqual(auf, sorted(auf))
        self.assertEqual(ab, list(reversed(auf)))

    def test_mehrere_felder_und_whitelist(self):
        self.get("/api/v1/belege/", sortierung="-status,belegdatum")
        d = self.get("/api/v1/belege/", erwartet=400, sortierung="pruefsumme")
        self.assertIn("nicht möglich", d["sortierung"][0])
        self.assertIn("belegdatum", d["sortierung"][0])


class SchemaUndBudgetTests(_Basis):
    def test_alle_list_endpunkte_paginiert(self):
        from config.api_urls import router

        for prefix, viewset, basename in router.registry:
            if not hasattr(viewset, "list") or prefix.startswith("shop/") or prefix == "versand/lvs":
                continue  # Shop-API (eigene Authentifizierung) und LVS-Schnittstelle sind keine Listen
            with self.subTest(prefix=prefix):
                # Zeiterfassungs-Einzeldaten verlangen eine Zweckangabe (Zweckbindung, Feature 11)
                extra = {"zweck": "ARBZG"} if prefix.startswith("zeiterfassung/") else {}
                d = self.get(f"/api/v1/{prefix}/", seitengroesse=5, **extra)
                self.assertEqual(set(d), SCHLUESSEL, prefix)
                self.assertLessEqual(len(d["results"]), 5)

    def test_openapi_enthaelt_parameter(self):
        from drf_spectacular.generators import SchemaGenerator

        schema = SchemaGenerator().get_schema(request=None, public=True)
        op = schema["paths"]["/api/v1/belege/"]["get"]
        params = {p["name"]: p for p in op["parameters"]}
        for name in ("seite", "seitengroesse", "sortierung", "q", "belegart", "status", "partner", "datum_von"):
            self.assertIn(name, params)
        self.assertIn("RECHNUNG", params["belegart"]["description"])
        self.assertEqual(params["datum_von"]["schema"]["format"], "date")
        komponente = op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
        self.assertIn("seiten", schema["components"]["schemas"][komponente]["properties"])
        self.assertIn("offen", {p["name"] for p in schema["paths"]["/api/v1/offene-posten/"]["get"]["parameters"]})

    def test_query_budget_mit_filter_und_sortierung(self):
        from apps.core.performance import BUDGET_QUERIES_LISTE

        url = "/api/v1/belege/?status=ENTWURF,FREIGEGEBEN&sortierung=-nummer&q=LAST&seitengroesse=100"
        self.client.get(url)
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE)
