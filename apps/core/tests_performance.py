"""Tests zu Feature 17 „Datenbank-Performance“: Lastdaten-Generator, Query-Budgets, Indizes und Caching."""
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings

from apps.belege.models import Beleg
from apps.fibu.models import Buchung
from apps.lager.models import Lagerbewegung
from apps.stammdaten.models import Artikel, Geschaeftspartner


def _trigger_aktiv():
    with connection.cursor() as cur:
        cur.execute("SELECT tgname, tgenabled FROM pg_trigger WHERE tgname IN ('belege_beleg_gobd', "
                    "'belege_position_gobd', 'fibu_buchung_gobd', 'fibu_zeile_gobd', 'lager_bewegung_unveraenderlich')")
        return dict(cur.fetchall())


class LastdatenTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)

    def _lauf(self, *args):
        with override_settings(DEBUG=True):
            call_command("erzeuge_lastdaten", *args, stdout=StringIO())

    def test_erzeugen_idempotent_und_aufraeumbar(self):
        vorher = Beleg.objects.count(), Buchung.objects.count(), Lagerbewegung.objects.count()
        self._lauf("--faktor", "0.002")
        self.assertEqual(Beleg.objects.filter(nummer__startswith="LAST-").count(), 200)
        self.assertEqual(Artikel.objects.filter(artikelnummer__startswith="LAST-").count(), 40)
        self.assertEqual(Geschaeftspartner.objects.filter(nummer__startswith="LAST-").count(), 10)
        self.assertEqual(Lagerbewegung.objects.filter(quelle="lastdaten").count(), 1000)
        self.assertEqual(Buchung.objects.filter(quelle="lastdaten").count(), 400)
        # zweiter Lauf ersetzt statt zu verdoppeln
        self._lauf("--faktor", "0.002")
        self.assertEqual(Beleg.objects.filter(nummer__startswith="LAST-").count(), 200)
        # Aufräumen entfernt alles Gekennzeichnete, echte Daten bleiben unberührt
        self._lauf("--aufraeumen")
        self.assertEqual((Beleg.objects.count(), Buchung.objects.count(), Lagerbewegung.objects.count()), vorher)
        self.assertFalse(Artikel.objects.filter(artikelnummer__startswith="LAST-").exists())
        # GoBD-Trigger sind nach dem Lauf wieder aktiv ('O' = origin/aktiv)
        self.assertEqual(set(_trigger_aktiv().values()), {"O"})

    def test_verweigert_produktivbetrieb(self):
        with override_settings(DEBUG=False), self.assertRaisesMessage(CommandError, "nur in Entwicklungs"):
            call_command("erzeuge_lastdaten", "--faktor", "0.001", stdout=StringIO())
        self.assertFalse(Beleg.objects.filter(nummer__startswith="LAST-").exists())


class MesswerkzeugTests(TestCase):
    def test_debug_toolbar_nur_entwicklung(self):
        from django.conf import settings

        # Standard (auch in Tests): weder installiert noch als Middleware aktiv
        self.assertNotIn("debug_toolbar", settings.INSTALLED_APPS)
        self.assertFalse(any("debug_toolbar" in m for m in settings.MIDDLEWARE))
        # Produktiv-Abhängigkeiten enthalten die Toolbar nicht, die Dev-Datei schon
        basis = settings.BASE_DIR
        self.assertNotIn("debug-toolbar", (basis / "requirements.txt").read_text(encoding="utf-8"))
        self.assertIn("django-debug-toolbar", (basis / "requirements-dev.txt").read_text(encoding="utf-8"))

    def test_pg_statistik_meldet_fehlende_extension_verstaendlich(self):
        from apps.core.management.commands.erp_pg_statistik import verfuegbar

        if verfuegbar():  # Test-DB mit installierter Extension: Ausgabe muss eine Tabelle sein
            out = StringIO()
            call_command("erp_pg_statistik", "--anzahl", "3", stdout=out)
            self.assertIn("| # | Aufrufe", out.getvalue())
        else:
            with self.assertRaisesMessage(CommandError, "shared_preload_libraries"):
                call_command("erp_pg_statistik", stdout=StringIO())

    def test_messfunktion_liefert_kennzahlen(self):
        from django.contrib.auth import get_user_model
        from django.test import Client

        from apps.core.performance import budget_ok, messen

        call_command("erp_grunddaten", verbosity=0)
        user = get_user_model().objects.create_superuser("mess", "mess@example.invalid", "geheim12345")
        client = Client()
        client.force_login(user)
        e = messen(client, "/stammdaten/artikel/", wiederholungen=3, aufwaermen=1)
        self.assertEqual(e["status"], 200)
        self.assertGreater(e["queries"], 0)
        self.assertLessEqual(e["p50"], e["p95"])
        self.assertTrue(budget_ok("liste", e))


