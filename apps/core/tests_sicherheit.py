"""Tests Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 E10)."""
import base64
from datetime import timedelta

import pyotp
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, InternalError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core import sicherheit as s
from apps.core.models_sicherheit import (Benutzersicherheit, PasswortHistorie, Sicherheitsprotokoll,
                                         Wiederherstellungscode, ZweiFaktorGeraet)

User = get_user_model()
PW = "Werkbank#Sicher2026"
E = Sicherheitsprotokoll.Ereignis


def code_fuer(klartext, versatz=0):
    t = pyotp.TOTP(klartext)
    return t.generate_otp(t.timecode(timezone.now()) + versatz)


class Basis(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("mmuster", password=PW, first_name="Max")

    def zwei_faktor_einrichten(self, user=None):
        user = user or self.user
        g, klartext = s.geraet_anlegen(user, "Diensthandy")
        self.assertTrue(s.geraet_bestaetigen(g, code_fuer(klartext, -1)))
        return g, klartext

    def anmelden(self, benutzer="mmuster", passwort=PW, **extra):
        return self.client.post(reverse("login"), {"username": benutzer, "password": passwort, **extra})

    def ereignisse(self, user=None):
        return list(Sicherheitsprotokoll.objects.filter(benutzer=user or self.user).order_by("pk")
                    .values_list("ereignis", flat=True))


class RichtlinieUndVerschluesselungTests(Basis):
    def test_startwerte_und_cache(self):
        r = s.richtlinie()
        self.assertEqual((r.passwort_min_laenge, r.passwort_zeichenklassen, r.passwort_historie, r.sperre_fehlversuche,
                          r.sperre_minuten, r.zwei_faktor_frist_tage), (12, 3, 5, 5, 15, 14))
        obj = s.richtlinie_objekt()
        obj.passwort_min_laenge = 16
        obj.save()
        self.assertEqual(s.richtlinie().passwort_min_laenge, 16, "Speichern leert den Cache")

    def test_pflichtgruppen_bei_neuinstallation(self):
        """migrate legt die Richtlinie vor den Profilen an – erp_grunddaten ordnet die Pflichtgruppen nach."""
        from apps.core.profile import profile_anlegen

        obj = s.richtlinie_objekt()
        profile_anlegen()
        s.pflichtgruppen_ergaenzen()
        self.assertEqual(set(obj.zwei_faktor_gruppen.values_list("name", flat=True)),
                         {"Administrator", "Buchhaltung", "Leitung"})
        self.assertTrue(s.zwei_faktor_pflicht(User.objects.create_superuser("root1", "r@x.de", PW)))
        obj.zwei_faktor_gruppen.clear()
        obj.geaendert_von = self.user
        obj.save()
        s.pflichtgruppen_ergaenzen()
        self.assertFalse(obj.zwei_faktor_gruppen.exists(), "bewusst geleerte Pflichtgruppen bleiben leer")

    def test_neuer_benutzer_startet_historie(self):
        self.assertEqual(PasswortHistorie.objects.filter(benutzer=self.user).count(), 1)
        self.assertIsNotNone(Benutzersicherheit.objects.get(benutzer=self.user).passwort_geaendert_am)
        ohne = User.objects.create_user("ohnepw")
        self.assertFalse(PasswortHistorie.objects.filter(benutzer=ohne).exists())

    def test_geheimnis_nur_verschluesselt(self):
        g, klartext = s.geraet_anlegen(self.user)
        roh = ZweiFaktorGeraet.objects.filter(pk=g.pk).values_list("geheimnis", flat=True).get()
        self.assertTrue(roh.startswith("zf1:"))
        self.assertNotIn(klartext, roh)
        self.assertEqual(s.geheimnis_entschluesseln(roh), klartext)
        with override_settings(ERP_2FA_SCHLUESSEL="anderer-schluessel"):
            self.assertEqual(s.geheimnis_entschluesseln(roh), "", "falscher Schlüssel → kein Klartext")
        with override_settings(ERP_2FA_SCHLUESSEL="neu," + "x"):
            self.assertEqual(s.geheimnis_entschluesseln(s.geheimnis_verschluesseln("ABC")), "ABC")

    def test_schluesselwechsel(self):
        g, klartext = self.zwei_faktor_einrichten()
        alt = settings.SECRET_KEY
        with override_settings(ERP_2FA_SCHLUESSEL=f"neuer-schluessel,{alt}"):
            self.assertEqual(s.geheimnisse_neu_verschluesseln(), (1, 0))
        g.refresh_from_db()
        self.assertEqual(s.geheimnis_entschluesseln(g.geheimnis), "", "alter Schlüssel allein genügt nicht mehr")
        with override_settings(ERP_2FA_SCHLUESSEL="neuer-schluessel"):
            self.assertEqual(s.geheimnis_entschluesseln(g.geheimnis), klartext)

    def test_totp_einmalig_und_zeitfenster(self):
        g, klartext = self.zwei_faktor_einrichten()
        code = code_fuer(klartext)
        self.assertEqual(s.totp_pruefen(self.user, code), g)
        self.assertIsNone(s.totp_pruefen(self.user, code), "derselbe Code darf nicht zweimal gelten")
        self.assertIsNone(s.totp_pruefen(self.user, code_fuer(klartext, 5)), "außerhalb ±1 Zeitschritt")
        self.assertIsNone(s.totp_pruefen(self.user, "abc"))

    def test_wiederherstellungscodes_gehasht_und_einmalig(self):
        codes = s.codes_erzeugen(self.user)
        self.assertEqual(len(codes), 10)
        self.assertRegex(codes[0], r"^[a-z2-9]{4}-[a-z2-9]{4}$")
        hashes = list(Wiederherstellungscode.objects.values_list("code_hash", flat=True))
        self.assertFalse(any(c.replace("-", "") in h for c in codes for h in hashes))
        self.assertTrue(s.code_einloesen(self.user, codes[3].upper().replace("-", " ")))
        self.assertFalse(s.code_einloesen(self.user, codes[3]))
        self.assertEqual(s.codes_offen(self.user), 9)
        neu = s.codes_erzeugen(self.user)
        self.assertFalse(s.code_einloesen(self.user, codes[4]), "alte Codes werden ungültig")
        self.assertTrue(s.code_einloesen(self.user, neu[0]))


class PasswortrichtlinieTests(Basis):
    def pruefen(self, pw, user=None):
        try:
            validate_password(pw, user)
            return []
        except ValidationError as e:
            return [f.code for f in e.error_list]

    def test_laenge_und_zeichenklassen(self):
        self.assertIn("password_too_short", self.pruefen("Kurz#1"))
        self.assertIn("password_zeichenklassen", self.pruefen("nurkleinbuchstabenlang"))
        self.assertEqual(self.pruefen("Werkbank#Sicher2026"), [])
        obj = s.richtlinie_objekt()
        obj.passwort_min_laenge, obj.passwort_zeichenklassen = 20, 4
        obj.save()
        self.assertIn("password_too_short", self.pruefen("Werkbank#Sicher2026"))
        self.assertIn("password_zeichenklassen", self.pruefen("Werkbanksicherheit2026x"))

    def test_historie(self):
        self.assertIn("password_historie", self.pruefen(PW, self.user), "aktuelles Passwort ist gesperrt")
        for i in range(1, 4):
            self.user.set_password(f"Neues#Passwort{i}x")
            self.user.save()
        self.assertEqual(PasswortHistorie.objects.filter(benutzer=self.user).count(), 4)
        self.assertIn("password_historie", self.pruefen("Neues#Passwort1x", self.user))
        self.assertIn("password_historie", self.pruefen(PW, self.user))
        self.assertEqual(self.pruefen("Ganz#Anderes2026", self.user), [])
        obj = s.richtlinie_objekt()
        obj.passwort_historie = 2
        obj.save()
        self.user.set_password("Noch#Eines2026x")
        self.user.save()
        self.assertEqual(PasswortHistorie.objects.filter(benutzer=self.user).count(), 2, "nur die letzten N")
        self.assertEqual(self.pruefen(PW, self.user), [], "ältere Passwörter fallen aus der Historie")

    def test_ablauf_erzwingt_wechsel(self):
        obj = s.richtlinie_objekt()
        obj.passwort_max_alter_tage = 90
        obj.save()
        Benutzersicherheit.objects.filter(benutzer=self.user).update(
            passwort_geaendert_am=timezone.now() - timedelta(days=91))
        antwort = self.anmelden()
        self.assertRedirects(antwort, reverse("core:passwort_aendern"))
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302, "andere Seiten gesperrt")
        self.assertEqual(self.client.get("/api/v1/sicherheit/mein-status/").status_code, 403)
        antwort = self.client.post(reverse("core:passwort_aendern"), {
            "old_password": PW, "new_password1": PW, "new_password2": PW})
        self.assertEqual(antwort.status_code, 200, "gleiches Passwort wird abgelehnt (Historie)")
        antwort = self.client.post(reverse("core:passwort_aendern"), {
            "old_password": PW, "new_password1": "Frisches#Passwort26", "new_password2": "Frisches#Passwort26"})
        self.assertRedirects(antwort, reverse("core:dashboard"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)
        self.assertIn(E.PW_ABGELAUFEN, self.ereignisse())
        self.assertIn(E.PW_GEAENDERT, self.ereignisse())

    def test_ldap_benutzer_ohne_passwortregeln(self):
        from apps.core.models import LdapKonto

        self.user.set_unusable_password()
        self.user.save()
        LdapKonto.objects.create(benutzer=self.user, dn="CN=mmuster,DC=firma,DC=local")
        z = s.zustand(self.user)
        z.muss_passwort_aendern = True
        z.save()
        self.assertEqual(s.passwortwechsel_noetig(self.user), "")


class AnmeldungTests(Basis):
    def test_anmeldung_ohne_2fa(self):
        antwort = self.anmelden()
        self.assertRedirects(antwort, reverse("core:dashboard"), fetch_redirect_response=False)
        self.assertIn("_auth_user_id", self.client.session)
        self.assertEqual(self.ereignisse(), [E.ANMELDUNG])
        e = Sicherheitsprotokoll.objects.get(benutzer=self.user)
        self.assertEqual((e.anmeldeweg, e.ip), ("lokal", "127.0.0.1"))

    def test_anmeldung_mit_2fa(self):
        g, klartext = self.zwei_faktor_einrichten()
        antwort = self.anmelden(next="/verwaltung/")
        self.assertRedirects(antwort, reverse("login_zweiter_faktor"))
        self.assertNotIn("_auth_user_id", self.client.session, "vor dem zweiten Faktor nicht angemeldet")
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)
        antwort = self.client.post(reverse("login_zweiter_faktor"), {"code": "000000"})
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "ungültig")
        antwort = self.client.post(reverse("login_zweiter_faktor"), {"code": code_fuer(klartext)})
        self.assertRedirects(antwort, "/verwaltung/", fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.assertEqual(self.ereignisse()[-3:], [E.ZF_FEHLER, E.ZF_OK, E.ANMELDUNG])
        s.zustand(self.user).refresh_from_db()
        self.assertEqual(Benutzersicherheit.objects.get(benutzer=self.user).fehlversuche, 0)

    def test_wiederherstellungscode_bei_der_anmeldung(self):
        self.zwei_faktor_einrichten()
        codes = s.codes_erzeugen(self.user)
        self.anmelden()
        antwort = self.client.post(reverse("login_zweiter_faktor"), {"code": codes[0]})
        self.assertEqual(antwort.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)
        self.assertIn(E.CODE_BENUTZT, self.ereignisse())
        self.client.logout()
        self.anmelden()
        self.client.post(reverse("login_zweiter_faktor"), {"code": codes[0]})
        self.assertNotIn("_auth_user_id", self.client.session, "Code nur einmal verwendbar")

    def test_zweiter_schritt_laeuft_ab(self):
        _, klartext = self.zwei_faktor_einrichten()
        self.anmelden()
        sitzung = self.client.session
        sitzung[s.SITZUNG_AUSSTEHEND]["zeit"] -= s.AUSSTEHEND_SEKUNDEN + 1
        sitzung.save()
        antwort = self.client.post(reverse("login_zweiter_faktor"), {"code": code_fuer(klartext)})
        self.assertRedirects(antwort, reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sperre_nach_fehlversuchen(self):
        for _ in range(5):
            self.assertEqual(self.anmelden(passwort="falsch").status_code, 200)
        z = Benutzersicherheit.objects.get(benutzer=self.user)
        self.assertTrue(z.gesperrt)
        antwort = self.anmelden()
        self.assertEqual(antwort.status_code, 200, "auch das richtige Passwort wird während der Sperre abgelehnt")
        self.assertNotIn("_auth_user_id", self.client.session)
        ev = self.ereignisse()
        self.assertEqual(ev.count(E.FEHLVERSUCH), 5)
        self.assertIn(E.SPERRE, ev)
        self.assertEqual(ev[-1], E.BLOCKIERT)
        # Sperre läuft ab
        Benutzersicherheit.objects.filter(benutzer=self.user).update(gesperrt_bis=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.anmelden().status_code, 302)
        self.assertEqual(Benutzersicherheit.objects.get(benutzer=self.user).fehlversuche, 0)

    def test_falscher_zweiter_faktor_zaehlt_zur_sperre(self):
        self.zwei_faktor_einrichten()
        self.anmelden()
        for _ in range(4):
            self.client.post(reverse("login_zweiter_faktor"), {"code": "123456"})
        antwort = self.client.post(reverse("login_zweiter_faktor"), {"code": "123456"})
        self.assertRedirects(antwort, reverse("login"), fetch_redirect_response=False)
        self.assertTrue(Benutzersicherheit.objects.get(benutzer=self.user).gesperrt)

    def test_unbekannter_benutzer_wird_protokolliert(self):
        self.anmelden(benutzer="gibtsnicht", passwort="x")
        e = Sicherheitsprotokoll.objects.get(benutzername="gibtsnicht")
        self.assertEqual(e.ereignis, E.FEHLVERSUCH)
        self.assertNotIn("x", e.text.replace("unbekannter", ""))

    def test_offene_weiterleitung_verhindert(self):
        antwort = self.anmelden(next="https://boese.example/")
        self.assertRedirects(antwort, reverse("core:dashboard"), fetch_redirect_response=False)


class PflichtUndFristTests(Basis):
    def setUp(self):
        super().setUp()
        self.gruppe = Group.objects.create(name="Buchhaltung-Test")
        self.user.groups.add(self.gruppe)
        obj = s.richtlinie_objekt()
        obj.zwei_faktor_gruppen.set([self.gruppe])

    def test_pflicht_je_gruppe_und_superuser(self):
        self.assertTrue(s.zwei_faktor_pflicht(self.user))
        andere = User.objects.create_user("andere", password=PW)
        self.assertFalse(s.zwei_faktor_pflicht(andere))
        admin = User.objects.create_superuser("chef", "c@x.de", PW)
        self.assertTrue(s.zwei_faktor_pflicht(admin))
        obj = s.richtlinie_objekt()
        obj.zwei_faktor_superuser = False
        obj.save()
        self.assertFalse(s.zwei_faktor_pflicht(admin))

    def test_innerhalb_der_frist_nur_hinweis(self):
        antwort = self.anmelden()
        self.assertRedirects(antwort, reverse("core:dashboard"), fetch_redirect_response=False)
        self.assertIsNotNone(Benutzersicherheit.objects.get(benutzer=self.user).zwei_faktor_pflicht_seit)
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)

    def test_nach_der_frist_nur_einrichtung(self):
        s.zustand(self.user)
        Benutzersicherheit.objects.filter(benutzer=self.user).update(
            zwei_faktor_pflicht_seit=timezone.now() - timedelta(days=15))
        antwort = self.anmelden()
        self.assertRedirects(antwort, reverse("core:konto_sicherheit"))
        self.assertRedirects(self.client.get(reverse("core:dashboard")), reverse("core:konto_sicherheit"))
        self.assertIn(E.ZF_FRIST, self.ereignisse())
        # Einrichtung
        self.client.post(reverse("core:geraet_einrichten"), {"name": "Handy"})
        g = ZweiFaktorGeraet.objects.get(benutzer=self.user)
        antwort = self.client.get(reverse("core:geraet_einrichten"))
        self.assertContains(antwort, "<svg")
        klartext = s.geheimnis_entschluesseln(g.geheimnis)
        self.assertContains(antwort, s.setup_key_formatiert(klartext))
        antwort = self.client.post(reverse("core:geraet_einrichten"), {"code": code_fuer(klartext)})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(len(antwort.context["codes"]), 10, "erste Einrichtung zeigt die Codes")
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)
        self.assertIn(E.ZF_EINGERICHTET, self.ereignisse())

    def test_force_login_bleibt_unberuehrt(self):
        """Sitzungen ohne Anmeldemaske (z. B. Tests, Single-Sign-on-Erweiterungen) bekommen keinen Merker."""
        Benutzersicherheit.objects.update_or_create(
            benutzer=self.user, defaults={"zwei_faktor_pflicht_seit": timezone.now() - timedelta(days=30)})
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)

    def test_letztes_geraet_bei_pflicht_nicht_entfernbar(self):
        g, _ = self.zwei_faktor_einrichten()
        self.client.force_login(self.user)
        self.client.post(reverse("core:geraet_entfernen", args=[g.pk]), {"passwort": PW})
        self.assertTrue(ZweiFaktorGeraet.objects.filter(pk=g.pk).exists())
        self.user.groups.clear()
        self.client.post(reverse("core:geraet_entfernen", args=[g.pk]), {"passwort": "falsch"})
        self.assertTrue(ZweiFaktorGeraet.objects.filter(pk=g.pk).exists(), "Passwort falsch")
        self.client.post(reverse("core:geraet_entfernen", args=[g.pk]), {"passwort": PW})
        self.assertFalse(ZweiFaktorGeraet.objects.filter(pk=g.pk).exists())
        self.assertIn(E.ZF_ENTFERNT, self.ereignisse())


