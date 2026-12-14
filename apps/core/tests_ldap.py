"""Tests für die LDAP-/Active-Directory-Anmeldung (Feature 4) – ohne echten LDAP-Server.

Das Verzeichnis wird durch ``FakeVerzeichnis`` ersetzt: gepatcht werden nur die drei Netzwerkzugriffe von
``django_auth_ldap`` (DN-Suche, Attribut-Lesen, Bind). Die eigentliche Anmeldelogik von django-auth-ldap und
dem ERP-Backend läuft unverändert durch.
"""
from contextlib import contextmanager
from io import StringIO
from unittest import mock

import ldap
from django.contrib.auth import authenticate, get_user_model
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django_auth_ldap.backend import _LDAPUser

from apps.core.cache import VERSION_RECHTE
from apps.core.models import LdapGruppenZuordnung, LdapKonto, Rolle, dn_normalisieren
from apps.core.permissions import hat_recht, rechte_fuer
from config.ldap_konfig import LDAP, LOKAL, ldap_einstellungen

User = get_user_model()

ENV = {
    "ERP_LDAP_AKTIV": "1",
    "ERP_LDAP_SERVER_URI": "ldaps://dc.test.invalid",
    "ERP_LDAP_BIND_DN": "CN=svc-erp,OU=Dienst,DC=firma,DC=local",
    "ERP_LDAP_BIND_PASSWORT": "dienst-geheim",
    "ERP_LDAP_BENUTZER_SUCHBASIS": "OU=Mitarbeiter,DC=firma,DC=local",
    "ERP_LDAP_TIMEOUT": "3",
}
DN_EINKAUF = "CN=ERP-Einkauf,OU=Gruppen,DC=firma,DC=local"
DN_BUCHHALTUNG = "CN=ERP-Buchhaltung,OU=Gruppen,DC=firma,DC=local"
DN_PFLICHT = "CN=ERP-Benutzer,OU=Gruppen,DC=firma,DC=local"


def ldap_an(**zusatz):
    """override_settings mit aktiver LDAP-Konfiguration (wie aus der .env erzeugt)."""
    werte = ldap_einstellungen({**ENV, **{k: v for k, v in zusatz.items() if k.startswith("ERP_LDAP_")}})
    return override_settings(**werte)


class FakeVerzeichnis:
    """Minimales Verzeichnis: {benutzername: {"passwort", "attrs"}} – DN = CN=<name>,OU=Mitarbeiter,…"""

    def __init__(self):
        self.konten = {}
        self.ausfall = False
        self.binds = 0

    def konto(self, name, passwort="ad-geheim", vorname="Erika", nachname="Muster", gruppen=(), uac=512, **extra):
        attrs = {"givenName": [vorname], "sn": [nachname], "mail": [f"{name}@firma.de"],
                 "memberOf": list(gruppen), "userAccountControl": [str(uac)], **extra}
        self.konten[name] = {"passwort": passwort, "attrs": attrs}
        return attrs

    def dn(self, name):
        return f"CN={name},OU=Mitarbeiter,DC=firma,DC=local"

    @contextmanager
    def aktiv(self):
        verzeichnis = self

        def lade_dn(ldap_user):
            verzeichnis._pruefe_ausfall("search_for_user_dn", ldap_user)
            konto = verzeichnis.konten.get(ldap_user._username)
            ldap_user._user_dn = verzeichnis.dn(ldap_user._username) if konto else None
            if konto:
                ldap_user._user_attrs = konto["attrs"]

        def lade_attrs(ldap_user):
            konto = verzeichnis.konten.get(ldap_user._username)
            ldap_user._user_attrs = konto["attrs"] if konto else None

        def bind_as(ldap_user, bind_dn, passwort, sticky=False):
            verzeichnis.binds += 1
            if verzeichnis.ausfall:
                raise ldap.SERVER_DOWN({"desc": "Can't contact LDAP server"})
            if bind_dn == ENV["ERP_LDAP_BIND_DN"]:
                return
            name = bind_dn.split(",")[0][3:]
            if verzeichnis.konten.get(name, {}).get("passwort") != passwort:
                raise ldap.INVALID_CREDENTIALS({"desc": "Invalid credentials"})
            ldap_user._connection_bound = sticky

        with mock.patch.object(_LDAPUser, "_load_user_dn", lade_dn), \
                mock.patch.object(_LDAPUser, "_load_user_attrs", lade_attrs), \
                mock.patch.object(_LDAPUser, "_bind_as", bind_as):
            yield self

    def _pruefe_ausfall(self, kontext, ldap_user):
        if self.ausfall:
            from django_auth_ldap.backend import _report_error

            _report_error(type(ldap_user.backend), kontext, None, None, ldap.SERVER_DOWN({"desc": "down"}))


