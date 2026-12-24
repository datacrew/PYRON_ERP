"""Tests der UI-Modernisierung: Navigation nach Fachbereichen (Punkt 1)."""
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import RequestFactory, TestCase
from django.urls import reverse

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
