"""Tests für Dashboard-Personalisierung & Widgets (Feature 14): Rechteprüfung, Rollen-Standard vs. persönliches
Layout, Zurücksetzen, Anordnen/Größe, Query-Budget, Fehlerisolation, Cache-Invalidierung und Chart.js lokal."""
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core import widgets as W
from apps.core.cache import PRAEFIX_KENNZAHLEN
from apps.core.models import DashboardLayout, Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.profile import PROFIL_DASHBOARDS
from apps.core.rechte import modulrechte_setzen

User = get_user_model()
URL = "/"
ANPASSEN = "/dashboard/anpassen/"


def codes(eintraege):
    return [e["code"] for e in eintraege]


class DashboardBasis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.einkauf = Rolle.objects.create(name="D Einkauf")
        modulrechte_setzen(cls.einkauf, {"einkauf": ["lesen"], "lager": ["lesen"]})
        cls.fibu = Rolle.objects.create(name="D Fibu")
        modulrechte_setzen(cls.fibu, {"fibu": ["lesen"]})
        cls.u = User.objects.create_user("dash", password="x")
        cls.u.groups.add(cls.einkauf)
        cls.admin = User.objects.create_superuser("dashadmin", password="x")

    def setUp(self):
        cache.clear()
        # Die automatisch vorangestellte Einführungskarte (Feature 16) wird in apps.core.tests_hilfe geprüft;
        # hier geht es nur um die Layout-Widgets.
        patcher = mock.patch("apps.core.views_dashboard.onboarding.anzeigen", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def frisch(self, user=None):
        return User.objects.get(pk=(user or self.u).pk)

    def anpassen(self, aktion, reihenfolge, **felder):
        return self.client.post(ANPASSEN, {"aktion": aktion, "reihenfolge": ",".join(reihenfolge), **felder})


class RechteTests(DashboardBasis):
    def test_nur_berechtigte_widgets_waehlbar(self):
        verfuegbar = {w.code for w in W.verfuegbare(self.frisch())}
        self.assertIn("offene_bestellungen", verfuegbar)
        self.assertIn("lager_unterschreitungen", verfuegbar)
        self.assertIn("kennzahlen", verfuegbar)  # Recht auf eines der Quellmodule genügt
        for fremd in ("op_ueberfaellig", "umsatz_monat", "sepa_offen", "letzte_belege", "dms_eingang"):
            self.assertNotIn(fremd, verfuegbar)

    def test_endpoint_ohne_recht_403_mit_recht_200(self):
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(reverse("core:dashboard_widget", args=["op_ueberfaellig"])).status_code, 403)
        antwort = self.client.get(reverse("core:dashboard_widget", args=["offene_bestellungen"]))
        self.assertContains(antwort, "Offene Bestellungen")
        self.assertEqual(self.client.get(reverse("core:dashboard_widget", args=["gibtsnicht"])).status_code, 404)

    def test_nicht_berechtigtes_widget_wird_nicht_angezeigt_und_nicht_hinzugefuegt(self):
        DashboardLayout.objects.create(benutzer=self.u, widgets=[{"code": "op_ueberfaellig", "groesse": "mittel"},
                                                                 {"code": "offene_bestellungen", "groesse": "klein"}])
        self.client.force_login(self.u)
        antwort = self.client.get(URL)
        self.assertEqual([c["code"] for c in antwort.context["karten"]], ["offene_bestellungen"])
        self.assertNotContains(antwort, "Überfällige Forderungen")
        self.anpassen("hinzufuegen", ["offene_bestellungen"], neu_code="op_ueberfaellig")
        gespeichert = codes(DashboardLayout.objects.get(benutzer=self.u).widgets)
        # nicht berechtigtes Widget wird nicht neu hinzugefügt, bleibt aber für den Fall erhaltener Rechte gespeichert
        self.assertEqual(gespeichert, ["offene_bestellungen", "op_ueberfaellig"])
        self.assertNotContains(self.client.get(ANPASSEN), 'value="op_ueberfaellig"')

    def test_widget_erscheint_nach_rechtevergabe(self):
        DashboardLayout.objects.create(benutzer=self.u, widgets=[{"code": "op_ueberfaellig", "groesse": "mittel"}])
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(URL).context["karten"], [])
        self.u.groups.add(self.fibu)
        self.assertEqual([c["code"] for c in self.client.get(URL).context["karten"]], ["op_ueberfaellig"])

    def test_rollen_standards_nur_mit_verwaltungsrecht(self):
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(reverse("core:dashboard_standards")).status_code, 403)
        leitung = User.objects.create_user("leit", password="x")
        leitung.groups.add(Rolle.objects.get(name="Leitung"))  # Verwaltung nur lesend
        self.client.force_login(leitung)
        url = reverse("core:dashboard_standard", args=[self.einkauf.pk])
        self.assertContains(self.client.get(url), "nur Leserechte")
        self.assertEqual(self.client.post(url, {"aktion": "speichern", "reihenfolge": "module"}).status_code, 403)


