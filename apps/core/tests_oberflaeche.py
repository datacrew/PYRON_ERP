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