class LdapBasis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.einkauf = Rolle.objects.get(name="Sachbearbeiter Einkauf")
        cls.buchhaltung = Rolle.objects.get(name="Buchhaltung")
        cls.lager = Rolle.objects.get(name="Lagerist")
        # bewusst andere Schreibweise/Leerzeichen als im Verzeichnis
        LdapGruppenZuordnung.objects.create(ldap_gruppe="cn=erp-einkauf, ou=Gruppen, dc=FIRMA, dc=local",
                                            gruppe=cls.einkauf)
        LdapGruppenZuordnung.objects.create(ldap_gruppe=DN_BUCHHALTUNG, gruppe=cls.buchhaltung)

    def setUp(self):
        self.vz = FakeVerzeichnis()


# ------------------------------------------------------------------ Konfiguration / LDAP aus

class KonfigurationTests(TestCase):
    def test_ohne_konfiguration_nur_lokal(self):
        self.assertEqual(ldap_einstellungen({}), {"ERP_LDAP_AKTIV": False, "AUTHENTICATION_BACKENDS": [LOKAL]})
        self.assertEqual(ldap_einstellungen({"ERP_LDAP_AKTIV": "0", "ERP_LDAP_SERVER_URI": "ldap://x"})
                         ["AUTHENTICATION_BACKENDS"], [LOKAL])
        from django.conf import settings

        self.assertFalse(settings.ERP_LDAP_AKTIV)
        # P5 E10: Das Sperr-Backend (Sperre nach Fehlversuchen) steht vor allen anderen Backends
        self.assertEqual(settings.AUTHENTICATION_BACKENDS, ["apps.core.sicherheit_backend.SperrBackend", LOKAL])

    def test_aktiv_reihenfolge_timeout_tls(self):
        e = ldap_einstellungen({**ENV, "ERP_LDAP_STARTTLS": "1", "ERP_LDAP_CA_DATEI": "/etc/ssl/ca.pem"})
        self.assertEqual(e["AUTHENTICATION_BACKENDS"], [LOKAL, LDAP])  # lokal zuerst = Fallback ohne Netz
        opt = e["AUTH_LDAP_CONNECTION_OPTIONS"]
        self.assertEqual(opt[ldap.OPT_NETWORK_TIMEOUT], 3)
        self.assertEqual(opt[ldap.OPT_TIMEOUT], 3)
        self.assertEqual(opt[ldap.OPT_X_TLS_REQUIRE_CERT], ldap.OPT_X_TLS_DEMAND)
        self.assertEqual(opt[ldap.OPT_X_TLS_CACERTFILE], "/etc/ssl/ca.pem")
        self.assertEqual(list(opt)[-1], ldap.OPT_X_TLS_NEWCTX)
        self.assertTrue(e["AUTH_LDAP_START_TLS"])
        self.assertEqual(e["AUTH_LDAP_USER_SEARCH"].filterstr, "(sAMAccountName=%(user)s)")
        ohne = ldap_einstellungen({**ENV, "ERP_LDAP_ZERTIFIKAT_PRUEFEN": "0"})
        self.assertEqual(ohne["AUTH_LDAP_CONNECTION_OPTIONS"][ldap.OPT_X_TLS_REQUIRE_CERT], ldap.OPT_X_TLS_NEVER)
        self.assertEqual(ldap_einstellungen({**ENV, "ERP_LDAP_TIMEOUT": ""})["ERP_LDAP_TIMEOUT"], 5)

    def test_openldap_gruppensuche_und_dn_vorlage(self):
        e = ldap_einstellungen({**ENV, "ERP_LDAP_BENUTZER_DN_VORLAGE": "uid=%(user)s,ou=people,dc=firma,dc=de",
                                "ERP_LDAP_GRUPPEN_TYP": "groupofnames", "ERP_LDAP_GRUPPEN_SUCHBASIS": "ou=groups,dc=firma,dc=de"})
        self.assertNotIn("AUTH_LDAP_USER_SEARCH", e)
        self.assertEqual(e["AUTH_LDAP_GROUP_SEARCH"].base_dn, "ou=groups,dc=firma,dc=de")

    def test_fehlkonfiguration_klar_gemeldet(self):
        for env in [{"ERP_LDAP_AKTIV": "1"}, {**ENV, "ERP_LDAP_BENUTZER_SUCHBASIS": ""},
                    {**ENV, "ERP_LDAP_GRUPPEN_MODUS": "alles"}, {**ENV, "ERP_LDAP_GRUPPEN_TYP": "ad"}]:
            with self.subTest(env=env), self.assertRaises(ImproperlyConfigured):
                ldap_einstellungen(env)

    def test_passwort_aus_datei(self):
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
            f.write("aus-datei\n")
            f.flush()
            e = ldap_einstellungen({**ENV, "ERP_LDAP_BIND_PASSWORT": "", "ERP_LDAP_BIND_PASSWORT_FILE": f.name})
        self.assertEqual(e["AUTH_LDAP_BIND_PASSWORD"], "aus-datei")