class LayoutTests(DashboardBasis):
    def test_ohne_layout_eingebauter_standard(self):
        ohne = User.objects.create_user("ohne", password="x")
        eintraege, quelle, _ = W.layout_laden(ohne)
        self.assertEqual(quelle, "standard")
        self.assertEqual(codes(eintraege), [c for c, _ in W.FALLBACK])

    def test_rollen_standard_und_zusammenfuehrung_mehrerer_gruppen(self):
        DashboardLayout.objects.create(gruppe=self.einkauf, widgets=[{"code": "offene_bestellungen", "groesse": "klein"},
                                                                     {"code": "module", "groesse": "gross"}])
        DashboardLayout.objects.create(gruppe=self.fibu, widgets=[{"code": "op_ueberfaellig", "groesse": "mittel"},
                                                                  {"code": "module", "groesse": "klein"}])
        eintraege, quelle, _ = W.layout_laden(self.u)
        self.assertEqual((quelle, codes(eintraege)), ("rolle", ["offene_bestellungen", "module"]))
        self.u.groups.add(self.fibu)
        eintraege, quelle, _ = W.layout_laden(self.u)
        # alphabetisch nach Gruppe („D Einkauf“ vor „D Fibu“), doppelte Widgets nur einmal
        self.assertEqual(codes(eintraege), ["offene_bestellungen", "module", "op_ueberfaellig"])
        self.client.force_login(self.u)
        antwort = self.client.get(URL)
        self.assertEqual(antwort.context["quelle"], "rolle")
        self.assertContains(antwort, "Rollen-Standard")

    def test_persoenliches_layout_hat_vorrang(self):
        DashboardLayout.objects.create(gruppe=self.einkauf, widgets=[{"code": "module", "groesse": "gross"}])
        self.client.force_login(self.u)
        self.anpassen("hinzufuegen", ["module"], neu_code="offene_bestellungen", neu_groesse="klein")
        eintraege, quelle, _ = W.layout_laden(self.u)
        self.assertEqual((quelle, eintraege), ("persoenlich", [{"code": "module", "groesse": "gross"},
                                                               {"code": "offene_bestellungen", "groesse": "klein"}]))
        # Rollen-Standard bleibt unverändert
        self.assertEqual(codes(DashboardLayout.objects.get(gruppe=self.einkauf).widgets), ["module"])
        self.assertContains(self.client.get(URL), "Persönliches Dashboard")

    def test_zuruecksetzen_auf_rollen_standard(self):
        DashboardLayout.objects.create(gruppe=self.einkauf, widgets=[{"code": "module", "groesse": "gross"}])
        DashboardLayout.objects.create(benutzer=self.u, widgets=[{"code": "offene_bestellungen", "groesse": "klein"}])
        self.client.force_login(self.u)
        seite = self.client.get(ANPASSEN)
        self.assertContains(seite, "confirm(")  # Bestätigung vor dem Zurücksetzen
        antwort = self.anpassen("zuruecksetzen", ["offene_bestellungen"])
        self.assertRedirects(antwort, ANPASSEN)
        self.assertFalse(DashboardLayout.objects.filter(benutzer=self.u).exists())
        eintraege, quelle, _ = W.layout_laden(self.u)
        self.assertEqual((quelle, codes(eintraege)), ("rolle", ["module"]))
        self.assertEqual(codes(W.rollen_standard(self.u)), ["module"])

    def test_anordnen_auf_ab_drag_und_groesse(self):
        self.client.force_login(self.u)
        start = ["module", "offene_bestellungen", "schnellzugriff"]
        self.anpassen("runter:module", start)
        self.assertEqual(codes(W.layout_laden(self.u)[0]), ["offene_bestellungen", "module", "schnellzugriff"])
        self.anpassen("hoch:schnellzugriff", ["offene_bestellungen", "module", "schnellzugriff"])
        self.assertEqual(codes(W.layout_laden(self.u)[0]), ["offene_bestellungen", "schnellzugriff", "module"])
        # Reihenfolge per Drag&Drop (Formularfeld) + Größe ändern
        self.anpassen("speichern", ["module", "schnellzugriff", "offene_bestellungen"], groesse_module="klein")
        eintraege = W.layout_laden(self.u)[0]
        self.assertEqual(codes(eintraege), ["module", "schnellzugriff", "offene_bestellungen"])
        self.assertEqual(eintraege[0]["groesse"], "klein")
        # Rand: oberstes Widget nach oben bleibt oben; Entfernen
        self.anpassen("hoch:module", codes(eintraege))
        self.assertEqual(codes(W.layout_laden(self.u)[0])[0], "module")
        self.anpassen("entfernen:schnellzugriff", codes(eintraege), groesse_module="klein")
        self.assertEqual(codes(W.layout_laden(self.u)[0]), ["module", "offene_bestellungen"])
        antwort = self.client.get(URL)
        self.assertEqual([c["spalten"] for c in antwort.context["karten"]], [W.SPALTEN["klein"], W.SPALTEN["klein"]])

    def test_normalisieren_ungueltige_eintraege(self):
        self.assertEqual(W.normalisieren([{"code": "module", "groesse": "riesig"}, {"code": "module"}, {"code": "xx"},
                                          None]), [{"code": "module", "groesse": "gross"}])

    def test_admin_pflegt_rollen_standard(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:verwaltung")), "Dashboard-Standards")
        self.assertContains(self.client.get(reverse("core:dashboard_standards")), "D Einkauf")
        url = reverse("core:dashboard_standard", args=[self.einkauf.pk])
        self.client.post(url, {"aktion": "hinzufuegen", "reihenfolge": "", "neu_code": "op_ueberfaellig"})
        self.assertEqual(codes(DashboardLayout.objects.get(gruppe=self.einkauf).widgets), ["op_ueberfaellig"])
        # Mitglied ohne Fibu-Recht sieht das Widget trotzdem nicht
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(URL).context["karten"], [])
        self.client.force_login(self.admin)
        self.client.post(url, {"aktion": "zuruecksetzen", "reihenfolge": "op_ueberfaellig"})
        self.assertFalse(DashboardLayout.objects.filter(gruppe=self.einkauf).exists())

    def test_profil_vorschlaege_gueltig_und_befehl_idempotent(self):
        for name, eintraege in PROFIL_DASHBOARDS.items():
            self.assertEqual(len(W.normalisieren(eintraege)), len(eintraege), name)
        self.assertTrue(DashboardLayout.objects.filter(gruppe__name="Buchhaltung").exists())  # über erp_grunddaten
        call_command("erp_dashboard_standards", verbosity=0, stdout=mock.MagicMock())
        anzahl = DashboardLayout.objects.filter(gruppe__isnull=False).count()
        call_command("erp_dashboard_standards", verbosity=0, stdout=mock.MagicMock())
        self.assertEqual(DashboardLayout.objects.filter(gruppe__isnull=False).count(), anzahl)


