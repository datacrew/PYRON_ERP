"""Tests für Benutzergruppen & Berechtigungsprofile (Feature 5):
Vererbung/Addition, Modulausschluss, Standardprofile, Verwaltungsoberfläche, Navigation und Datenmigration."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from apps.core.models import GruppenProfil, Modul, Rolle
from apps.core.permissions import hat_recht, rechte_fuer
from apps.core.profile import PROFILE, profile_anlegen
from apps.core.rechte import modulrechte_setzen, modulrechte_von, permissions_sicherstellen

User = get_user_model()
PFLICHTPROFILE = ["Sachbearbeiter Einkauf", "Lagerist", "Produktion", "Buchhaltung", "Vertrieb", "Leitung",
                  "Administrator"]


def frisch(user):
    """Benutzer neu laden (verwirft den Rechte-Cache am Objekt)."""
    return User.objects.get(pk=user.pk)


class VererbungTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.a = Rolle.objects.create(name="Test A")
        cls.b = Rolle.objects.create(name="Test B")
        modulrechte_setzen(cls.a, {"einkauf": ["lesen", "anlegen"], "lager": ["lesen"]})
        modulrechte_setzen(cls.b, {"einkauf": ["freigeben"], "fibu": ["lesen"]})
        cls.u = User.objects.create_user("mehrfach", password="x")

    def test_ohne_gruppe_keine_rechte(self):
        self.assertEqual(rechte_fuer(self.u), {})

    def test_rechte_einer_gruppe_werden_vererbt(self):
        self.u.groups.add(self.a)
        u = frisch(self.u)
        self.assertTrue(hat_recht(u, "einkauf", "anlegen"))
        self.assertFalse(hat_recht(u, "einkauf", "freigeben"))
        self.assertFalse(hat_recht(u, "fibu", "lesen"))

    def test_rechte_mehrerer_gruppen_addieren_sich(self):
        self.u.groups.add(self.a, self.b)
        r = rechte_fuer(frisch(self.u))
        self.assertEqual(r["einkauf"], {"lesen", "anlegen", "freigeben"})
        self.assertEqual(r["lager"], {"lesen"})
        self.assertEqual(r["fibu"], {"lesen"})

    def test_direktrechte_ergaenzen_gruppenrechte(self):
        self.u.groups.add(self.a)
        modulrechte_setzen(self.u, {"einkauf": ["loeschen"], "versand": ["lesen"]})
        r = rechte_fuer(frisch(self.u))
        self.assertEqual(r["einkauf"], {"lesen", "anlegen", "loeschen"})
        self.assertEqual(r["versand"], {"lesen"})
        # Direktrechte bleiben getrennt von den Gruppenrechten gespeichert
        self.assertEqual(modulrechte_von(self.u), {"einkauf": {"loeschen"}, "versand": {"lesen"}})

    def test_austritt_entzieht_nur_die_gruppenrechte(self):
        self.u.groups.add(self.a, self.b)
        self.u.groups.remove(self.b)
        r = rechte_fuer(frisch(self.u))
        self.assertNotIn("fibu", r)
        self.assertEqual(r["einkauf"], {"lesen", "anlegen"})

    def test_aenderung_an_gruppe_wirkt_auf_alle_mitglieder(self):
        zweiter = User.objects.create_user("zweiter", password="x")
        self.a.user_set.add(self.u, zweiter)
        modulrechte_setzen(self.a, {"einkauf": ["lesen"]})
        for u in (self.u, zweiter):
            self.assertEqual(rechte_fuer(frisch(u)), {"einkauf": {"lesen"}})

    def test_django_has_perm_ist_konsistent(self):
        self.u.groups.add(self.b)
        self.assertTrue(frisch(self.u).has_perm("core.modul_einkauf_freigeben"))
        self.assertFalse(frisch(self.u).has_perm("core.modul_einkauf_lesen"))

    def test_modulsetzen_laesst_fremde_permissions_unberuehrt(self):
        fremd = Permission.objects.get(codename="view_auditlog")
        self.a.permissions.add(fremd)
        modulrechte_setzen(self.a, {"lager": ["lesen"]})
        self.assertTrue(self.a.permissions.filter(pk=fremd.pk).exists())
        self.assertEqual(modulrechte_von(self.a), {"lager": {"lesen"}})


class ModulausschlussTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.lagerist = User.objects.create_user("lagerist1", password="x")
        Rolle.objects.get(name="Lagerist").benutzer.add(cls.lagerist)

    def test_modul_ohne_recht_ist_gesperrt(self):
        self.assertFalse(hat_recht(self.lagerist, "fibu", "lesen"))
        self.client.force_login(self.lagerist)
        self.assertEqual(self.client.get(reverse("fibu:index")).status_code, 403)
        self.assertEqual(self.client.get(reverse("core:rollen_liste")).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/buchungen/").status_code, 403)

    def test_inaktives_modul_trotz_gruppenrecht_gesperrt(self):
        Modul.objects.filter(code="lager").update(aktiv=False)
        u = frisch(self.lagerist)
        self.assertFalse(hat_recht(u, "lager", "lesen"))
        self.assertNotIn("lager", rechte_fuer(u))

    def test_navigation_zeigt_nur_berechtigte_module(self):
        self.client.force_login(self.lagerist)
        codes = {m.code for m in self.client.get(reverse("core:dashboard")).context["erp_module"]}
        self.assertIn("lager", codes)
        self.assertIn("wareneingang", codes)
        self.assertNotIn("fibu", codes)
        self.assertNotIn("verwaltung", codes)
        self.assertNotIn("akkord", codes)

    def test_navigation_beruecksichtigt_direktrechte(self):
        modulrechte_setzen(self.lagerist, {"fibu": ["lesen"]})
        self.client.force_login(self.lagerist)
        antwort = self.client.get(reverse("core:dashboard"))
        self.assertIn("fibu", {m.code for m in antwort.context["erp_module"]})
        self.assertContains(antwort, reverse("fibu:index"))

    def test_nur_anlegen_ohne_lesen_zeigt_modul_nicht_im_menue(self):
        u = User.objects.create_user("nurlegen", password="x")
        modulrechte_setzen(u, {"versand": ["anlegen"]})
        self.client.force_login(u)
        codes = {m.code for m in self.client.get(reverse("core:dashboard")).context["erp_module"]}
        self.assertNotIn("versand", codes)


class StandardprofilTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)

    def test_pflichtprofile_vorhanden_und_markiert(self):
        for name in PFLICHTPROFILE:
            g = Rolle.objects.get(name=name)
            self.assertTrue(g.erp_profil.standard, name)
            self.assertTrue(g.beschreibung, name)

    def test_profilrechte_sinnvoll(self):
        def r(name):
            u = User.objects.create_user(f"p-{name}", password="x")
            Rolle.objects.get(name=name).benutzer.add(u)
            return rechte_fuer(u)

        admin = r("Administrator")
        self.assertEqual(set(admin), set(Modul.objects.values_list("code", flat=True)))
        leitung = r("Leitung")
        self.assertIn("freigeben", leitung["einkauf"])
        self.assertIn("lesen", leitung["akkord"])
        self.assertNotIn("anlegen", leitung["fibu"])
        einkauf = r("Sachbearbeiter Einkauf")
        self.assertNotIn("fibu", einkauf)
        self.assertNotIn("verwaltung", einkauf)
        buha = r("Buchhaltung")
        self.assertEqual(buha["fibu_sepa"], {"lesen", "anlegen", "aendern", "freigeben", "loeschen"})
        self.assertNotIn("vertrieb", buha)

    def test_erneuter_lauf_ist_idempotent(self):
        vorher = {g.name: modulrechte_von(g) for g in Rolle.objects.all()}
        call_command("erp_profile", verbosity=0)
        call_command("erp_grunddaten", verbosity=0)
        nachher = {g.name: modulrechte_von(g) for g in Rolle.objects.all()}
        self.assertEqual(vorher, nachher)
        self.assertEqual(Rolle.objects.filter(name__in=PROFILE).count(), len(PROFILE))

    def test_entzogene_rechte_kommen_nicht_zurueck_reset_stellt_her(self):
        g = Rolle.objects.get(name="Vertrieb")
        modulrechte_setzen(g, {"vertrieb": ["lesen"]})
        profile_anlegen()
        self.assertEqual(modulrechte_von(g), {"vertrieb": {"lesen"}})
        call_command("erp_profile", "--zuruecksetzen", verbosity=0)
        self.assertIn("edi", modulrechte_von(g))

    def test_neues_modul_wird_ergaenzt(self):
        g = Rolle.objects.get(name="Administrator")
        GruppenProfil.objects.filter(gruppe=g).update(bekannte_module=["verwaltung"])
        modulrechte_setzen(g, {"verwaltung": ["lesen"]})
        profile_anlegen()
        self.assertEqual(modulrechte_von(g)["einkauf"], {"lesen", "anlegen", "aendern", "freigeben", "loeschen"})
        self.assertEqual(modulrechte_von(g)["verwaltung"], {"lesen"})  # bekanntes Modul bleibt wie angepasst

    def test_permissions_je_modul(self):
        permissions_sicherstellen()
        self.assertEqual(Permission.objects.filter(codename__startswith="modul_", content_type__model="modul").count(),
                         Modul.objects.count() * 5)


class VerwaltungsoberflaecheTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.admin = User.objects.create_user("verw", password="x")
        Rolle.objects.get(name="Administrator").benutzer.add(cls.admin)
        cls.leitung = User.objects.create_user("chefin", password="x")
        Rolle.objects.get(name="Leitung").benutzer.add(cls.leitung)
        cls.ziel = User.objects.create_user("ziel", password="x")

    def test_seiten_laden(self):
        self.client.force_login(self.admin)
        for url in [reverse("core:rollen_liste"), reverse("core:rolle_neu"),
                    reverse("core:rolle_bearbeiten", args=[Rolle.objects.get(name="Vertrieb").pk]),
                    reverse("core:rolle_neu") + f"?vorlage={Rolle.objects.get(name='Vertrieb').pk}",
                    reverse("core:benutzer_liste"), reverse("core:benutzer_neu"),
                    reverse("core:benutzer_bearbeiten", args=[self.ziel.pk])]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_benutzer_mehreren_gruppen_zuordnen_und_direktrecht(self):
        self.client.force_login(self.admin)
        einkauf = Rolle.objects.get(name="Sachbearbeiter Einkauf")
        lager = Rolle.objects.get(name="Lagerist")
        antwort = self.client.post(reverse("core:benutzer_bearbeiten", args=[self.ziel.pk]), {
            "username": "ziel", "is_active": "on", "gruppen": [einkauf.pk, lager.pk], "d_fibu_lesen": "on"})
        self.assertEqual(antwort.status_code, 302)
        u = frisch(self.ziel)
        self.assertEqual(set(u.groups.values_list("name", flat=True)), {"Sachbearbeiter Einkauf", "Lagerist"})
        r = rechte_fuer(u)
        self.assertEqual(r["einkauf"], {"lesen", "anlegen", "aendern", "freigeben", "loeschen"})
        self.assertIn("loeschen", r["lager"])
        self.assertEqual(r["fibu"], {"lesen"})
        seite = self.client.get(reverse("core:benutzer_bearbeiten", args=[u.pk]))
        self.assertContains(seite, "Wirksame Rechte")
        self.assertContains(seite, 'name="d_fibu_lesen" checked')

    def test_gruppe_anlegen_mit_rechten_und_mitgliedern(self):
        self.client.force_login(self.admin)
        antwort = self.client.post(reverse("core:rolle_neu"), {
            "name": "Qualitätssicherung", "beschreibung": "QS im Wareneingang",
            "r_wareneingang_lesen": "on", "r_wareneingang_freigeben": "on", "benutzer": [self.ziel.pk]})
        self.assertEqual(antwort.status_code, 302)
        g = Rolle.objects.get(name="Qualitätssicherung")
        self.assertEqual(g.beschreibung, "QS im Wareneingang")
        self.assertFalse(g.erp_profil.standard)
        self.assertEqual(modulrechte_von(g), {"wareneingang": {"lesen", "freigeben"}})
        self.assertTrue(hat_recht(frisch(self.ziel), "wareneingang", "freigeben"))

    def test_doppelter_gruppenname_wird_abgelehnt(self):
        self.client.force_login(self.admin)
        antwort = self.client.post(reverse("core:rolle_neu"), {"name": "Vertrieb"})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(Group.objects.filter(name="Vertrieb").count(), 1)

    def test_gruppe_loeschen_entzieht_rechte(self):
        g = Rolle.objects.create(name="Temporär")
        modulrechte_setzen(g, {"fibu": ["lesen"]})
        g.user_set.add(self.ziel)
        self.client.force_login(self.admin)
        self.client.post(reverse("core:rolle_loeschen", args=[g.pk]))
        self.assertFalse(Group.objects.filter(name="Temporär").exists())
        self.assertFalse(hat_recht(frisch(self.ziel), "fibu", "lesen"))

    def test_nur_leserecht_auf_verwaltung_darf_nicht_aendern(self):
        self.client.force_login(self.leitung)
        self.assertEqual(self.client.get(reverse("core:rollen_liste")).status_code, 200)
        self.assertEqual(self.client.get(reverse("core:rolle_neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("core:benutzer_bearbeiten", args=[self.ziel.pk]),
                                          {"username": "ziel", "is_superuser": "on"}).status_code, 403)
        self.assertFalse(frisch(self.ziel).is_superuser)

    def test_ohne_verwaltungsrecht_kein_zugriff(self):
        self.client.force_login(self.ziel)
        for url in [reverse("core:rollen_liste"), reverse("core:benutzer_liste"), reverse("core:rolle_neu")]:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_zuordnung_im_audit_log(self):
        from apps.core.models import AuditLog

        self.client.force_login(self.admin)
        self.client.post(reverse("core:benutzer_bearbeiten", args=[self.ziel.pk]), {
            "username": "ziel", "is_active": "on", "gruppen": [Rolle.objects.get(name="Vertrieb").pk]})
        self.assertTrue(AuditLog.objects.filter(aktion="zuordnung", objekt_text="ziel").exists())


class DatenmigrationTests(TransactionTestCase):
    """Rollen/Rechte-Matrix (core 0002) → Gruppen/Permissions (core 0004): niemand verliert oder gewinnt Rechte."""

    vorher = [("core", "0002_mandant_glaeubiger_id")]
    nachher = [("core", "0004_rolle_als_gruppe")]

    def _migrieren(self, ziel):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(ziel)
        return executor.loader.project_state(ziel).apps

    def tearDown(self):
        self._migrieren(executor_ziel_neueste())

    def test_rechte_werden_verlustfrei_uebernommen(self):
        alt = self._migrieren(self.vorher)
        AltUser = alt.get_model("auth", "User")
        Modul_ = alt.get_model("core", "Modul")
        Rolle_ = alt.get_model("core", "Rolle")
        Recht_ = alt.get_model("core", "Recht")
        Group_ = alt.get_model("auth", "Group")
        m = {c: Modul_.objects.get_or_create(code=c, defaults={"name": c})[0] for c in ("einkauf", "lager", "fibu")}

        einkauf = Rolle_.objects.create(name="Einkauf", beschreibung="Alt-Einkauf")
        lager = Rolle_.objects.create(name="Lager")
        eigene = Rolle_.objects.create(name="Controlling")
        kollision = Rolle_.objects.create(name="Bestehend")
        Recht_.objects.create(rolle=einkauf, modul=m["einkauf"], lesen=True, anlegen=True)
        Recht_.objects.create(rolle=einkauf, modul=m["fibu"])  # Zeile ohne Haken = bewusst entzogen
        Recht_.objects.create(rolle=lager, modul=m["lager"], lesen=True, loeschen=True)
        Recht_.objects.create(rolle=lager, modul=m["einkauf"], lesen=True, freigeben=True)
        Recht_.objects.create(rolle=eigene, modul=m["fibu"], lesen=True)
        Recht_.objects.create(rolle=kollision, modul=m["fibu"], aendern=True)
        # Bereits vorhandene Django-Gruppe gleichen Namens mit eigenem Mitglied
        fremd = AltUser.objects.create(username="fremd")
        Group_.objects.create(name="Bestehend").user_set.add(fremd)

        u1 = AltUser.objects.create(username="u1")
        u2 = AltUser.objects.create(username="u2")
        u3 = AltUser.objects.create(username="u3")
        einkauf.benutzer.add(u1, u2)
        lager.benutzer.add(u2)
        eigene.benutzer.add(u3)
        kollision.benutzer.add(u3)
        erwartet = {
            "u1": {"einkauf": {"lesen", "anlegen"}},
            "u2": {"einkauf": {"lesen", "anlegen", "freigeben"}, "lager": {"lesen", "loeschen"}},
            "u3": {"fibu": {"lesen", "aendern"}},
            "fremd": {},
        }

        self._migrieren(self.nachher)
        Modul.objects.filter(code__in=["einkauf", "lager", "fibu"]).update(aktiv=True)
        for name, rechte in erwartet.items():
            self.assertEqual(rechte_fuer(User.objects.get(username=name)), rechte, name)
        # Umbenennung der Standardrollen, Beschreibung und „bewusst entzogen" bleiben erhalten
        g = Rolle.objects.get(name="Sachbearbeiter Einkauf")
        self.assertEqual(g.beschreibung, "Alt-Einkauf")
        self.assertIn("fibu", g.erp_profil.bekannte_module)
        self.assertTrue(Rolle.objects.filter(name="Lagerist").exists())
        self.assertFalse(Rolle.objects.get(name="Controlling").erp_profil.standard)
        # Namenskollision: Rolle wird zur eigenen Gruppe, fremde Gruppe bleibt rechtefrei
        self.assertTrue(Group.objects.filter(name="Bestehend (ERP)").exists())
        self.assertEqual(modulrechte_von(Group.objects.get(name="Bestehend")), {})


def executor_ziel_neueste():
    executor = MigrationExecutor(connection)
    return executor.loader.graph.leaf_nodes()