class VerwaltungTests(Basis):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)

    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser("admin1", "a@x.de", PW)
        self.ohne_recht = User.objects.create_user("lager1", password=PW)
        self.ohne_recht.groups.add(Group.objects.get(name="Lagerist"))

    def test_admin_reset_mit_protokoll(self):
        self.zwei_faktor_einrichten()
        s.codes_erzeugen(self.user)
        self.client.force_login(self.admin)
        antwort = self.client.post(reverse("core:sicherheit_aktion", args=[self.user.pk, "zuruecksetzen"]),
                                   {"grund": "Handy verloren"})
        self.assertEqual(antwort.status_code, 302)
        self.assertFalse(ZweiFaktorGeraet.objects.filter(benutzer=self.user).exists())
        self.assertFalse(Wiederherstellungscode.objects.filter(benutzer=self.user).exists())
        e = Sicherheitsprotokoll.objects.filter(ereignis=E.ZF_RESET).get()
        self.assertEqual((e.benutzer, e.ausgefuehrt_von, e.ausgefuehrt_von_name), (self.user, self.admin, "admin1"))
        self.assertIn("Handy verloren", e.text)
        self.client.logout()
        self.assertEqual(self.anmelden().status_code, 302)
        self.assertIn("_auth_user_id", self.client.session, "nach dem Reset Anmeldung ohne zweiten Faktor")

    def test_reset_nur_mit_verwaltungsrecht(self):
        self.zwei_faktor_einrichten()
        self.client.force_login(self.ohne_recht)
        for aktion in ("zuruecksetzen", "entsperren", "passwort"):
            antwort = self.client.post(reverse("core:sicherheit_aktion", args=[self.user.pk, aktion]))
            self.assertEqual(antwort.status_code, 403)
        self.assertEqual(self.client.get(reverse("core:sicherheit")).status_code, 403)
        self.assertEqual(self.client.get(reverse("core:sicherheit_protokoll")).status_code, 403)
        self.assertTrue(ZweiFaktorGeraet.objects.filter(benutzer=self.user).exists())
        api = self.client.post(f"/api/v1/sicherheit/benutzer/{self.user.pk}/zuruecksetzen/")
        self.assertEqual(api.status_code, 403)

    def test_entsperren_und_passwortwechsel_erzwingen(self):
        z = s.zustand(self.user)
        z.fehlversuche, z.gesperrt_bis = 5, timezone.now() + timedelta(minutes=10)
        z.save()
        self.client.force_login(self.admin)
        self.client.post(reverse("core:sicherheit_aktion", args=[self.user.pk, "entsperren"]))
        self.client.post(reverse("core:sicherheit_aktion", args=[self.user.pk, "passwort"]))
        z.refresh_from_db()
        self.assertFalse(z.gesperrt)
        self.assertTrue(z.muss_passwort_aendern)
        self.client.logout()
        self.assertRedirects(self.anmelden(), reverse("core:passwort_aendern"))
        self.assertIn(E.ENTSPERRT, self.ereignisse())
        self.assertIn(E.PW_ERZWUNGEN, self.ereignisse())

    def test_richtlinie_bearbeiten(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("core:sicherheit_richtlinie")).status_code, 200)
        gruppe = Group.objects.get(name="Buchhaltung")
        antwort = self.client.post(reverse("core:sicherheit_richtlinie"), {
            "passwort_min_laenge": 14, "passwort_zeichenklassen": 3, "passwort_historie": 5,
            "passwort_max_alter_tage": 0, "sperre_fehlversuche": 5, "sperre_minuten": 30,
            "zwei_faktor_superuser": "on", "zwei_faktor_gruppen": [gruppe.pk], "zwei_faktor_frist_tage": 7})
        self.assertEqual(antwort.status_code, 302)
        r = s.richtlinie()
        self.assertEqual((r.passwort_min_laenge, r.sperre_minuten, r.gruppen_ids), (14, 30, frozenset({gruppe.pk})))
        self.assertTrue(Sicherheitsprotokoll.objects.filter(ereignis=E.RICHTLINIE, ausgefuehrt_von=self.admin).exists())
        self.client.force_login(self.ohne_recht)
        self.assertEqual(self.client.post(reverse("core:sicherheit_richtlinie"), {}).status_code, 403)

    def test_listen_query_budget(self):
        for i in range(25):
            u = User.objects.create_user(f"nutzer{i}", password=PW)
            u.groups.add(Group.objects.get(name="Buchhaltung"))
            s.zustand(u)
            if i % 3 == 0:
                s.geraet_bestaetigen(*[(g, code_fuer(k)) for g, k in [s.geraet_anlegen(u)]][0])
            s.protokollieren(E.ANMELDUNG, benutzer=u)
        self.client.force_login(self.admin)
        for url in (reverse("core:sicherheit"), reverse("core:sicherheit_protokoll"),
                    "/api/v1/sicherheit/protokoll/", "/api/v1/sicherheit/benutzer/"):
            with CaptureQueriesContext(connection) as ctx:
                antwort = self.client.get(url)
            self.assertEqual(antwort.status_code, 200, url)
            self.assertLessEqual(len(ctx), 15, f"{url}: {len(ctx)} Abfragen")
        self.assertContains(self.client.get(reverse("core:sicherheit")), "aktiv (1)")

    def test_eigene_kontoseite(self):
        self.client.force_login(self.user)
        antwort = self.client.get(reverse("core:konto_sicherheit"))
        self.assertContains(antwort, "Zwei-Faktor-Anmeldung")
        self.zwei_faktor_einrichten()
        antwort = self.client.post(reverse("core:codes_neu"), {"passwort": PW})
        self.assertEqual(len(antwort.context["codes"]), 10)
        self.assertEqual(self.client.post(reverse("core:codes_neu"), {"passwort": "falsch"}).status_code, 302)