class AlleWidgetsTests(DashboardBasis):
    def test_alle_widgets_rendern_fehlerfrei(self):
        self.client.force_login(self.admin)
        for code, w in W.alle().items():
            with self.subTest(code=code):
                antwort = self.client.get(reverse("core:dashboard_widget", args=[code]))
                self.assertEqual(antwort.status_code, 200)
                self.assertNotContains(antwort, "konnte nicht geladen werden")

    def test_startseite_mit_allen_widgets_und_tabletbreite(self):
        DashboardLayout.objects.create(benutzer=self.admin, widgets=[{"code": c} for c in W.alle()])
        self.client.force_login(self.admin)
        antwort = self.client.get(URL)
        self.assertEqual(len(antwort.context["karten"]), len(W.alle()))
        self.assertFalse(any(c["fehler"] for c in antwort.context["karten"]))
        self.assertContains(antwort, "vendor/chartjs/chart.umd.min.js")  # nur bei Diagramm-Widgets eingebunden
        # Raster: bei 768 px (md) höchstens zwei Spalten, keine festen Breiten
        for spalten in W.SPALTEN.values():
            self.assertIn("col-12", spalten)
        self.assertNotIn("min-width:1", antwort.content.decode())


class PerformanceTests(DashboardBasis):
    CACHEBAR = ["offene_bestellungen", "lager_unterschreitungen", "kennzahlen"]
    MEHR = CACHEBAR + ["op_ueberfaellig", "wareneingaenge_heute", "produktion", "dms_eingang", "postfach_fehler",
                       "sepa_offen", "umsatz_monat", "schnellzugriff", "module"]

    def _abfragen(self, user):
        self.client.get(URL)  # Cache füllen
        with CaptureQueriesContext(connection) as erfasst:
            self.assertEqual(self.client.get(URL).status_code, 200)
        return len(erfasst.captured_queries)

    def test_query_anzahl_konstant_und_im_budget(self):
        self.client.force_login(self.admin)
        layout = DashboardLayout.objects.create(benutzer=self.admin, widgets=[{"code": c} for c in self.CACHEBAR])
        wenige = self._abfragen(self.admin)
        layout.widgets = [{"code": c} for c in self.MEHR]
        layout.save()
        viele = self._abfragen(self.admin)
        self.assertEqual(wenige, viele)  # mehr (gecachte) Widgets → nicht mehr Abfragen
        self.assertLessEqual(viele, BUDGET_QUERIES_LISTE)
        from apps.stammdaten.models import Artikel, Einheit, Steuersatz

        for i in range(15):  # mehr Daten → gleiche Anzahl
            Artikel.objects.create(artikelnummer=f"DASH-{i}", bezeichnung="Last", einheit=Einheit.objects.first(),
                                   steuersatz=Steuersatz.objects.first())
        self.client.get(URL)
        with self.assertNumQueries(viele):
            self.client.get(URL)

    def test_live_widgets_konstant_bei_mehr_daten(self):
        """Belege (GoBD) werden live gelesen, aber mit fester Abfrageanzahl."""
        self.client.force_login(self.admin)
        DashboardLayout.objects.create(benutzer=self.admin, widgets=[{"code": "letzte_belege"}, {"code": "favoriten"}])
        vorher = self._abfragen(self.admin)
        self.assertLessEqual(vorher, BUDGET_QUERIES_LISTE)
        self.assertFalse(any("letzte_belege" in k for k in self._schluessel()))

    def _schluessel(self):
        return list(getattr(cache, "_cache", {}).keys())

    def test_cache_nur_erlaubte_schluessel_und_invalidierung_per_signal(self):
        from apps.stammdaten.models import Artikel, Einheit, Steuersatz

        self.client.force_login(self.admin)
        DashboardLayout.objects.create(benutzer=self.admin, widgets=[{"code": "lager_unterschreitungen"}])
        self.client.get(URL)
        schluessel = PRAEFIX_KENNZAHLEN + W.cache_schluessel("lager_unterschreitungen")
        self.assertIsNotNone(cache.get(schluessel))
        Artikel.objects.create(artikelnummer="DASH-X", bezeichnung="Signal", einheit=Einheit.objects.first(),
                               steuersatz=Steuersatz.objects.first())
        self.assertIsNone(cache.get(schluessel))

    def test_nachladen_widgets_nicht_im_seitenaufbau(self):
        self.client.force_login(self.admin)
        DashboardLayout.objects.create(benutzer=self.admin, widgets=[{"code": "umsatz_diagramm"}, {"code": "hinweise"}])
        with mock.patch.object(W.holen("hinweise"), "daten", side_effect=AssertionError("nicht aufrufen")):
            antwort = self.client.get(URL)
        self.assertContains(antwort, 'data-nachladen="1"', count=2)
        self.assertContains(antwort, reverse("core:dashboard_widget", args=["umsatz_diagramm"]))


