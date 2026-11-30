"""Tests für kontextuelle Hilfe & Onboarding (Feature 16): Markdown-Sicherheit, Artikel/Links, Rechtefilter,
Panel-Zuordnung, Suche, Feldhilfen, Einführungs-Fortschritt, Admin-Reset, Command und Query-Budget."""
import re
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core import hilfe, onboarding
from apps.core.markdown_lite import link_ziel, umwandeln
from apps.core.models import AuditLog, Einfuehrung, Modul, Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import rechte_cache_leeren
from apps.core.rechte import modulrechte_setzen

User = get_user_model()
LINK = re.compile(r"\]\(((?:url|hilfe):[^)\s]+)\)")


class HilfeBasis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.rolle = Rolle.objects.create(name="H Einkauf")
        modulrechte_setzen(cls.rolle, {"einkauf": ["lesen"]})
        cls.u = User.objects.create_user("hilfe_ek", password="x")
        cls.u.groups.add(cls.rolle)
        cls.admin = User.objects.create_superuser("hilfeadmin", password="x")

    def setUp(self):
        cache.clear()
        hilfe.neu_laden()

    def frisch(self, user=None):
        return User.objects.get(pk=(user or self.u).pk)


class MarkdownTests(TestCase):
    def test_html_wird_maskiert_und_javascript_links_verworfen(self):
        html = umwandeln("Text <script>alert(1)</script> [böse](javascript:alert(1)) [gut](/hilfe/)")
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("javascript:", html)
        self.assertIn('<a href="/hilfe/">gut</a>', html)

    def test_interne_ziele_werden_aufgeloest(self):
        self.assertEqual(link_ziel("hilfe:einkauf"), reverse("core:hilfe_artikel", args=["einkauf"]))
        self.assertEqual(link_ziel("url:core:dashboard"), reverse("core:dashboard"))
        self.assertIsNone(link_ziel("url:gibt:esnicht"))
        self.assertIsNone(link_ziel("data:text/html,x"))

    def test_formatierung(self):
        html = umwandeln("# Titel\n\n- **fett** und *kursiv*\n- `code`\n\n| a | b |\n|---|---|\n| 1 | 2 |")
        for teil in ("<h", "<ul", "<strong>fett</strong>", "<em>kursiv</em>", "<code>code</code>", "<table"):
            self.assertIn(teil, html)


class ArtikelTests(HilfeBasis):
    def test_alle_artikel_gueltig_links_aufloesbar_module_existieren(self):
        artikel = hilfe.alle()
        self.assertGreaterEqual(len(artikel), 20)
        self.assertIn(hilfe.STANDARD_SLUG, artikel)
        module = set(Modul.objects.values_list("code", flat=True))
        for a in artikel.values():
            self.assertTrue(a.titel and a.html, a.slug)
            for m in a.module:
                self.assertIn(m, module, f"{a.datei}: unbekanntes Modul {m}")
            for ziel in LINK.findall(a.text):
                self.assertIsNotNone(link_ziel(ziel), f"{a.datei}: Link {ziel} nicht auflösbar")

    def test_onboarding_schritte_verweisen_auf_vorhandene_artikel_und_seiten(self):
        for s in onboarding.SCHRITTE.values():
            self.assertTrue(s.url, s.code)
            if s.hilfe:
                self.assertIsNotNone(hilfe.holen(s.hilfe), s.code)
        for name, codes in onboarding.PROFIL_SCHRITTE.items():
            self.assertTrue(set(codes) <= set(onboarding.SCHRITTE), name)

    def test_seitenzuordnung(self):
        a = self.admin
        self.assertEqual(hilfe.fuer_seite(a, "fibu:bank_import").slug, "fibu_bank")
        self.assertEqual(hilfe.fuer_seite(a, "produktion:terminal").slug, "terminal")
        self.assertEqual(hilfe.fuer_seite(a, "produktion:akkord_pdf").slug, "akkord")
        self.assertEqual(hilfe.fuer_seite(a, "einkauf:liste").slug, "einkauf")
        self.assertEqual(hilfe.fuer_seite(a, "gibt:es_nicht").slug, "start")
        self.assertEqual(hilfe.fuer_seite(a, "").slug, "start")

    def test_suche_findet_stichwort(self):
        slugs = [a.slug for a, _ in hilfe.suchen(self.admin, "mahnlauf")]
        self.assertEqual(slugs[0], "mahnwesen")
        self.assertEqual(hilfe.suchen(self.admin, "xyzgibtesnicht"), [])