class ProtokollTests(Basis):
    def test_hash_kette_und_trigger(self):
        for ev in (E.ANMELDUNG, E.ABMELDUNG, E.FEHLVERSUCH):
            s.protokollieren(ev, benutzer=self.user, text="Test")
        anzahl, fehler = s.kette_pruefen()
        self.assertEqual((anzahl, fehler), (3, []))
        e = Sicherheitsprotokoll.objects.order_by("pk").last()
        with self.assertRaises((InternalError, IntegrityError)), transaction.atomic():
            Sicherheitsprotokoll.objects.filter(pk=e.pk).update(text="manipuliert")
        with self.assertRaises((InternalError, IntegrityError)), transaction.atomic():
            Sicherheitsprotokoll.objects.filter(pk=e.pk).delete()
        # Löschen des Benutzers ist erlaubt: der Verweis wird geleert, Name und Kette bleiben
        self.user.delete()
        e.refresh_from_db()
        self.assertIsNone(e.benutzer_id)
        self.assertEqual(e.benutzername, "mmuster")
        self.assertEqual(s.kette_pruefen()[1], [])

    def test_kette_erkennt_manipulation(self):
        s.protokollieren(E.ANMELDUNG, benutzer=self.user)
        s.protokollieren(E.ABMELDUNG, benutzer=self.user)
        with connection.cursor() as cur:
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")  # offene FK-Prüfungen vor ALTER TABLE abschließen
            cur.execute("ALTER TABLE core_sicherheitsprotokoll DISABLE TRIGGER USER")
            cur.execute("UPDATE core_sicherheitsprotokoll SET text = 'x' WHERE id = %s",
                        [Sicherheitsprotokoll.objects.order_by("pk").first().pk])
            cur.execute("ALTER TABLE core_sicherheitsprotokoll ENABLE TRIGGER USER")
        self.assertTrue(any("Prüfsumme" in f for f in s.kette_pruefen()[1]))

    def test_erp_pruefen_meldet_kette(self):
        from io import StringIO

        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        self.assertEqual(PFLICHT_TRIGGER["core_sicherheitsprotokoll_unveraenderlich"], "core_sicherheitsprotokoll")
        s.protokollieren(E.ANMELDUNG, benutzer=self.user)
        aus = StringIO()
        try:
            call_command("erp_pruefen", stdout=aus, stderr=StringIO())
        except SystemExit:
            pass
        except Exception:  # andere Prüfpunkte der Testumgebung sind hier nicht Gegenstand
            pass
        self.assertIn("Sicherheitsprotokoll", aus.getvalue())

    def test_keine_geheimnisse_im_protokoll_und_auditlog(self):
        from apps.core.models import AuditLog

        g, klartext = self.zwei_faktor_einrichten()
        codes = s.codes_erzeugen(self.user)
        texte = " ".join(Sicherheitsprotokoll.objects.values_list("text", flat=True))
        audit = " ".join(str(a) for a in AuditLog.objects.values_list("aenderungen", flat=True))
        for geheim in [klartext, *codes]:
            self.assertNotIn(geheim, texte)
            self.assertNotIn(geheim, audit)