class FehlerisolationTests(DashboardBasis):
    def test_fehlerhaftes_widget_bricht_seite_nicht(self):
        DashboardLayout.objects.create(benutzer=self.u, widgets=[{"code": "offene_bestellungen"}, {"code": "module"}])
        self.client.force_login(self.u)
        with mock.patch.object(W.holen("offene_bestellungen"), "daten", side_effect=RuntimeError("kaputt")), \
                self.assertLogs("erp.dashboard", level="ERROR"):
            antwort = self.client.get(URL)
            einzeln = self.client.get(reverse("core:dashboard_widget", args=["offene_bestellungen"]))
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "konnte nicht geladen werden")
        self.assertEqual([c["fehler"] for c in antwort.context["karten"]], [True, False])
        self.assertContains(antwort, "Module")  # übrige Widgets werden normal dargestellt
        self.assertEqual(einzeln.status_code, 200)
        self.assertContains(einzeln, "konnte nicht geladen werden")

    def test_fehler_im_template_wird_abgefangen(self):
        kaputt = W.Widget(code="test_kaputt", titel="Kaputt", modul="", daten=lambda k: {},
                          template="core/widgets/gibt_es_nicht.html", typ="liste")
        W.registrieren(kaputt)
        try:
            DashboardLayout.objects.create(benutzer=self.u, widgets=[{"code": "test_kaputt"}, {"code": "module"}])
            self.client.force_login(self.u)
            with self.assertLogs("erp.dashboard", level="ERROR"):
                antwort = self.client.get(URL)
            self.assertEqual(antwort.status_code, 200)
            self.assertEqual([c["fehler"] for c in antwort.context["karten"]], [True, False])
        finally:
            W._REGISTRY.pop("test_kaputt", None)


class ChartJsLokalTests(TestCase):
    def test_kein_chartjs_cdn_in_templates(self):
        for datei in Path(settings.BASE_DIR, "templates").rglob("*.html"):
            self.assertNotIn("cdn.jsdelivr.net/npm/chart.js", datei.read_text(encoding="utf-8"), str(datei))

    def test_chartjs_lokal_mit_lizenz(self):
        ordner = Path(settings.BASE_DIR, "static", "vendor", "chartjs")
        self.assertIn("Chart.js v4.4.4", (ordner / "chart.umd.min.js").read_text(encoding="utf-8")[:600])
        self.assertIn("MIT", (ordner / "LICENSE.md").read_text(encoding="utf-8"))
        self.assertIn("4.4.4", (ordner / "README.md").read_text(encoding="utf-8"))
