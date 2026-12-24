"""Tests der UI-Modernisierung (Navigation, Oberfläche/eigenes CSS, Mehrfachabsendung)."""
from datetime import timedelta
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Modul, Rolle
from apps.core.navigation import BEREICH_JE_MODUL, BEREICHE, gruppen_bauen
from apps.core.rechte import modulrechte_setzen
from apps.core.registry import erp_module

User = get_user_model()


class NavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.admin = User.objects.create_superuser("navadmin", password="x")
        cls.einkauf = User.objects.create_user("naveinkauf", password="x")
        rolle = Rolle.objects.create(name="Nav-Test")
        modulrechte_setzen(rolle, {"einkauf": ["lesen"], "lager": ["lesen"]})
        cls.einkauf.groups.add(rolle)

    def test_alle_module_haben_einen_bereich(self):
        bekannt = {s for s, _, _ in BEREICHE}
        for m in erp_module():
            with self.subTest(modul=m["code"]):
                self.assertIn(m["code"], BEREICH_JE_MODUL, "Modul ohne Fachbereich – landet unter „Weitere“")
                self.assertIn(BEREICH_JE_MODUL[m["code"]], bekannt)

    def test_nur_module_mit_leserecht_und_keine_leeren_gruppen(self):
        self.client.force_login(self.einkauf)
        r = self.client.get(reverse("core:dashboard"))
        gruppen = r.context["nav_gruppen"]()
        self.assertEqual([g.schluessel for g in gruppen], ["einkauf"])
        self.assertEqual({e.code for e in gruppen[0].eintraege}, {"einkauf", "lager"})
        self.assertContains(r, 'data-gruppe="einkauf"')
        self.assertNotContains(r, 'data-gruppe="finanzen"')
        self.assertNotContains(r, 'data-modul="fibu"')

    def test_aktiver_bereich_ist_geoeffnet(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("einkauf:index"))
        self.assertContains(r, 'class="nav-gruppe nav-gruppe-aktiv" data-gruppe="einkauf"')
        self.assertContains(r, 'class="collapse nav-gruppe-inhalt show" id="navgr-einkauf"')
        self.assertContains(r, 'aria-expanded="false"')  # andere Gruppen geschlossen
        self.assertEqual(r.content.decode().count('aria-current="page"'), 1)

    def test_laengstes_praefix_gewinnt(self):
        module = list(Modul.objects.filter(code__in=["produktion", "akkord"], aktiv=True))
        self.assertEqual(len(module), 2)
        anfrage = RequestFactory().get("/produktion/akkord/irgendwas/")
        anfrage.resolver_match = SimpleNamespace(view_name="")
        aktive = [e.code for g in gruppen_bauen(anfrage, module) for e in g.eintraege if e.aktiv]
        self.assertEqual(aktive, ["akkord"])

    def test_inaktives_modul_nicht_im_menue(self):
        Modul.objects.filter(code="fibu").update(aktiv=False)
        from apps.core.permissions import rechte_cache_leeren

        rechte_cache_leeren()
        self.client.force_login(self.admin)
        r = self.client.get(reverse("core:dashboard"))
        self.assertNotContains(r, 'data-modul="fibu"')
        self.assertContains(r, 'data-modul="fibu_bank"')

    def test_mein_bereich_offen_auf_eigener_seite(self):
        self.client.force_login(self.einkauf)
        r = self.client.get(reverse("jobs:meine"))
        self.assertContains(r, 'class="collapse nav-gruppe-inhalt show" id="navgr-mein"')