# Listenansichten und List-Endpunkte mit Lastdaten-Bezug: Query-Anzahl muss bei 20 und bei 125 Datensätzen
# gleich bleiben (kein N+1) und das Budget von 15 Queries einhalten (Feature-Agenda 4.2/4.5).
LISTEN_MIT_DATEN = [
    "/stammdaten/artikel/", "/stammdaten/partner/", "/belege/", "/belege/?q=LAST", "/belege/?belegart=RECHNUNG",
    "/lager/journal/", "/fibu/buchungen/", "/fibu/op/", "/vertrieb/rechnungen/",
    "/vertrieb/angebote/", "/suche/?q=LAST", "/api/v1/artikel/", "/api/v1/partner/", "/api/v1/belege/",
    "/api/v1/lagerbewegungen/", "/api/v1/buchungen/", "/api/v1/offene-posten/",
]
# Weitere Listen (hier ohne Massendaten) – nur Budgetprüfung
WEITERE_LISTEN = [
    "/einkauf/bestellungen/", "/wareneingang/liste/", "/produktion/auftraege/", "/produktion/stempelungen/",
    "/fibu/eingangsrechnungen/", "/vertrieb/auftraege/", "/vertrieb/lieferscheine/", "/dms/dokumente/",
    "/verwaltung/audit/", "/fibu/op/?art=K", "/verwaltung/benutzer/", "/api/v1/dms/dokumente/", "/api/v1/stempelungen/",
    "/qualitaet/", "/qualitaet/abweichungen/", "/qualitaet/bewertungen/", "/api/v1/qualitaet/abweichungen/",
    "/api/v1/qualitaet/lieferantenkennzahlen/", "/anlagen/", "/anlagen/?status=alle", "/anlagen/afa/",
    "/anlagen/investitionen/", "/anlagen/klassen/", "/api/v1/anlagen/anlagen/", "/api/v1/anlagen/investitionen/",
    "/api/v1/anlagen/afa-laeufe/", "/projekte/", "/projekte/?status=alle", "/projekte/gantt/",
    "/api/v1/projekte/projekte/", "/api/v1/projekte/meilensteine/", "/workflows/", "/workflows/vorgaenge/",
    "/workflows/definitionen/", "/workflows/vertretungen/", "/api/v1/workflows/vorgaenge/",
    "/api/v1/workflows/definitionen/", "/api/v1/workflows/aufgaben/", "/zeiterfassung/",
    "/zeiterfassung/befunde/?zweck=ARBZG", "/zeiterfassung/korrekturen/?zweck=KLAERUNG",
    "/zeiterfassung/vereinbarungen/", "/zeiterfassung/protokoll/zugriffe/", "/zeiterfassung/protokoll/loeschlaeufe/",
    "/zeiterfassung/meine-zeiten/", "/api/v1/zeiterfassung/vereinbarungen/",
    "/api/v1/zeiterfassung/befunde/?zweck=ARBZG", "/api/v1/zeiterfassung/korrekturen/?zweck=KLAERUNG",
    "/api/v1/zeiterfassung/zugriffe/", "/api/v1/zeiterfassung/pruefungslaeufe/",
    "/kennzahlen/", "/api/v1/kennzahlen/",
    "/hallenmonitor/", "/hallenmonitor/linien/", "/hallenmonitor/vorlagen/", "/hallenmonitor/anweisungen/",
    "/schichtbuch/", "/schichtbuch/?status=", "/schichtbuch/uebergaben/", "/schichtbuch/schichten/",
    "/schichtbuch/linienzuordnungen/",
    "/engpassradar/", "/engpassradar/?alle=on&von=2026-01-01&bis=2026-03-31",
    "/materialbereitstellung/", "/materialbereitstellung/?status=", "/materialbereitstellung/fehlteile/",
    "/materialbereitstellung/bereitstellorte/", "/materialbereitstellung/listen/neu/",
    "/ausschuss/", "/ausschuss/?gruppierung=linie", "/ausschuss/?gruppierung=fehlerart&bezug=nacharbeit",
    "/ausschuss/?gruppierung=woche", "/ausschuss/rueckmeldungen/", "/ausschuss/rueckmeldungen/?ohne_befund=on",
    "/ausschuss/befunde/", "/ausschuss/befunde/?status=alle", "/ausschuss/fehlerarten/",
    "/werkzeuge/", "/werkzeuge/?status=alle", "/werkzeuge/verfuegbarkeit/", "/werkzeuge/reservierungen/",
    "/werkzeuge/reservierungen/?status=alle", "/werkzeuge/protokoll/",
    "/benachrichtigungen/", "/benachrichtigungen/?status=erledigt", "/benachrichtigungen/?status=alle&kategorie=wartung",
    "/benachrichtigungen/einstellungen/", "/benachrichtigungen/protokoll/", "/benachrichtigungen/protokoll/?alle=1",
    "/datenqualitaet/", "/datenqualitaet/?status=alle", "/datenqualitaet/?status=BEHOBEN", "/datenqualitaet/regeln/",
    "/datenqualitaet/laeufe/", "/datenqualitaet/protokoll/",
    "/szenarioplanung/", "/szenarioplanung/?status=alle", "/szenarioplanung/protokoll/",
    "/energie/", "/energie/?status=alle", "/energie/?schaetzung=ja", "/energie/auswertung/", "/energie/medien/",
    "/energie/messstellen/", "/energie/protokoll/",
    "/ki-aktionen/", "/ki-aktionen/protokoll/",
    "/ki/", "/ki/protokoll/", "/ki/protokoll/?status=FEHLER",
    "/personal/", "/personal/unterlagen/", "/personal/fristen/", "/personal/protokoll/", "/personal/teams/",
    "/personal/arbeitszeitmodelle/", "/personal/lohngruppen/",
    "/qualifikationen/", "/qualifikationen/abdeckung/", "/qualifikationen/fristen/", "/qualifikationen/nachweise/",
    "/qualifikationen/schulungen/", "/qualifikationen/protokoll/",
    "/schichtplanung/", "/schichtplanung/tausch/", "/schichtplanung/abwesenheiten/", "/schichtplanung/protokoll/",
    "/schichtplanung/bedarf/", "/schichtplanung/modelle/", "/schichtplanung/zuordnungen/", "/schichtplanung/mein/",
    "/lohnvorbereitung/", "/lohnvorbereitung/mindestlohn/", "/lohnvorbereitung/lohnarten/",
    "/lohnvorbereitung/erfassungen/", "/lohnvorbereitung/profile/", "/lohnvorbereitung/uebergaben/",
    "/lohnvorbereitung/protokoll/",
]