class ApiTests(Basis):
    def basic(self, benutzer="mmuster", passwort=PW):
        return {"HTTP_AUTHORIZATION": "Basic " + base64.b64encode(f"{benutzer}:{passwort}".encode()).decode()}

    def test_basic_auth_ohne_und_mit_2fa(self):
        self.assertEqual(self.client.get("/api/v1/sicherheit/mein-status/", **self.basic()).status_code, 200)
        self.zwei_faktor_einrichten()
        antwort = self.client.get("/api/v1/sicherheit/mein-status/", **self.basic())
        self.assertIn(antwort.status_code, (401, 403), "DRF meldet 403, weil die Sitzungs-Auth zuerst steht")
        self.assertIn("Basic-Auth ist nicht zulässig", antwort.json()["detail"])
        self.assertIn(E.API_ABGELEHNT, self.ereignisse())

    def test_basic_auth_respektiert_sperre(self):
        for _ in range(5):
            self.client.get("/api/v1/sicherheit/mein-status/", **self.basic(passwort="falsch"))
        self.assertTrue(Benutzersicherheit.objects.get(benutzer=self.user).gesperrt)
        self.assertIn(self.client.get("/api/v1/sicherheit/mein-status/", **self.basic()).status_code, (401, 403))

    def test_token_abruf_mit_code(self):
        url = reverse("api-token")
        antwort = self.client.post(url, {"username": "mmuster", "password": PW})
        self.assertEqual(antwort.status_code, 200)
        token = antwort.json()["token"]
        _, klartext = self.zwei_faktor_einrichten()
        self.assertEqual(self.client.post(url, {"username": "mmuster", "password": PW}).status_code, 400)
        self.assertEqual(self.client.post(url, {"username": "mmuster", "password": PW, "code": "000000"}
                                          ).status_code, 400)
        antwort = self.client.post(url, {"username": "mmuster", "password": PW, "code": code_fuer(klartext)})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(antwort.json()["token"], token)
        # Token-Authentifizierung bleibt mit 2FA nutzbar
        antwort = self.client.get("/api/v1/sicherheit/mein-status/", HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(antwort.status_code, 200)
        self.assertTrue(antwort.json()["zwei_faktor_aktiv"])
        self.assertEqual(self.ereignisse().count(E.TOKEN), 2)

    def test_verwaltung_api(self):
        admin = User.objects.create_superuser("admin1", "a@x.de", PW)
        self.zwei_faktor_einrichten()
        self.client.force_login(admin)
        antwort = self.client.get("/api/v1/sicherheit/benutzer/", {"zwei_faktor": "ja"})
        self.assertEqual(antwort.status_code, 200)
        namen = [b["username"] for b in antwort.json()["results"]]
        self.assertEqual(namen, ["mmuster"])
        antwort = self.client.post(f"/api/v1/sicherheit/benutzer/{self.user.pk}/zuruecksetzen/", {"grund": "API"},
                                   content_type="application/json")
        self.assertEqual(antwort.status_code, 200)
        self.assertFalse(s.hat_zwei_faktor(self.user))
        antwort = self.client.patch("/api/v1/sicherheit/richtlinie/", {"sperre_minuten": 20},
                                    content_type="application/json")
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(s.richtlinie().sperre_minuten, 20)
        antwort = self.client.get("/api/v1/sicherheit/protokoll/", {"ereignis": "ZF_RESET"})
        self.assertEqual(antwort.json()["count"], 1)
        self.assertNotIn("hash", antwort.json()["results"][0].get("geheimnis", ""))


class LdapVertraeglichkeitTests(TestCase):
    """Sperr-Backend vor LDAP: gesperrte LDAP-Konten erreichen den Verzeichnisdienst gar nicht erst."""

    def test_gesperrtes_ldap_konto_bindet_nicht(self):
        from apps.core.tests_ldap import ENV, FakeVerzeichnis
        from config.ldap_konfig import ldap_einstellungen

        werte = ldap_einstellungen(ENV)
        werte["AUTHENTICATION_BACKENDS"] = ["apps.core.sicherheit_backend.SperrBackend",
                                            *werte["AUTHENTICATION_BACKENDS"]]
        call_command("erp_grunddaten", verbosity=0)
        vz = FakeVerzeichnis()
        vz.konto("emuster", passwort="Ldap#Passwort2026")
        with override_settings(**werte), vz.aktiv():
            antwort = self.client.post(reverse("login"), {"username": "emuster", "password": "Ldap#Passwort2026"})
            self.assertEqual(antwort.status_code, 302)
            self.assertIn("ldap", self.client.session["_auth_user_backend"].lower())
            user = User.objects.get(username="emuster")
            e = Sicherheitsprotokoll.objects.filter(benutzer=user, ereignis=E.ANMELDUNG).get()
            self.assertEqual(e.anmeldeweg, "LDAP")
            self.assertEqual(s.passwortwechsel_noetig(user), "", "LDAP-Passwörter verwaltet das Verzeichnis")
            self.client.logout()
            z = s.zustand(user)
            z.gesperrt_bis = timezone.now() + timedelta(minutes=5)
            z.save()
            binds = vz.binds
            self.assertEqual(self.client.post(reverse("login"), {"username": "emuster",
                                                                 "password": "Ldap#Passwort2026"}).status_code, 200)
            self.assertEqual(vz.binds, binds, "gesperrt → kein Bind am Verzeichnis")
            # 2FA greift auch für LDAP-Benutzer
            z.gesperrt_bis = None
            z.save()
            g, klartext = s.geraet_anlegen(user)
            s.geraet_bestaetigen(g, code_fuer(klartext, -1))
            antwort = self.client.post(reverse("login"), {"username": "emuster", "password": "Ldap#Passwort2026"})
            self.assertRedirects(antwort, reverse("login_zweiter_faktor"))
            antwort = self.client.post(reverse("login_zweiter_faktor"), {"code": code_fuer(klartext)})
            self.assertEqual(antwort.status_code, 302)
            self.assertIn("ldap", self.client.session["_auth_user_backend"].lower())