class LdapAusTests(LdapBasis):
    def test_ausgeschaltet_kein_ldap_zugriff_lokal_wie_bisher(self):
        User.objects.create_user("lokal", password="lokal-geheim1")
        self.vz.konto("ldapnutzer", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            from apps.core.ldap_backend import ErpLdapBackend

            self.assertIsNone(ErpLdapBackend().authenticate(None, "ldapnutzer", "ad-geheim"))
            self.assertIsNone(authenticate(username="ldapnutzer", password="ad-geheim"))
            self.assertIsNotNone(authenticate(username="lokal", password="lokal-geheim1"))
        self.assertEqual(self.vz.binds, 0)
        self.assertFalse(User.objects.filter(username="ldapnutzer").exists())


# ------------------------------------------------------------------ Anmeldung, Mapping, Rollensync

@ldap_an()
class AnmeldungUndMappingTests(LdapBasis):
    def test_erste_anmeldung_legt_benutzer_mit_attributen_und_rollen_an(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF, "CN=Fremd,OU=Gruppen,DC=firma,DC=local"])
        with self.vz.aktiv():
            user = authenticate(username="EMuster", password="ad-geheim")
        self.assertIsNotNone(user)
        user = User.objects.get(pk=user.pk)
        self.assertEqual(user.username, "emuster")
        self.assertEqual((user.first_name, user.last_name, user.email), ("Erika", "Muster", "emuster@firma.de"))
        self.assertFalse(user.has_usable_password())
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Sachbearbeiter Einkauf"])
        konto = user.ldap_konto
        self.assertEqual(konto.dn, self.vz.dn("emuster"))
        self.assertEqual(konto.sync_gruppen, [self.einkauf.pk])
        self.assertIn(dn_normalisieren(DN_EINKAUF), konto.ldap_gruppen)
        self.assertTrue(hat_recht(user, "einkauf", "anlegen"))
        self.assertFalse(hat_recht(user, "fibu"))

    def test_falsches_passwort_und_unbekannter_benutzer(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            self.assertIsNone(authenticate(username="emuster", password="falsch"))
            self.assertIsNone(authenticate(username="niemand", password="egal"))
            self.assertIsNone(authenticate(username="emuster", password=""))
        self.assertFalse(User.objects.filter(username__in=["emuster", "niemand"]).exists())

    def test_rollensync_ergaenzen_manuelle_gruppen_bleiben(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF, DN_BUCHHALTUNG])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
            user.groups.add(self.lager)  # manuell im ERP vergeben, nicht gemappt
            # Buchhaltung zusätzlich manuell? – wird über LDAP vergeben; Einkauf fällt im AD weg
            self.vz.konto("emuster", gruppen=[DN_BUCHHALTUNG])
            authenticate(username="emuster", password="ad-geheim")
        namen = set(User.objects.get(pk=user.pk).groups.values_list("name", flat=True))
        self.assertEqual(namen, {"Buchhaltung", "Lagerist"})
        self.assertEqual(LdapKonto.objects.get(benutzer=user).sync_gruppen, [self.buchhaltung.pk])

    def test_manuell_vergebene_gemappte_gruppe_wird_nicht_entfernt(self):
        self.vz.konto("emuster", gruppen=[])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
            user.groups.add(self.einkauf)  # manuell, obwohl die Gruppe gemappt ist
            authenticate(username="emuster", password="ad-geheim")
        self.assertTrue(User.objects.get(pk=user.pk).groups.filter(pk=self.einkauf.pk).exists())

    @ldap_an(ERP_LDAP_GRUPPEN_MODUS="strikt")
    def test_rollensync_strikt(self):
        self.vz.konto("emuster", gruppen=[DN_BUCHHALTUNG])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
            user.groups.add(self.einkauf, self.lager)  # Einkauf ist gemappt, Lagerist nicht
            authenticate(username="emuster", password="ad-geheim")
        namen = set(User.objects.get(pk=user.pk).groups.values_list("name", flat=True))
        self.assertEqual(namen, {"Buchhaltung", "Lagerist"})

    def test_inaktive_zuordnung_wird_ignoriert(self):
        LdapGruppenZuordnung.objects.filter(gruppe=self.buchhaltung).update(aktiv=False)
        self.vz.konto("emuster", gruppen=[DN_BUCHHALTUNG])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
        self.assertFalse(user.groups.exists())

    def test_rollenaenderung_invalidiert_rechte_cache(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
            self.assertFalse(hat_recht(User.objects.get(pk=user.pk), "fibu"))  # Rechte jetzt im Cache
            version = cache.get(VERSION_RECHTE)
            self.vz.konto("emuster", gruppen=[DN_EINKAUF, DN_BUCHHALTUNG])
            authenticate(username="emuster", password="ad-geheim")
            self.assertGreater(cache.get(VERSION_RECHTE), version)
            self.assertTrue(hat_recht(User.objects.get(pk=user.pk), "fibu"))
            # unveränderte Gruppen → kein unnötiges Invalidieren
            version = cache.get(VERSION_RECHTE)
            authenticate(username="emuster", password="ad-geheim")
            self.assertEqual(cache.get(VERSION_RECHTE), version)

    def test_anmeldung_ueber_loginseite(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            antwort = self.client.post(reverse("login"), {"username": "emuster", "password": "ad-geheim"})
        self.assertEqual(antwort.status_code, 302)
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)
        self.assertIn("ldap", self.client.session["_auth_user_backend"].lower())

    @ldap_an(ERP_LDAP_PFLICHTGRUPPE=DN_PFLICHT)
    def test_pflichtgruppe(self):
        self.vz.konto("ohne", gruppen=[DN_EINKAUF])
        self.vz.konto("mit", gruppen=[DN_EINKAUF, DN_PFLICHT])
        with self.vz.aktiv():
            self.assertIsNone(authenticate(username="ohne", password="ad-geheim"))
            self.assertIsNotNone(authenticate(username="mit", password="ad-geheim"))


# ------------------------------------------------------------------ Fallback lokal

@ldap_an()
class FallbackTests(LdapBasis):
    def test_lokaler_notfall_admin_bei_ldap_ausfall(self):
        User.objects.create_superuser("notfall", "n@firma.de", "notfall-geheim1")
        self.vz.ausfall = True
        with self.vz.aktiv():
            self.assertIsNotNone(authenticate(username="notfall", password="notfall-geheim1"))
            self.assertEqual(self.vz.binds, 0, "lokale Anmeldung darf LDAP gar nicht erst ansprechen")
            antwort = self.client.post(reverse("login"), {"username": "notfall", "password": "notfall-geheim1"})
            self.assertEqual(antwort.status_code, 302)

    def test_ldap_ausfall_liefert_keinen_fehler(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        self.vz.ausfall = True
        with self.vz.aktiv(), self.assertLogs("apps.core.ldap", "WARNING") as log:
            self.assertIsNone(authenticate(username="emuster", password="ad-geheim"))
            antwort = self.client.post(reverse("login"), {"username": "emuster", "password": "ad-geheim"})
        self.assertEqual(antwort.status_code, 200)  # Anmeldeseite mit Fehlermeldung, kein 500
        self.assertIn("SERVER_DOWN", "\n".join(log.output))

    def test_unerwartete_ausnahme_blockiert_nicht(self):
        with mock.patch.object(_LDAPUser, "authenticate", side_effect=RuntimeError("kaputt")), \
                self.assertLogs("apps.core.ldap", "ERROR"):
            self.assertIsNone(authenticate(username="emuster", password="x"))

    def test_lokales_konto_wird_nicht_von_ldap_uebernommen(self):
        lokal = User.objects.create_user("admin", password="lokal-geheim1")
        self.vz.konto("admin", passwort="ad-passwort", gruppen=[DN_BUCHHALTUNG])
        with self.vz.aktiv():
            self.assertIsNone(authenticate(username="admin", password="ad-passwort"))
            self.assertEqual(authenticate(username="admin", password="lokal-geheim1"), lokal)
        lokal.refresh_from_db()
        self.assertTrue(lokal.has_usable_password())
        self.assertFalse(LdapKonto.objects.filter(benutzer=lokal).exists())

    @ldap_an(ERP_LDAP_LOKALE_UEBERNEHMEN="1")
    def test_uebernahme_lokaler_konten_wenn_erlaubt(self):
        lokal = User.objects.create_user("mmeier", password="lokal-geheim1")
        self.vz.konto("mmeier", passwort="ad-passwort", gruppen=[DN_BUCHHALTUNG])
        with self.vz.aktiv():
            self.assertEqual(authenticate(username="mmeier", password="ad-passwort"), lokal)
        lokal.refresh_from_db()
        self.assertFalse(lokal.has_usable_password())
        self.assertTrue(LdapKonto.objects.filter(benutzer=lokal).exists())
        self.assertTrue(lokal.groups.filter(pk=self.buchhaltung.pk).exists())

    def test_ldap_benutzer_kann_sich_nicht_lokal_anmelden(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            authenticate(username="emuster", password="ad-geheim")
            self.vz.ausfall = True
            self.assertIsNone(authenticate(username="emuster", password="ad-geheim"))


# ------------------------------------------------------------------ Deaktivierte Konten

@ldap_an()
class GesperrteKontenTests(LdapBasis):
    def test_deaktiviertes_ad_konto_meldet_nicht_an_und_sperrt(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
            self.vz.konto("emuster", gruppen=[DN_EINKAUF], uac=514)  # ACCOUNTDISABLE
            self.assertIsNone(authenticate(username="emuster", password="ad-geheim"))
            user.refresh_from_db()
            self.assertFalse(user.is_active)
            self.assertTrue(user.ldap_konto.gesperrt_durch_ldap)
            self.assertEqual(rechte_fuer(User.objects.get(pk=user.pk)), {})
            # im AD wieder freigegeben → nächste Anmeldung aktiviert automatisch
            self.vz.konto("emuster", gruppen=[DN_EINKAUF], uac=512)
            self.assertIsNotNone(authenticate(username="emuster", password="ad-geheim"))
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertFalse(user.ldap_konto.gesperrt_durch_ldap)

    def test_neues_gesperrtes_konto_wird_nicht_angelegt(self):
        self.vz.konto("gesperrt", uac=66050)  # 0x10202 = deaktiviert + Passwort läuft nie ab
        self.vz.konto("openldap", pwdAccountLockedTime=["20261130120000Z"])
        self.vz.konto("ipa", nsAccountLock=["TRUE"])
        with self.vz.aktiv():
            for name in ("gesperrt", "openldap", "ipa"):
                self.assertIsNone(authenticate(username=name, password="ad-geheim"), name)
        self.assertFalse(User.objects.filter(username__in=["gesperrt", "openldap", "ipa"]).exists())

    def test_manuell_deaktivierter_benutzer_bleibt_gesperrt(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
            User.objects.filter(pk=user.pk).update(is_active=False)
            self.assertIsNone(authenticate(username="emuster", password="ad-geheim"))
        self.assertFalse(User.objects.get(pk=user.pk).is_active)

    def test_sitzung_eines_deaktivierten_ldap_benutzers_endet(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            self.client.post(reverse("login"), {"username": "emuster", "password": "ad-geheim"})
        User.objects.filter(username="emuster").update(is_active=False)
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)


# ------------------------------------------------------------------ Protokollierung

@ldap_an()
class ProtokollTests(LdapBasis):
    def test_keine_passwoerter_im_log(self):
        self.vz.konto("emuster", passwort="Sehr-Geheim-123", gruppen=[DN_EINKAUF])
        with self.vz.aktiv(), self.assertLogs("apps", "INFO") as log:
            authenticate(username="emuster", password="Sehr-Geheim-123")
            authenticate(username="emuster", password="Falsch-Geheim-456")
            self.client.post(reverse("login"), {"username": "emuster", "password": "Falsch-Geheim-789"})
        text = "\n".join(log.output)
        self.assertIn("LDAP-Anmeldung erfolgreich: emuster", text)
        self.assertIn("LDAP-Anmeldung abgelehnt: emuster", text)
        self.assertIn("Fehlgeschlagene Anmeldung: emuster", text)
        for geheim in ("Sehr-Geheim-123", "Falsch-Geheim-456", "Falsch-Geheim-789", "dienst-geheim"):
            self.assertNotIn(geheim, text)


# ------------------------------------------------------------------ Oberfläche

class OberflaecheTests(LdapBasis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.admin = User.objects.create_user("verw", password="x")
        Rolle.objects.get(name="Administrator").benutzer.add(cls.admin)
        cls.leitung = User.objects.create_user("chefin", password="x")
        Rolle.objects.get(name="Leitung").benutzer.add(cls.leitung)
        cls.ldap_user = User.objects.create_user("ldapu", first_name="Lars")
        cls.ldap_user.set_unusable_password()
        cls.ldap_user.save()
        LdapKonto.objects.create(benutzer=cls.ldap_user, dn="CN=ldapu,DC=firma,DC=local", sync_gruppen=[cls.einkauf.pk])

    def test_seiten_und_kennzeichnung(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:verwaltung")), "LDAP / Active Directory")
        seite = self.client.get(reverse("core:ldap"))
        self.assertContains(seite, "nicht konfiguriert")
        self.assertContains(seite, dn_normalisieren(DN_BUCHHALTUNG))
        liste = self.client.get(reverse("core:benutzer_liste")).content.decode()
        self.assertIn(">LDAP</span>", liste)
        self.assertIn(">lokal</span>", liste)
        formular = self.client.get(reverse("core:benutzer_bearbeiten", args=[self.ldap_user.pk]))
        self.assertContains(formular, "LDAP-Benutzer")
        self.assertNotIn("passwort", formular.context["form"].fields)
        self.assertIn("passwort", self.client.get(reverse("core:benutzer_bearbeiten", args=[self.leitung.pk]))
                      .context["form"].fields)

    @ldap_an()
    def test_statusseite_bei_aktivem_ldap_ohne_passwort(self):
        self.client.force_login(self.admin)
        seite = self.client.get(reverse("core:ldap"))
        self.assertContains(seite, "ldaps://dc.test.invalid")
        self.assertNotContains(seite, "dienst-geheim")

    def test_ldap_benutzer_speichern_setzt_kein_passwort(self):
        self.client.force_login(self.admin)
        antwort = self.client.post(reverse("core:benutzer_bearbeiten", args=[self.ldap_user.pk]), {
            "username": "ldapu", "first_name": "Lars", "is_active": "on", "gruppen": [self.lager.pk],
            "passwort": "Versuch-12345"})
        self.assertEqual(antwort.status_code, 302)
        self.ldap_user.refresh_from_db()
        self.assertFalse(self.ldap_user.has_usable_password())

    def test_zuordnung_anlegen_bearbeiten_loeschen(self):
        self.client.force_login(self.admin)
        antwort = self.client.post(reverse("core:ldap_zuordnung_neu"), {
            "ldap_gruppe": "CN=ERP-Lager, OU=Gruppen, DC=firma, DC=local", "gruppe": self.lager.pk, "aktiv": "on"})
        self.assertRedirects(antwort, reverse("core:ldap"))
        z = LdapGruppenZuordnung.objects.get(gruppe=self.lager)
        self.assertEqual(z.ldap_gruppe, "cn=erp-lager,ou=gruppen,dc=firma,dc=local")
        # Dublette (andere Schreibweise) wird abgelehnt, ungültiger DN ebenso
        for dn in ["cn=ERP-Lager,ou=Gruppen,dc=firma,dc=local", "ERP-Lager"]:
            antwort = self.client.post(reverse("core:ldap_zuordnung_neu"),
                                       {"ldap_gruppe": dn, "gruppe": self.lager.pk, "aktiv": "on"})
            self.assertEqual(antwort.status_code, 200)
            self.assertTrue(antwort.context["form"].errors["ldap_gruppe"])
        self.client.post(reverse("core:ldap_zuordnung_bearbeiten", args=[z.pk]),
                         {"ldap_gruppe": z.ldap_gruppe, "gruppe": self.lager.pk, "bemerkung": "Lager"})
        z.refresh_from_db()
        self.assertFalse(z.aktiv)
        self.client.post(reverse("core:ldap_zuordnung_loeschen", args=[z.pk]))
        self.assertFalse(LdapGruppenZuordnung.objects.filter(pk=z.pk).exists())

    def test_rechte_nur_fuer_admins(self):
        self.client.force_login(self.leitung)  # Leitung: Verwaltung nur lesen
        self.assertEqual(self.client.get(reverse("core:ldap")).status_code, 200)
        self.assertNotContains(self.client.get(reverse("core:ldap")), "Neue Zuordnung")
        self.assertEqual(self.client.get(reverse("core:ldap_zuordnung_neu")).status_code, 403)
        z = LdapGruppenZuordnung.objects.first()
        self.assertEqual(self.client.post(reverse("core:ldap_zuordnung_loeschen", args=[z.pk])).status_code, 403)
        self.client.force_login(User.objects.create_user("gast", password="x"))
        self.assertEqual(self.client.get(reverse("core:ldap")).status_code, 403)

    def test_benutzerliste_ohne_n_plus_1(self):
        self.client.force_login(self.admin)
        url = reverse("core:benutzer_liste")
        self.client.get(url)
        with CaptureQueriesContext(connection) as vorher:
            self.client.get(url)
        for i in range(10):
            u = User.objects.create_user(f"l{i}")
            LdapKonto.objects.create(benutzer=u)
            u.groups.add(self.einkauf)
        # Gruppenänderungen invalidieren den Rechte-Cache (Feature 17) – erst neu aufwärmen, dann messen.
        self.client.get(url)
        with CaptureQueriesContext(connection) as nachher:
            self.client.get(url)
        self.assertEqual(len(nachher), len(vorher))
        from apps.core.performance import BUDGET_QUERIES_LISTE

        self.assertLessEqual(len(nachher), BUDGET_QUERIES_LISTE)


# ------------------------------------------------------------------ Management-Commands

class CommandTests(LdapBasis):
    def test_ohne_ldap_klare_meldung(self):
        for befehl in ("erp_ldap_test", "erp_ldap_sync"):
            with self.subTest(befehl=befehl), self.assertRaisesMessage(CommandError, "nicht aktiv"):
                call_command(befehl, stdout=StringIO())

    @ldap_an()
    def test_verbindungstest_mit_benutzer(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        aus = StringIO()
        with self.vz.aktiv():
            call_command("erp_ldap_test", "--benutzer", "emuster", stdout=aus)
        text = aus.getvalue()
        self.assertIn("Verbindung und Bind erfolgreich", text)
        self.assertIn(self.vz.dn("emuster"), text)
        self.assertIn("ERP-Gruppen laut Mapping: Sachbearbeiter Einkauf", text)
        self.assertIn("Passwort Dienstkonto   gesetzt", text)
        self.assertNotIn("dienst-geheim", text)

    @ldap_an()
    def test_verbindungstest_fehler(self):
        self.vz.ausfall = True
        with self.vz.aktiv(), self.assertRaisesMessage(CommandError, "SERVER_DOWN"):
            call_command("erp_ldap_test", stdout=StringIO())
        self.vz.ausfall = False
        with self.vz.aktiv(), self.assertRaisesMessage(CommandError, "nicht gefunden"):
            call_command("erp_ldap_test", "--benutzer", "niemand", stdout=StringIO())

    @ldap_an()
    def test_sync_trocken_und_echt(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        self.vz.konto("weg", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
            weg = authenticate(username="weg", password="ad-geheim")
            self.vz.konto("emuster", nachname="Neu", gruppen=[DN_BUCHHALTUNG])
            del self.vz.konten["weg"]
            aus = StringIO()
            call_command("erp_ldap_sync", "--trocken", stdout=aus)
            self.assertIn("[Trockenlauf] emuster:", aus.getvalue())
            self.assertIn("Gruppen hinzu: Buchhaltung", aus.getvalue())
            self.assertIn("Gruppen entfernt: Sachbearbeiter Einkauf", aus.getvalue())
            self.assertIn("weg: wird deaktiviert", aus.getvalue())
            user.refresh_from_db()
            self.assertEqual(user.last_name, "Muster")
            self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Sachbearbeiter Einkauf"])
            self.assertTrue(User.objects.get(pk=weg.pk).is_active)

            call_command("erp_ldap_sync", stdout=StringIO())
        user.refresh_from_db()
        self.assertEqual(user.last_name, "Neu")
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Buchhaltung"])
        self.assertFalse(User.objects.get(pk=weg.pk).is_active)

    @ldap_an()
    def test_sync_bricht_bei_ausfall_ohne_aenderung_ab(self):
        self.vz.konto("emuster", gruppen=[DN_EINKAUF])
        with self.vz.aktiv():
            user = authenticate(username="emuster", password="ad-geheim")
            self.vz.ausfall = True
            with self.assertRaisesMessage(CommandError, "nichts geändert"):
                call_command("erp_ldap_sync", stdout=StringIO())
        self.assertTrue(User.objects.get(pk=user.pk).is_active)