class QueryBudgetTests(TestCase):
    """assertNumQueries-Prinzip: gleiche Query-Zahl bei zwei Datenmengen, höchstens BUDGET_QUERIES_LISTE."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth import get_user_model

        call_command("erp_grunddaten", verbosity=0)
        cls.user = get_user_model().objects.create_superuser("budget", "budget@example.invalid", "geheim12345")

    def setUp(self):
        self.client.force_login(self.user)

    def _lastdaten(self, faktor):
        with override_settings(DEBUG=True):
            call_command("erzeuge_lastdaten", "--faktor", str(faktor), stdout=StringIO())

    def _queries(self, url):
        from django.test.utils import CaptureQueriesContext

        self.client.get(url)  # aufwärmen (Sitzung, Rechte-Cache)
        with CaptureQueriesContext(connection) as ctx:
            antwort = self.client.get(url)
        self.assertEqual(antwort.status_code, 200, url)
        return len(ctx.captured_queries)

    def test_query_anzahl_konstant_und_im_budget(self):
        from apps.core.performance import BUDGET_QUERIES_LISTE

        self._lastdaten(0.0002)   # 20 Belege, 100 Lagerbewegungen, 40 Buchungen (mind. ein OP je Art)
        klein = {url: self._queries(url) for url in LISTEN_MIT_DATEN}
        self.assertEqual(Beleg.objects.filter(nummer__startswith="LAST-").count(), 20)
        from apps.fibu.models import OffenerPosten
        # leere Listen würden die Seitenabfrage auslassen und den Vergleich verfälschen (Seed fest = reproduzierbar)
        self.assertTrue(OffenerPosten.objects.filter(art="D").exclude(offen=0).exists())
        self._lastdaten(0.00125)  # 125 Belege, 625 Lagerbewegungen, 250 Buchungen (> eine Seite)
        self.assertEqual(Beleg.objects.filter(nummer__startswith="LAST-").count(), 125)
        for url in LISTEN_MIT_DATEN:
            with self.subTest(url=url):
                gross = self._queries(url)
                self.assertEqual(gross, klein[url], f"{url}: {klein[url]} Queries bei 20, {gross} bei 125 Datensätzen")
                self.assertLessEqual(gross, BUDGET_QUERIES_LISTE, url)

    def test_weitere_listen_im_budget(self):
        from apps.core.performance import BUDGET_QUERIES_LISTE

        for url in WEITERE_LISTEN:
            with self.subTest(url=url):
                self.assertLessEqual(self._queries(url), BUDGET_QUERIES_LISTE, url)

    def test_seitengroesse_50(self):
        from apps.core.performance import SEITENGROESSE

        self._lastdaten(0.00125)
        for url, schluessel in [("/belege/", "page_obj"), ("/stammdaten/artikel/", "page_obj"),
                                ("/lager/journal/", "page_obj"), ("/fibu/buchungen/", "seite"),
                                ("/fibu/op/", "seite"), ("/fibu/eingangsrechnungen/", "seite"),
                                ("/vertrieb/rechnungen/", "seite")]:
            with self.subTest(url=url):
                seite = self.client.get(url).context[schluessel]
                self.assertEqual(seite.paginator.per_page, SEITENGROESSE)
        self.assertEqual(len(self.client.get("/belege/").context["page_obj"].object_list), SEITENGROESSE)
        api = self.client.get("/api/v1/belege/").json()
        self.assertEqual(len(api["results"]), SEITENGROESSE)


class IndexTests(TestCase):
    """Die Indizes aus Feature 17 existieren nach migrate und werden für die typischen Abfragen genutzt."""

    INDIZES = {
        "belege_beleg": ["beleg_datum_desc_idx", "beleg_art_status_datum_idx", "beleg_nummer_trgm_idx",
                         "beleg_betreff_trgm_idx"],
        "fibu_buchung": ["buchung_datum_desc_idx", "buchung_erfasst_idx", "buchung_quelle_idx"],
        "fibu_buchungszeile": ["bzeile_konto_saldo_idx"],
        "fibu_offenerposten": ["op_offen_faellig_idx"],
        "stammdaten_artikel": ["artikel_nummer_trgm_idx", "artikel_bez_trgm_idx"],
        "stammdaten_geschaeftspartner": ["partner_name_trgm_idx", "partner_nummer_trgm_idx"],
    }

    def test_extension_und_indizes_vorhanden(self):
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
            self.assertIsNotNone(cur.fetchone(), "pg_trgm fehlt")
            cur.execute("SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()")
            vorhanden = {(t, i): d for t, i, d in cur.fetchall()}
        for tabelle, namen in self.INDIZES.items():
            for name in namen:
                with self.subTest(index=name):
                    self.assertIn((tabelle, name), vorhanden)
        self.assertIn("gin_trgm_ops", vorhanden[("stammdaten_geschaeftspartner", "partner_name_trgm_idx")])
        self.assertIn("WHERE", vorhanden[("fibu_offenerposten", "op_offen_faellig_idx")])

    def test_trigramm_index_wird_fuer_suche_genutzt(self):
        call_command("erp_grunddaten", verbosity=0)
        with connection.cursor() as cur:
            cur.execute("SET LOCAL enable_seqscan = off")  # kleine Testtabelle: Planer zur Indexwahl zwingen
        plan = Geschaeftspartner.objects.filter(name__icontains="müller").explain()
        self.assertIn("partner_name_trgm_idx", plan)

    def test_belegsuche_findet_ueber_partnername(self):
        from apps.belege.views import _suchfilter

        call_command("erp_grunddaten", verbosity=0)
        p = Geschaeftspartner.objects.create(nummer="K-TRGM", name="Trigramm Testkunde GmbH", ist_kunde=True)
        b = Beleg.objects.create(belegart=Beleg.Belegart.ANGEBOT, partner=p)
        self.assertIn(b, Beleg.objects.filter(_suchfilter("testkunde")))
        # unspezifischer Begriff (mehr Partner als Grenze) → JOIN-Variante liefert dasselbe Ergebnis
        self.assertIn(b, Beleg.objects.filter(_suchfilter("testkunde", max_partner=0)))


class CacheTests(TestCase):
    """Caching: Rechte/Menü/Stammdaten/Kennzahlen gecacht und per Signal invalidiert – GoBD-Daten nie."""

    @classmethod
    def setUpTestData(cls):
        from datetime import date

        from django.contrib.auth import get_user_model

        from apps.fibu import services as S

        call_command("erp_grunddaten", verbosity=0)
        S.geschaeftsjahr_anlegen(date.today().year)
        User = get_user_model()
        cls.admin = User.objects.create_superuser("cache_admin", "c@example.invalid", "geheim12345")
        cls.user = User.objects.create_user("cache_user", password="geheim12345")

    def _cache_schluessel(self):
        from django.core.cache import cache

        return [k.split(":", 2)[-1] for k in cache._cache.keys()]  # LocMem: "pyron:1:<schlüssel>"

    def _frisch(self, user):
        from django.contrib.auth import get_user_model

        return get_user_model().objects.get(pk=user.pk)  # neues Objekt = neuer Request (ohne _erp_rechte)

    def test_backend_ohne_pflichtabhaengigkeit(self):
        from django.conf import settings

        self.assertEqual(settings.CACHES["default"]["BACKEND"], "django.core.cache.backends.locmem.LocMemCache")
        with open(settings.BASE_DIR / "requirements.txt", encoding="utf-8") as f:
            self.assertNotIn("redis", f.read().lower())

    def test_rechte_gecacht_und_gruppenaenderung_sofort_wirksam(self):
        from django.test.utils import CaptureQueriesContext

        from apps.core.models import Rolle
        from apps.core.permissions import hat_recht

        self.assertFalse(hat_recht(self._frisch(self.user), "stammdaten", "lesen"))
        with CaptureQueriesContext(connection) as ctx:
            self.assertFalse(hat_recht(self._frisch(self.user), "stammdaten", "lesen"))
        self.assertEqual(len(ctx.captured_queries), 1, "nur das Laden des Benutzers, Rechte aus dem Cache")
        Rolle.objects.get(name="Sachbearbeiter Einkauf").benutzer.add(self.user)   # m2m-Signal
        self.assertTrue(hat_recht(self._frisch(self.user), "stammdaten", "lesen"))
        self.user.groups.clear()
        self.assertFalse(hat_recht(self._frisch(self.user), "stammdaten", "lesen"))

    def test_profilrechte_und_modul_deaktivierung_invalidieren(self):
        from apps.core.models import Modul, Rolle
        from apps.core.permissions import hat_recht
        from apps.core.rechte import modulrechte_setzen, modulrechte_von

        rolle = Rolle.objects.get(name="Sachbearbeiter Einkauf")
        rolle.benutzer.add(self.user)
        self.assertFalse(hat_recht(self._frisch(self.user), "stammdaten", "loeschen"))
        matrix = modulrechte_von(rolle)
        matrix.setdefault("stammdaten", set()).add("loeschen")
        modulrechte_setzen(rolle, matrix)  # Group.permissions m2m-Signal
        self.assertTrue(hat_recht(self._frisch(self.user), "stammdaten", "loeschen"))
        self.assertTrue(hat_recht(self._frisch(self.admin), "fibu", "lesen"))
        modul = Modul.objects.get(code="fibu")
        modul.aktiv = False
        modul.save()  # post_save-Signal: Module + Rechte neu
        self.assertFalse(hat_recht(self._frisch(self.admin), "fibu", "lesen"))
        self.client.force_login(self.admin)
        codes = [m.code for m in self.client.get("/").context["erp_module"]]
        self.assertNotIn("fibu", codes)

    def test_superuser_status_sofort_wirksam(self):
        from apps.core.permissions import hat_recht

        self.assertFalse(hat_recht(self._frisch(self.user), "fibu", "lesen"))
        self.user.is_superuser = True
        self.user.save()
        self.assertTrue(hat_recht(self._frisch(self.user), "fibu", "lesen"))

    def test_dashboard_kennzahlen_gecacht_mit_stand_und_aktualisieren(self):
        from django.test.utils import CaptureQueriesContext

        from apps.stammdaten.models import Artikel, Einheit, Steuersatz

        self.client.force_login(self.admin)
        erste = self.client.get("/")
        self.assertContains(erste, "Kennzahlen Stand")
        with CaptureQueriesContext(connection) as kalt:
            self.client.get("/?neu=1")
        with CaptureQueriesContext(connection) as warm:
            antwort = self.client.get("/")
        self.assertLess(len(warm.captured_queries), len(kalt.captured_queries) - 5)
        anzahl = antwort.context["kennzahlen"]["Artikel"]
        Artikel.objects.create(artikelnummer="CACHE-1", bezeichnung="Cache-Test", einheit=Einheit.objects.first(),
                               steuersatz=Steuersatz.objects.first())
        self.assertEqual(self.client.get("/").context["kennzahlen"]["Artikel"], anzahl)  # bis Ablauf gecacht
        self.assertEqual(self.client.get("/?neu=1").context["kennzahlen"]["Artikel"], anzahl + 1)
        self.assertTrue(all(k.startswith(("erp:rechte:", "erp:stamm:", "erp:kz:")) for k in self._cache_schluessel()))

    def test_cockpit_gecacht(self):
        from django.test.utils import CaptureQueriesContext

        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/reporting/cockpit/"), "Kennzahlen Stand")
        with CaptureQueriesContext(connection) as warm:
            self.client.get("/reporting/cockpit/")
        with CaptureQueriesContext(connection) as kalt:
            self.client.get("/reporting/cockpit/?neu=1")
        self.assertLess(len(warm.captured_queries), len(kalt.captured_queries))

    def test_gobd_daten_nie_im_cache_und_sofort_sichtbar(self):
        """Belege, Buchungen, Kontoblatt, Bilanz/SuSa, OP-Liste und DMS-Archiv lesen immer live."""
        from datetime import date

        from django.core.cache import cache

        from apps.core.cache import ERLAUBTE_PRAEFIXE
        from apps.fibu import services as S
        self.client.force_login(self.admin)
        heute = date.today()
        b1 = S.buchen(heute, "GOBD-1", "Erste Buchung", [{"konto": "1200", "soll": "100"},
                                                       {"konto": "8400", "haben": "100"}])
        bank = S.konto("1200")
        urls = ["/belege/", "/fibu/buchungen/", f"/fibu/buchungen/{b1.pk}/", f"/fibu/konten/{bank.pk}/",
                "/fibu/auswertungen/susa/", "/fibu/auswertungen/bilanz/", "/fibu/op/", "/dms/dokumente/"]
        cache.clear()
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        fremd = [k for k in self._cache_schluessel() if not k.startswith(ERLAUBTE_PRAEFIXE)]
        self.assertEqual(fremd, [], "GoBD-relevante Ansichten dürfen nichts außer Rechten/Menü cachen")
        self.assertFalse([k for k in self._cache_schluessel() if k.startswith("erp:kz:")],
                         "Fibu-Ansichten dürfen keine (gecachten) Kennzahlen verwenden")
        # neue Buchung ist ohne Wartezeit in Journal und Kontoblatt sichtbar
        S.buchen(heute, "GOBD-2", "Zweite Buchung", [{"konto": "1200", "soll": "55"}, {"konto": "8400", "haben": "55"}])
        self.assertContains(self.client.get("/fibu/buchungen/"), "GOBD-2")
        self.assertContains(self.client.get(f"/fibu/konten/{bank.pk}/"), "GOBD-2")