class RechtefilterTests(HilfeBasis):
    def test_sichtbar_nur_mit_leserecht(self):
        slugs = {a.slug for a in hilfe.sichtbare(self.frisch())}
        self.assertIn("einkauf", slugs)
        self.assertIn("start", slugs)  # ohne Modulangabe für alle
        for fremd in ("fibu", "fibu_bank", "mahnwesen", "lager", "verwaltung", "terminal"):
            self.assertNotIn(fremd, slugs)

    def test_index_suche_und_artikel(self):
        self.client.force_login(self.u)
        antwort = self.client.get(reverse("core:hilfe"))
        self.assertContains(antwort, "Bestellungen")
        self.assertNotContains(antwort, reverse("core:hilfe_artikel", args=["fibu"]))
        self.assertIn("page_obj", antwort.context)
        self.assertNotContains(self.client.get(reverse("core:hilfe"), {"q": "mahnlauf"}),
                               reverse("core:hilfe_artikel", args=["mahnwesen"]))
        self.assertEqual(self.client.get(reverse("core:hilfe_artikel", args=["einkauf"])).status_code, 200)
        self.assertEqual(self.client.get(reverse("core:hilfe_artikel", args=["fibu"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("core:hilfe_artikel", args=["gibtsnicht"])).status_code, 404)

    def test_panel_faellt_ohne_recht_auf_start_zurueck(self):
        self.client.force_login(self.u)
        antwort = self.client.get(reverse("core:hilfe_panel"), {"seite": "fibu:bank_import"})
        self.assertEqual(antwort.context["artikel"].slug, "start")
        antwort = self.client.get(reverse("core:hilfe_panel"), {"seite": "einkauf:liste"})
        self.assertEqual(antwort.context["artikel"].slug, "einkauf")

    def test_inaktives_modul_unsichtbar(self):
        Modul.objects.filter(code="einkauf").update(aktiv=False)
        rechte_cache_leeren()
        self.assertNotIn("einkauf", {a.slug for a in hilfe.sichtbare(self.frisch(self.admin))})

    def test_anonym_wird_zum_login_geleitet(self):
        for url in (reverse("core:hilfe"), reverse("core:hilfe_panel"), reverse("core:einfuehrung")):
            antwort = self.client.get(url)
            self.assertEqual(antwort.status_code, 302)
            self.assertIn("/anmelden/", antwort["Location"])

    def test_panel_im_layout_ohne_cdn(self):
        self.client.force_login(self.u)
        html = self.client.get(reverse("core:hilfe")).content.decode()
        self.assertIn('id="hilfepanel"', html)
        self.assertIn(reverse("core:hilfe_panel"), html)
        self.assertNotIn("unpkg.com", html)
        self.assertEqual(html.count("cdn.jsdelivr"), 3)  # unverändert gegenüber vorher (Bootstrap/Icons)


class FeldhilfeTests(HilfeBasis):
    def test_formular_feldhilfe_und_tooltip(self):
        from apps.belege.forms import BelegForm

        feld = BelegForm().fields["leistungsdatum"]
        self.assertIn("§ 14 UStG", feld.help_text)
        self.assertEqual(feld.widget.attrs.get("title"), feld.help_text)

    def test_crud_formular_zeigt_feldhilfe(self):
        from apps.stammdaten.urls import HILFE_ARTIKEL

        self.client.force_login(self.admin)
        antwort = self.client.get(reverse("stammdaten:artikel_neu"))
        self.assertEqual(antwort.status_code, 200)
        feld, text = next(iter(HILFE_ARTIKEL.items()))
        self.assertContains(antwort, text[:30])


class OnboardingBasis(HilfeBasis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from django.contrib.auth.models import Group

        cls.buha = User.objects.create_user("buha", password="x")
        cls.buha.groups.add(Group.objects.get(name="Buchhaltung"))
        cls.ek = User.objects.create_user("ek", password="x")
        cls.ek.groups.add(Group.objects.get(name="Sachbearbeiter Einkauf"))


class OnboardingTests(OnboardingBasis):
    def test_schritte_je_profil_und_nur_berechtigte(self):
        buha = [s.code for s in onboarding.schritte_fuer(self.frisch(self.buha))]
        self.assertIn("fibu_journal", buha)
        self.assertIn("mahnwesen", buha)
        self.assertNotIn("einkauf_bestellung", buha)
        ek = [s.code for s in onboarding.schritte_fuer(self.frisch(self.ek))]
        self.assertIn("einkauf_bestellung", ek)
        self.assertNotIn("fibu_journal", ek)
        # eigenes Profil ohne Vorlage: allgemeine + Kern-Schritte der berechtigten Module
        eigen = [s.code for s in onboarding.schritte_fuer(self.frisch())]
        self.assertIn("einkauf_bestellung", eigen)
        self.assertTrue(all(onboarding.SCHRITTE[c].erlaubt(self.frisch()) for c in eigen))
        self.assertNotIn("lager_bestand", eigen)
        admin = [s.code for s in onboarding.schritte_fuer(self.frisch(self.admin))]
        self.assertIn("verwaltung_benutzer", admin)

    def test_fortschritt_wird_gespeichert_und_abgeschlossen(self):
        u = self.frisch(self.ek)
        self.assertTrue(onboarding.anzeigen(u))
        codes = [s.code for s in onboarding.schritte_fuer(u)]
        onboarding.abhaken(u, codes[0])
        d = Einfuehrung.objects.get(benutzer=u)
        self.assertEqual(d.erledigt, [codes[0]])
        self.assertIsNone(d.abgeschlossen_am)
        onboarding.abhaken(u, codes[0], erledigt=False)
        self.assertEqual(Einfuehrung.objects.get(benutzer=u).erledigt, [])
        onboarding.abhaken(u, "gibt_es_nicht")
        for c in codes:
            onboarding.abhaken(u, c)
        d.refresh_from_db()
        self.assertIsNotNone(d.abgeschlossen_am)
        self.assertFalse(onboarding.anzeigen(self.frisch(self.ek)))
        self.assertEqual(onboarding.status(self.frisch(self.ek)).prozent, 100)

    def test_ueberspringen_und_neu_starten_ueber_oberflaeche(self):
        self.client.force_login(self.ek)
        self.assertContains(self.client.get("/"), "Einführung")
        self.assertIn("einfuehrung", [k["code"] for k in self.client.get("/").context["karten"]])
        antwort = self.client.post(reverse("core:einfuehrung_aktion"), {"aktion": "ausblenden", "weiter": "/"})
        self.assertRedirects(antwort, "/", fetch_redirect_response=False)
        self.assertTrue(Einfuehrung.objects.get(benutzer=self.ek).ausgeblendet)
        self.assertNotIn("einfuehrung", [k["code"] for k in self.client.get("/").context["karten"]])
        self.assertEqual(self.client.get(reverse("core:einfuehrung")).status_code, 200)
        self.client.post(reverse("core:einfuehrung_aktion"), {"aktion": "neu_starten"})
        self.assertFalse(Einfuehrung.objects.get(benutzer=self.ek).ausgeblendet)
        self.assertIn("einfuehrung", [k["code"] for k in self.client.get("/").context["karten"]])

    def test_aktion_abhaken_und_fremde_weiterleitung(self):
        self.client.force_login(self.ek)
        antwort = self.client.post(reverse("core:einfuehrung_aktion"),
                                   {"aktion": "erledigt:einkauf_bestellung", "weiter": "https://boese.example/"})
        self.assertRedirects(antwort, reverse("core:einfuehrung"), fetch_redirect_response=False)
        self.assertIn("einkauf_bestellung", Einfuehrung.objects.get(benutzer=self.ek).erledigt)
        self.assertEqual(self.client.get(reverse("core:einfuehrung_aktion")).status_code, 405)

    def test_schritt_oeffnen_hakt_ab_und_prueft_recht(self):
        self.client.force_login(self.ek)
        antwort = self.client.get(reverse("core:einfuehrung_schritt", args=["einkauf_bestellung"]))
        self.assertRedirects(antwort, reverse("einkauf:liste"), fetch_redirect_response=False)
        self.assertIn("einkauf_bestellung", Einfuehrung.objects.get(benutzer=self.ek).erledigt)
        self.assertEqual(self.client.get(reverse("core:einfuehrung_schritt", args=["fibu_journal"])).status_code,
                         403)
        self.assertEqual(self.client.get(reverse("core:einfuehrung_schritt", args=["gibtsnicht"])).status_code, 404)

    def test_widget_endpoint(self):
        self.client.force_login(self.ek)
        antwort = self.client.get(reverse("core:dashboard_widget", args=["einfuehrung"]))
        self.assertContains(antwort, "erledigt")


class ResetTests(OnboardingBasis):
    def test_admin_setzt_zurueck_mit_audit_log(self):
        onboarding.ausblenden(self.frisch(self.ek))
        url = reverse("core:einfuehrung_zuruecksetzen", args=[self.ek.pk])
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertContains(self.client.get(reverse("core:benutzer_bearbeiten", args=[self.ek.pk])), url)
        antwort = self.client.post(url)
        self.assertRedirects(antwort, reverse("core:benutzer_bearbeiten", args=[self.ek.pk]),
                             fetch_redirect_response=False)
        d = Einfuehrung.objects.get(benutzer=self.ek)
        self.assertFalse(d.ausgeblendet)
        self.assertEqual(d.erledigt, [])
        self.assertEqual(d.zurueckgesetzt_von, self.admin)
        self.assertIsNotNone(d.zurueckgesetzt_am)
        self.assertTrue(AuditLog.objects.filter(objekt_id=str(d.pk), app_label="core").exists())

    def test_reset_ohne_verwaltungsrecht_verboten(self):
        onboarding.ausblenden(self.frisch(self.ek))
        self.client.force_login(self.buha)
        antwort = self.client.post(reverse("core:einfuehrung_zuruecksetzen", args=[self.ek.pk]))
        self.assertEqual(antwort.status_code, 403)
        self.assertTrue(Einfuehrung.objects.get(benutzer=self.ek).ausgeblendet)

    def test_command(self):
        onboarding.ausblenden(self.frisch(self.ek))
        onboarding.ausblenden(self.frisch(self.buha))
        with self.assertRaises(CommandError):
            call_command("erp_einfuehrung_zuruecksetzen", stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command("erp_einfuehrung_zuruecksetzen", benutzer=["niemand"], stdout=StringIO())
        call_command("erp_einfuehrung_zuruecksetzen", benutzer=["ek"], nur_anzeigen=True, stdout=StringIO())
        self.assertTrue(Einfuehrung.objects.get(benutzer=self.ek).ausgeblendet)
        out = StringIO()
        call_command("erp_einfuehrung_zuruecksetzen", gruppe=["Sachbearbeiter Einkauf"], stdout=out)
        self.assertIn("1 Benutzer", out.getvalue())
        self.assertFalse(Einfuehrung.objects.get(benutzer=self.ek).ausgeblendet)
        self.assertTrue(Einfuehrung.objects.get(benutzer=self.buha).ausgeblendet)


class PerformanceTests(OnboardingBasis):
    def anzahl(self, url, **params):
        with CaptureQueriesContext(connection) as ctx:
            antwort = self.client.get(url, params)
        self.assertEqual(antwort.status_code, 200)
        return len(ctx.captured_queries)

    def test_hilfe_im_budget(self):
        self.client.force_login(self.ek)
        self.client.get(reverse("core:hilfe"))  # Caches füllen
        for url, params in ((reverse("core:hilfe"), {}), (reverse("core:hilfe"), {"q": "bestellung"}),
                            (reverse("core:hilfe_panel"), {"seite": "einkauf:liste"}),
                            (reverse("core:hilfe_artikel", args=["einkauf"]), {})):
            self.assertLessEqual(self.anzahl(url, **params), BUDGET_QUERIES_LISTE, url)

    def test_startseite_mit_einfuehrung_im_budget(self):
        self.client.force_login(self.ek)
        self.client.get("/")
        mit = self.anzahl("/")
        self.assertLessEqual(mit, BUDGET_QUERIES_LISTE)
        onboarding.abhaken(self.frisch(self.ek), "einkauf_bestellung")
        self.assertEqual(self.anzahl("/"), mit)  # Fortschritt ändert die Anzahl nicht