class EigenesCssTests(TestCase):
    """Punkt 3: eigenes CSS nur durch Administratoren, ohne externe Ressourcen, abschaltbar."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.admin = User.objects.create_superuser("cssadmin", password="x")
        cls.leser = User.objects.create_user("cssleser", password="x")
        rolle = Rolle.objects.create(name="CSS-Leser")
        modulrechte_setzen(rolle, {"verwaltung": ["lesen"], "einkauf": ["lesen"]})
        cls.leser.groups.add(rolle)

    def _speichern(self, css, aktiv=True, user=None):
        self.client.force_login(user or self.admin)
        daten = {"css": css}
        if aktiv:
            daten["aktiv"] = "on"
        return self.client.post(reverse("core:oberflaeche"), daten)

    def test_pruefung_lehnt_externe_ressourcen_und_ausbrueche_ab(self):
        from apps.core.oberflaeche import css_pruefen

        schlecht = [
            "@import url(https://evil.example/x.css);",
            "@import 'x.css';",
            "body{background:url(https://evil.example/p.png)}",
            "body{background:url('//evil.example/p.png')}",
            "body{background:u\\72l(https://evil.example/p.png)}",
            "body{background:\\75 rl(https://evil.example/p.png)}",
            "body{background-image:image-set('https://evil.example/a.png' 1x)}",
            "</style><script>alert(1)</script>",
            "a{width:expression(alert(1))}",
            "a{-moz-binding:url(x.xml#x)}",
            "body{background:url (https://evil.example/p.png)}",
            "\\40 import 'x.css';",
        ]
        for css in schlecht:
            with self.subTest(css=css):
                self.assertTrue(css_pruefen(css), css)
        gut = [
            ":root{--erp-primaer:#0b7a4b}",
            ".navbar-brand::after{content:\"\\2022\"}",
            "body{background:url(data:image/png;base64,iVBORw0KGgo=)}",
            "body{background:url('/static/pwa/icon-192.png')}",
        ]
        for css in gut:
            with self.subTest(css=css):
                self.assertEqual(css_pruefen(css), [])

    def test_speichern_und_ausliefern(self):
        r = self._speichern(":root{--erp-primaer:#0b7a4b}")
        self.assertRedirects(r, reverse("core:oberflaeche"))
        seite = self.client.get(reverse("core:dashboard"))
        self.assertContains(seite, 'id="eigenes-css"')
        datei = self.client.get(reverse("core:eigenes_css") + "?v=1")
        self.assertEqual(datei["Content-Type"], "text/css; charset=utf-8")
        self.assertEqual(datei["X-Content-Type-Options"], "nosniff")
        self.assertIn(b"--erp-primaer:#0b7a4b", datei.content)
        # Verwaltungsseite selbst lädt das eigene CSS nie
        self.assertNotContains(self.client.get(reverse("core:oberflaeche")), 'id="eigenes-css"')

    def test_ungueltiges_css_wird_nicht_gespeichert(self):
        r = self._speichern("body{background:url(https://evil.example/p.png)}")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Nicht erlaubte Adresse")
        from apps.core.models import OberflaechenStil

        self.assertFalse(OberflaechenStil.objects.filter(css__contains="evil").exists())

    def test_nur_administrator_darf_aendern(self):
        r = self._speichern(":root{--erp-primaer:red}", user=self.leser)
        self.assertEqual(r.status_code, 403)
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("core:oberflaeche")).status_code, 200)  # lesen erlaubt

    def test_notabschaltung_je_sitzung_und_per_befehl(self):
        self._speichern(":root{--erp-primaer:#0b7a4b}")
        r = self.client.get(reverse("core:dashboard") + "?ohne_eigenes_css=1")
        self.assertNotContains(r, 'id="eigenes-css"')
        self.assertNotContains(self.client.get(reverse("core:dashboard")), 'id="eigenes-css"')
        self.client.get(reverse("core:dashboard") + "?ohne_eigenes_css=0")
        self.assertContains(self.client.get(reverse("core:dashboard")), 'id="eigenes-css"')
        call_command("erp_eigenes_css", "--aus", stdout=__import__("io").StringIO())
        self.assertNotContains(self.client.get(reverse("core:dashboard")), 'id="eigenes-css"')

    def test_funktion_per_einstellung_abschaltbar(self):
        self._speichern(":root{--erp-primaer:#0b7a4b}")
        with self.settings(ERP_EIGENES_CSS=False):
            self.assertNotContains(self.client.get(reverse("core:dashboard")), 'id="eigenes-css"')
            self.assertNotIn(b"0b7a4b", self.client.get(reverse("core:eigenes_css")).content)


class EinmalTokenTests(TestCase):
    """Punkt 6: serverseitiger Schutz vor Mehrfachabsendung (Einmal-Token), zentral per Middleware."""

    TOKEN = "3f2b8c1e-0a4d-4e8f-9b7a-1c2d3e4f5a6b"

    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.admin = User.objects.create_superuser("einmaladmin", password="x")

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse("core:oberflaeche")

    def _post(self, css, token=None, **extra):
        daten = {"css": css, "aktiv": "on"}
        if token:
            daten["_erp_einmal"] = token
        return self.client.post(self.url, daten, **extra)

    def test_doppelte_absendung_wird_nicht_erneut_ausgefuehrt(self):
        from apps.core.models import AuditLog, EinmalToken, OberflaechenStil

        r1 = self._post("body{color:red}", self.TOKEN)
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r1.cookies["erp_einmal_fertig"].value, self.TOKEN)
        anzahl_log = AuditLog.objects.count()
        # zweite Absendung mit demselben Token, aber anderem Inhalt: darf NICHT gespeichert werden
        r2 = self._post("body{color:blue}", self.TOKEN)
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(r2["Location"], r1["Location"])
        self.assertIn("red", OberflaechenStil.laden().css)
        self.assertEqual(AuditLog.objects.count(), anzahl_log)
        meldungen = [str(m) for m in r2.wsgi_request._messages]
        self.assertTrue(any("bereits ausgeführt" in m for m in meldungen))
        self.assertEqual(EinmalToken.objects.get(token=self.TOKEN).status, EinmalToken.Status.FERTIG)

    def test_ohne_token_unveraendert(self):
        from apps.core.models import EinmalToken, OberflaechenStil

        self._post("body{color:red}")
        self._post("body{color:blue}")
        self.assertIn("blue", OberflaechenStil.laden().css)
        self.assertFalse(EinmalToken.objects.exists())

    def test_ungueltiges_token_wird_ignoriert(self):
        from apps.core.models import EinmalToken

        r = self._post("body{color:red}", "kurz")
        self.assertEqual(r.status_code, 302)
        self._post("body{color:red}", "<script>alert(1)</script>xxxxxxxxxxxx")
        self.assertFalse(EinmalToken.objects.exists())

    def test_validierungsfehler_erlaubt_erneutes_absenden(self):
        from apps.core.models import EinmalToken, OberflaechenStil

        r1 = self._post("@import 'x.css';", self.TOKEN)
        self.assertEqual(r1.status_code, 200)
        # sofortiges Doppel: identische Antwort aus dem Zwischenspeicher
        r2 = self._post("@import 'x.css';", self.TOKEN)
        self.assertEqual(r2["X-ERP-Wiederholt"], "1")
        self.assertEqual(r2.content, r1.content)
        # nach Ablauf der kurzen Sperre ist das Token wieder frei – korrigiertes Formular wird gespeichert
        EinmalToken.objects.filter(token=self.TOKEN).update(gueltig_bis=timezone.now() - timedelta(seconds=1))
        r3 = self._post("body{color:green}", self.TOKEN)
        self.assertEqual(r3.status_code, 302)
        self.assertIn("green", OberflaechenStil.laden().css)

    def test_fetch_kopfzeile_und_json_antwort_bei_laufendem_request(self):
        from apps.core.models import EinmalToken, OberflaechenStil

        EinmalToken.objects.create(token=self.TOKEN, benutzer=self.admin, pfad=self.url,
                                   gueltig_bis=timezone.now() + timedelta(hours=1))
        with self.settings(ERP_EINMAL_WARTEN=0):
            r = self.client.post(self.url, {"css": "body{color:red}", "aktiv": "on"},
                                 HTTP_X_ERP_EINMAL=self.TOKEN, HTTP_ACCEPT="application/json")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["doppelt"])
        self.assertNotIn("red", OberflaechenStil.laden().css)

    def test_verwaistes_token_wird_neu_belegt(self):
        from apps.core.models import EinmalToken, OberflaechenStil

        t = EinmalToken.objects.create(token=self.TOKEN, benutzer=self.admin, pfad=self.url,
                                       gueltig_bis=timezone.now() + timedelta(hours=1))
        EinmalToken.objects.filter(pk=t.pk).update(angelegt=timezone.now() - timedelta(hours=1))
        r = self._post("body{color:red}", self.TOKEN)
        self.assertEqual(r.status_code, 302)
        self.assertIn("red", OberflaechenStil.laden().css)

    def test_fremdes_token_blockiert_nicht(self):
        from apps.core.models import EinmalToken, OberflaechenStil

        anderer = User.objects.create_superuser("einmalanderer", password="x")
        EinmalToken.objects.create(token=self.TOKEN, benutzer=anderer, pfad=self.url,
                                   gueltig_bis=timezone.now() + timedelta(hours=1))
        r = self._post("body{color:red}", self.TOKEN)
        self.assertEqual(r.status_code, 302)
        self.assertIn("red", OberflaechenStil.laden().css)

    def test_ausnahmen_und_abschaltung(self):
        from apps.core.models import EinmalToken

        with self.settings(ERP_EINMAL_AUSNAHMEN=("/verwaltung/",)):
            self._post("body{color:red}", self.TOKEN)
        with self.settings(ERP_EINMAL_AKTIV=False):
            self._post("body{color:red}", self.TOKEN)
        self.assertFalse(EinmalToken.objects.exists())
        # anonyme Requests (Anmeldung) werden nie geprüft
        self.client.logout()
        self.client.post(reverse("login"), {"username": "x", "password": "y", "_erp_einmal": self.TOKEN})
        self.assertFalse(EinmalToken.objects.exists())

    def test_serverfehler_und_downloads(self):
        from django.http import HttpResponse

        from apps.core.einmal import EinmalTokenMiddleware
        from apps.core.models import EinmalToken

        mw = EinmalTokenMiddleware(lambda r: None)
        req = RequestFactory().post("/x/")
        # Serverfehler: Token wird freigegeben
        EinmalToken.objects.create(token=self.TOKEN, benutzer=self.admin, pfad="/x/",
                                   gueltig_bis=timezone.now() + timedelta(hours=1))
        mw._abschliessen(req, self.TOKEN, HttpResponse(status=500))
        self.assertFalse(EinmalToken.objects.exists())
        # Download: Inhalt wird nicht in der Datenbank abgelegt, nur kurz gesperrt
        EinmalToken.objects.create(token=self.TOKEN, benutzer=self.admin, pfad="/x/",
                                   gueltig_bis=timezone.now() + timedelta(hours=1))
        pdf = HttpResponse(b"%PDF-1.4", content_type="application/pdf")
        pdf["Content-Disposition"] = 'attachment; filename="a.pdf"'
        mw._abschliessen(req, self.TOKEN, pdf)
        t = EinmalToken.objects.get()
        self.assertIsNone(t.inhalt)
        self.assertLess(t.gueltig_bis, timezone.now() + timedelta(seconds=60))

    def test_basisvorlage_bindet_formularschutz_ein(self):
        r = self.client.get(reverse("core:dashboard"))
        self.assertContains(r, "js/erp-formulare.js")
        r = self.client.get(reverse("produktion:terminal"))
        self.assertContains(r, "data-erp-wiederholbar")


class BrowserSchnittstellenTests(TestCase):
    """Punkt 4: Zwischenablage, Druck/Teilen, Desktop-Hinweise (opt-in), Wake Lock/Vollbild am Hallenmonitor."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = User.objects.get(username="admin")

    def test_kopieren_tag_maskiert_und_entfernt_leerzeichen_bei_iban(self):
        from apps.core.templatetags.erp import browser_aktionen, kopieren
        html = kopieren("DE89 3704 0044 0532 0130 00", "IBAN", True)
        self.assertIn('data-erp-kopieren="DE89370400440532013000"', html)
        self.assertIn('data-erp-kopieren-name="IBAN"', html)
        self.assertIn('type="button"', html)
        self.assertEqual(kopieren("", "IBAN"), "")
        self.assertEqual(kopieren(None), "")
        boese = kopieren('"><script>alert(1)</script>', "Nr")
        self.assertNotIn("<script>", boese)
        self.assertIn("&lt;script&gt;", boese)
        self.assertIn("data-erp-drucken", browser_aktionen("A-1"))
        self.assertIn("hidden", browser_aktionen("A-1"))  # Teilen nur sichtbar, wenn das Gerät es kann

    def test_skript_auf_allen_seiten_eingebunden(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("core:dashboard"))
        self.assertContains(r, "js/erp-browser.js")

    def test_belegnummern_mit_kopierknopf(self):
        from apps.produktion.models import Fertigungsauftrag
        from apps.vertrieb.models import Auftrag
        self.client.force_login(self.admin)
        a = Auftrag.objects.first()
        if a:
            r = self.client.get(reverse("vertrieb:auftrag", args=[a.pk]))
            self.assertContains(r, f'data-erp-kopieren="{a.nummer}"')
            self.assertContains(r, "data-erp-drucken")
        fa = Fertigungsauftrag.objects.first()
        if fa:
            r = self.client.get(reverse("produktion:detail", args=[fa.pk]))
            self.assertContains(r, f'data-erp-kopieren="{fa.nummer}"')
        self.assertTrue(a or fa, "Demodaten ohne Aufträge – Test wäre wirkungslos")

    def test_iban_mit_kopierknopf_auf_bankseite(self):
        from apps.fibu.models import Bankkonto
        b = Bankkonto.objects.exclude(iban="").first()
        if not b:
            self.skipTest("Demodaten ohne Bankkonto mit IBAN")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("fibu:bank"))
        self.assertContains(r, 'data-erp-kopieren="%s"' % "".join(b.iban.split()))

    def test_desktop_hinweise_nur_als_opt_in_knopf(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("benachrichtigungen:index"))
        self.assertContains(r, "data-erp-hinweise")
        self.assertContains(r, 'aria-pressed="false"')
        self.assertNotContains(r, "{#")  # mehrzeilige {# #}-Kommentare würden als Text erscheinen
