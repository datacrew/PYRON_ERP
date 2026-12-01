"""Tests für die Mobile-Optimierung (Feature 15): mobile Grundlage im Layout, untere Navigationsleiste nach Rechten,
Scan-Modus der Suche, Freigaben-Übersicht, mobile Varianten der kritischen Seiten und die PWA-Basis."""
import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.models import Rolle
from apps.core.rechte import modulrechte_setzen

User = get_user_model()


class MobilBasis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = User.objects.get(username="admin")
        leser = Rolle.objects.create(name="M Leser")
        modulrechte_setzen(leser, {"versand": ["lesen"], "lager": ["lesen"]})
        cls.leser = User.objects.create_user("mobil_leser", password="x")
        cls.leser.groups.add(leser)
        freigeber = Rolle.objects.create(name="M Freigeber")
        modulrechte_setzen(freigeber, {"versand": ["lesen", "freigeben"], "bde": ["lesen"]})
        cls.freigeber = User.objects.create_user("mobil_frei", password="x")
        cls.freigeber.groups.add(freigeber)

    def setUp(self):
        cache.clear()

    def seite(self, url, user=None):
        self.client.force_login(user or self.admin)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200, url)
        return r.content.decode()


class LayoutTests(MobilBasis):
    def test_layout_bindet_mobile_dateien_manifest_und_leiste_ein(self):
        html = self.seite("/")
        for teil in ("css/erp-mobil.css", "js/erp-mobil.js", "js/erp-scan.js", 'rel="manifest"',
                     reverse("core:manifest"), 'name="theme-color"', "apple-touch-icon", 'data-sw="/sw.js"',
                     'class="mobil-leiste d-md-none"'):
            self.assertIn(teil, html)

    def test_leiste_zeigt_eintraege_nur_mit_recht(self):
        html = self.seite("/", self.leser)
        self.assertIn(reverse("core:suche") + "?scan=1", html)
        self.assertNotIn(reverse("core:freigaben"), html)
        self.assertNotIn(reverse("produktion:terminal"), html)
        html = self.seite("/", self.freigeber)
        self.assertIn(reverse("core:freigaben"), html)
        self.assertIn(reverse("produktion:terminal"), html)

    def test_aktiver_eintrag_markiert(self):
        html = self.seite(reverse("core:freigaben"))
        self.assertIn(f'href="{reverse("core:freigaben")}" class="active"', html)

    def test_anonym_ohne_leiste(self):
        r = self.client.get(reverse("core:offline"))
        self.assertNotIn("mobil-leiste", r.content.decode())

    def test_statische_dateien_vorhanden(self):
        from django.contrib.staticfiles import finders

        for pfad in ("css/erp-mobil.css", "js/erp-mobil.js", "js/erp-scan.js", "pwa/icon-192.png",
                     "pwa/icon-512.png", "pwa/icon-maskable-512.png", "pwa/apple-touch-icon.png"):
            self.assertIsNotNone(finders.find(pfad), pfad)
        css = open(finders.find("css/erp-mobil.css"), encoding="utf-8").read()
        self.assertIn("min-height: 44px", css)
        self.assertIn(".tabelle-karten", css)


class ScanSucheTests(MobilBasis):
    def test_scan_eindeutig_springt_direkt(self):
        from apps.versand.models import Tour

        t = Tour.objects.order_by("nummer").first()
        self.client.force_login(self.admin)
        r = self.client.get(reverse("core:suche"), {"q": t.nummer, "scan": "1"})
        self.assertRedirects(r, reverse("versand:tour", args=[t.pk]), fetch_redirect_response=False)

    def test_scan_mehrdeutig_zeigt_trefferliste(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("core:suche"), {"q": "TO-2026", "scan": "1"})
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn("nicht eindeutig", html)
        self.assertIn('data-scan-ziel="#suchfeld"', html)
        self.assertIn("data-scan-absenden", html)

    def test_ohne_scan_keine_weiterleitung_und_neue_gruppen(self):
        from apps.wareneingang.models import Wareneingang

        we = Wareneingang.objects.first()
        html = self.seite(reverse("core:suche") + "?q=" + we.nummer)
        self.assertIn("Wareneingänge", html)
        html = self.seite(reverse("core:suche") + "?q=TO-2026")
        self.assertIn("Touren", html)
        html = self.seite(reverse("core:suche") + "?q=LS-2026")
        self.assertIn("Lieferscheine", html)

    def test_neue_gruppen_nur_mit_leserecht(self):
        html = self.seite(reverse("core:suche") + "?q=LS-2026", self.leser)
        self.assertNotIn("Lieferscheine", html)
        html = self.seite(reverse("core:suche") + "?q=TO-2026", self.leser)
        self.assertIn("Touren", html)


class FreigabenTests(MobilBasis):
    def test_admin_sieht_alle_bereiche_mit_zaehler(self):
        html = self.seite(reverse("core:freigaben"))
        for titel in ("Belege im Entwurf", "Bestellungen im Entwurf", "Touren zur Freigabe",
                      "Buchungen nicht festgeschrieben", "Dokumente zu prüfen"):
            self.assertIn(titel, html)
        self.assertIn("freigaben-karten", html)

    def test_nur_bereiche_mit_freigaberecht(self):
        from apps.versand.models import Tour

        html = self.seite(reverse("core:freigaben"), self.freigeber)
        self.assertIn("Touren zur Freigabe", html)
        self.assertNotIn("Belege im Entwurf", html)
        t = Tour.objects.filter(status="GEPLANT").first()
        if t:
            self.assertIn(reverse("versand:tour", args=[t.pk]), html)
        html = self.seite(reverse("core:freigaben"), self.leser)
        self.assertIn("keinem Modul ein Freigaberecht", html)

    def test_reine_anzeige_ohne_aenderung(self):
        from apps.belege.models import Beleg

        vorher = list(Beleg.objects.order_by("pk").values_list("pk", "status"))
        self.seite(reverse("core:freigaben"))
        self.assertEqual(vorher, list(Beleg.objects.order_by("pk").values_list("pk", "status")))

    def test_anonym_zum_login(self):
        r = self.client.get(reverse("core:freigaben"))
        self.assertEqual(r.status_code, 302)


class KritischeSeitenTests(MobilBasis):
    def test_terminal_mit_scan_knoepfen(self):
        html = self.seite(reverse("produktion:terminal"))
        self.assertIn('data-scan-ziel="#kennung"', html)
        self.assertIn('data-scan-ziel="#code"', html)
        self.assertIn('data-scan-weiter="#code"', html)
        self.assertIn('enterkeyhint="send"', html)

    def test_produktion_rueckmeldungen_karten_akkord_feste_spalte(self):
        self.assertIn("tabelle-karten", self.seite(reverse("produktion:rueckmeldungen")))
        self.assertIn("tabelle-karten", self.seite(reverse("produktion:index")))

    def test_wareneingang_karten_und_scanfeld(self):
        from apps.einkauf.models import Bestellung

        html = self.seite(reverse("wareneingang:index"))
        self.assertIn("tabelle-karten", html)
        self.assertIn('data-scan-ziel="#we-scan"', html)
        b = Bestellung.objects.filter(status__in=["BESTELLT", "TEILGELIEFERT"]).first()
        html = self.seite(reverse("wareneingang:buchen", args=[b.pk]))
        self.assertIn("tabelle-karten", html)
        self.assertIn("aktionsleiste-mobil", html)

    def test_versand_tour_und_lvs_karten(self):
        from apps.versand.models import Tour

        t = Tour.objects.first()
        html = self.seite(reverse("versand:tour", args=[t.pk]))
        self.assertIn("tabelle-karten", html)
        self.assertIn("openstreetmap.org/search", html)
        self.assertIn("tabelle-karten", self.seite(reverse("versand:lvs")))

    def test_bank_ohne_ueberlauf_klassen(self):
        html = self.seite(reverse("fibu:bank"))
        self.assertIn("tabelle-karten", html)
        self.assertIn("btn-group btn-group-sm flex-wrap", html)

    def test_cockpit_und_dashboard_kuerzen_beschriftungen(self):
        html = self.seite(reverse("reporting:cockpit"))
        self.assertIn("labelKuerzen", html)
        self.assertIn("euroKurz", html)


class PwaTests(MobilBasis):
    def test_manifest(self):
        r = self.client.get(reverse("core:manifest"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("application/manifest+json"))
        daten = json.loads(r.content)
        self.assertEqual(daten["lang"], "de")
        self.assertEqual(daten["display"], "standalone")
        self.assertEqual(daten["scope"], "/")
        groessen = {(i["sizes"], i["purpose"]) for i in daten["icons"]}
        self.assertTrue({("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= groessen)
        for icon in daten["icons"]:
            self.assertTrue(icon["src"].startswith("/static/pwa/"))

    def test_service_worker_nur_statisch_ohne_schreiben(self):
        r = self.client.get("/sw.js")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("application/javascript"))
        self.assertEqual(r["Service-Worker-Allowed"], "/")
        self.assertEqual(r["Cache-Control"], "no-cache")
        js = r.content.decode()
        self.assertIn('if (req.method !== "GET") return;', js)
        self.assertIn('"/static/"', js)
        self.assertIn(reverse("core:offline"), js)
        self.assertNotIn("sync", js.lower().replace("async", ""))  # keine Hintergrund-Synchronisation

    def test_offline_seite_ohne_anmeldung_und_ohne_cdn(self):
        r = self.client.get(reverse("core:offline"))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn("nicht offline gespeichert", html)
        self.assertNotIn("cdn.jsdelivr", html)

    def test_service_worker_ohne_post(self):
        self.assertEqual(self.client.post("/sw.js").status_code, 405)
