"""Tests E-Mail-Anbindung – alle Verbindungen (SMTP, IMAP, Microsoft Graph) sind gemockt."""
import smtplib
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.models import Rolle

from . import krypto
from .models import Postfach
from .provider import AusgehendeMail, MailFehler, provider_fuer
from .provider.graph import STUECK, token_cache_leeren
from .testhilfen import FakeGraph, FakeSmtp, mail_lesen


class PostfachBasis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.admin = get_user_model().objects.create_superuser("mailadmin", password="x")
        cls.smtp = Postfach.objects.create(
            name="Buchhaltung", absender_adresse="buchhaltung@pyron.de", absender_name="PYRON Buchhaltung",
            smtp_host="smtp.example.de", benutzer="buchhaltung@pyron.de", passwort="geheim",
            imap_host="imap.example.de", fuer_empfang=True, standard=True, bcc_kopie="archiv@pyron.de")
        cls.m365 = Postfach.objects.create(
            name="Rechnungen M365", anbindung=Postfach.Anbindung.M365_GRAPH, absender_adresse="rechnung@pyron.de",
            tenant_id="11111111-2222-3333-4444-555555555555", client_id="app-id", client_secret="graph-geheim",
            ordner="Inbox", zielordner="Inbox/ERP/Verarbeitet", fehlerordner="Inbox/ERP/Fehler", fuer_empfang=True)

    def setUp(self):
        FakeSmtp.zuruecksetzen()
        FakeGraph.zuruecksetzen()
        token_cache_leeren()
        for ziel, ersatz in (("apps.postfach.provider.smtp_imap.smtplib.SMTP", FakeSmtp),
                             ("apps.postfach.provider.smtp_imap.smtplib.SMTP_SSL", FakeSmtp),
                             ("apps.postfach.provider.graph.requests.Session", FakeGraph)):
            p = mock.patch(ziel, ersatz)
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def mail(**kw):
        werte = {"an": ["kunde@example.com"], "betreff": "Rechnung RE-1", "text": "Hallo",
                 "message_id": "<test-1@pyron.de>"}
        werte.update(kw)
        return AusgehendeMail(**werte)


class VerschluesselungTests(PostfachBasis):
    def test_geheimnisse_verschluesselt_in_der_datenbank(self):
        with connection.cursor() as cur:
            cur.execute("SELECT passwort, client_secret FROM postfach_postfach WHERE id IN (%s, %s) ORDER BY id",
                        [self.smtp.pk, self.m365.pk])
            (pw, _), (_, secret) = cur.fetchall()
        self.assertTrue(pw.startswith(krypto.PRAEFIX))
        self.assertNotIn("geheim", pw)
        self.assertNotIn("graph-geheim", secret)
        self.assertEqual(Postfach.objects.get(pk=self.smtp.pk).passwort, "geheim")
        self.assertNotIn("geheim", repr(self.smtp.konfig()))  # nicht in Logs/Tracebacks

    def test_eigener_schluessel_und_rotation(self):
        from cryptography.fernet import Fernet

        alt, neu = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        with self.settings(ERP_MAIL_SCHLUESSEL=alt):
            wert = krypto.verschluesseln("s3cr3t")
        with self.settings(ERP_MAIL_SCHLUESSEL=f"{neu},{alt}"):
            self.assertEqual(krypto.entschluesseln(wert), "s3cr3t")
        with self.settings(ERP_MAIL_SCHLUESSEL=neu), self.assertLogs("apps.postfach.krypto", "WARNING") as log:
            self.assertEqual(krypto.entschluesseln(wert), "")
        self.assertNotIn("s3cr3t", "".join(log.output))

    def test_geheimnis_aus_umgebungsvariable_hat_vorrang(self):
        pf = Postfach(name="x", absender_adresse="a@b.de", passwort="db", geheimnis_env="ERP_TEST_MAIL_PW")
        with mock.patch.dict("os.environ", {"ERP_TEST_MAIL_PW": "aus-env"}):
            self.assertEqual(pf.konfig().smtp_passwort, "aus-env")
        self.assertEqual(pf.konfig().smtp_passwort, "db")


class SmtpImapTests(PostfachBasis):
    def test_versand_starttls_mit_anhang_und_bcc(self):
        p = provider_fuer(self.smtp)
        mid = p.senden(self.mail(cc=["chef@example.com"], bcc=["archiv@pyron.de"],
                                 anhaenge=[("RE-1.pdf", b"%PDF-1.7 test", "application/pdf")],
                                 kopfzeilen={"X-PYRON-Beleg": "RECHNUNG:1"}))
        self.assertEqual(mid, "<test-1@pyron.de>")
        verbindung = FakeSmtp.instanzen[0]
        self.assertTrue(verbindung.tls)
        self.assertIsNotNone(verbindung.context)  # Zertifikatsprüfung
        self.assertEqual(verbindung.angemeldet, "buchhaltung@pyron.de")
        g = FakeSmtp.gesendet[0]
        self.assertEqual(g["an"], ["kunde@example.com", "chef@example.com", "archiv@pyron.de"])
        msg = mail_lesen(g["roh"])
        self.assertIsNone(msg["Bcc"])
        self.assertEqual(msg["Message-ID"], "<test-1@pyron.de>")
        self.assertEqual(msg["X-PYRON-Beleg"], "RECHNUNG:1")
        self.assertIn("PYRON Buchhaltung", msg["From"])
        self.assertEqual([a.get_filename() for a in msg.iter_attachments()], ["RE-1.pdf"])

    def test_fehlerklassen(self):
        p = provider_fuer(self.smtp)
        FakeSmtp.fehler = smtplib.SMTPRecipientsRefused({"x@y.de": (550, b"unbekannt")})
        with self.assertRaises(MailFehler) as ctx:
            p.senden(self.mail())
        self.assertFalse(ctx.exception.voruebergehend)
        FakeSmtp.fehler = smtplib.SMTPServerDisconnected("weg")
        with self.assertRaises(MailFehler) as ctx:
            p.senden(self.mail())
        self.assertTrue(ctx.exception.voruebergehend)
        FakeSmtp.fehler = None
        with mock.patch.object(FakeSmtp, "passwort", "anders"), self.assertRaisesMessage(MailFehler, "Anmeldung"):
            p.senden(self.mail())

    def test_ssl_verbindungstest(self):
        from apps.dms.tests import FakeImap

        FakeImap.postfach, FakeImap.instanzen = {"INBOX": {}}, []
        self.smtp.smtp_sicherheit, self.smtp.smtp_port = "SSL", 465
        with mock.patch("apps.postfach.provider.smtp_imap.imaplib.IMAP4_SSL", FakeImap):
            ergebnisse = provider_fuer(self.smtp).verbindungstest()
        self.assertTrue(all(e.ok for e in ergebnisse), ergebnisse)
        self.assertEqual([e.bereich for e in ergebnisse], ["Versand", "Empfang"])
        self.assertIsNotNone(FakeImap.instanzen[0].ssl_context)
        self.smtp.smtp_host = "unerreichbar"
        with mock.patch("apps.postfach.provider.smtp_imap.imaplib.IMAP4_SSL", FakeImap):
            versand = provider_fuer(self.smtp).verbindungstest(empfang=False)
        self.assertFalse(versand[0].ok)
        self.assertIn("unerreichbar", versand[0].meldung)


class GraphTests(PostfachBasis):
    def setUp(self):
        super().setUp()
        FakeGraph.postfach("rechnung@pyron.de")

    def test_sendmail_inline_und_token_cache(self):
        p = provider_fuer(self.m365)
        p.senden(self.mail(anhaenge=[("RE-1.pdf", b"%PDF-1.7", "application/pdf")],
                           kopfzeilen={"X-PYRON-Beleg": "RECHNUNG:1"}))
        provider_fuer(self.m365).senden(self.mail(message_id="<test-2@pyron.de>"))
        self.assertEqual(FakeGraph.token_nr, 1)  # Token wird zwischengespeichert
        token = FakeGraph.anfragen[0]
        self.assertEqual(token["data"]["grant_type"], "client_credentials")
        self.assertEqual(token["data"]["scope"], "https://graph.microsoft.com/.default")
        self.assertIn("/11111111-2222-3333-4444-555555555555/oauth2/v2.0/token", token["url"])
        n = FakeGraph.gesendet[0]["message"]
        self.assertEqual(n["internetMessageId"], "<test-1@pyron.de>")
        self.assertEqual(n["toRecipients"], [{"emailAddress": {"address": "kunde@example.com"}}])
        self.assertEqual(n["attachments"][0]["name"], "RE-1.pdf")
        self.assertEqual(n["internetMessageHeaders"], [{"name": "X-PYRON-Beleg", "value": "RECHNUNG:1"}])
        self.assertTrue(FakeGraph.gesendet[0]["saveToSentItems"])

    def test_grosser_anhang_ueber_upload_session(self):
        gross = b"%PDF" + b"0" * (STUECK + 10)
        provider_fuer(self.m365).senden(self.mail(anhaenge=[("klein.pdf", b"%PDF", "application/pdf"),
                                                            ("gross.pdf", gross, "application/pdf")]))
        self.assertEqual(FakeGraph.gesendet[0]["anhaenge"], ["klein.pdf", "gross.pdf"])
        puts = [a for a in FakeGraph.anfragen if a["methode"] == "PUT"]
        self.assertEqual(len(puts), 2)  # > 3,125 MiB → zwei Stücke
        self.assertNotIn("Authorization", puts[0]["headers"])
        self.assertTrue(puts[-1]["headers"]["Content-Range"].endswith(f"/{len(gross)}"))

    def test_abgelaufenes_token_wird_erneuert_und_fehler_verstaendlich(self):
        p = provider_fuer(self.m365)
        p.senden(self.mail())
        FakeGraph.abgelaufen.add("token-1")
        p.senden(self.mail())
        self.assertEqual(FakeGraph.token_nr, 2)
        FakeGraph.verboten.add("sendMail")
        with self.assertRaisesMessage(MailFehler, "Mail.Send"):
            p.senden(self.mail())
        self.m365.client_secret = "falsch"
        token_cache_leeren()
        with self.assertRaisesMessage(MailFehler, "invalid_client") as ctx:
            provider_fuer(self.m365).senden(self.mail())
        self.assertNotIn("falsch", str(ctx.exception))

    def test_verbindungstest(self):
        ergebnisse = provider_fuer(self.m365).verbindungstest()
        self.assertTrue(all(e.ok for e in ergebnisse), ergebnisse)
        self.assertEqual([e.bereich for e in ergebnisse], ["Anmeldung", "Postfach", "Empfang", "Versand"])
        self.m365.graph_postfach = "fremd@pyron.de"
        ergebnisse = provider_fuer(self.m365).verbindungstest()
        self.assertFalse(ergebnisse[1].ok)


class OberflaechenTests(PostfachBasis):
    def test_anlegen_ohne_rueckanzeige_des_passworts(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("postfach:postfach_bearbeiten", args=[self.smtp.pk]))
        self.assertContains(r, "leer lassen, um den Wert zu behalten")
        self.assertNotContains(r, "geheim\"")
        daten = {"name": "Buchhaltung", "anbindung": "SMTP_IMAP", "aktiv": "on", "fuer_versand": "on",
                 "standard": "on", "absender_adresse": "buchhaltung@pyron.de", "smtp_host": "smtp.neu.de",
                 "smtp_port": "587", "smtp_sicherheit": "STARTTLS", "benutzer": "buchhaltung@pyron.de",
                 "passwort": "", "imap_port": "993", "imap_sicherheit": "SSL", "ordner": "INBOX",
                 "empfang_art": "ER", "max_mails": "50", "timeout": "60"}
        r = self.client.post(reverse("postfach:postfach_bearbeiten", args=[self.smtp.pk]), daten)
        self.assertRedirects(r, reverse("postfach:postfaecher"))
        pf = Postfach.objects.get(pk=self.smtp.pk)
        self.assertEqual((pf.smtp_host, pf.passwort), ("smtp.neu.de", "geheim"))  # Passwort behalten
        r = self.client.post(reverse("postfach:postfach_neu"), {**daten, "name": "Zweites", "passwort": "pw2"})
        self.assertRedirects(r, reverse("postfach:postfaecher"))
        self.assertEqual(Postfach.objects.get(name="Zweites").passwort, "pw2")
        self.assertEqual(Postfach.objects.filter(standard=True).get().name, "Zweites")  # Standard umgesetzt

    def test_m365_pflichtfelder(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("postfach:postfach_neu"), {
            "name": "M", "anbindung": "M365_GRAPH", "fuer_versand": "on", "absender_adresse": "m@pyron.de",
            "smtp_port": "587", "smtp_sicherheit": "STARTTLS", "imap_port": "993", "imap_sicherheit": "SSL",
            "ordner": "Inbox", "empfang_art": "ER", "max_mails": "50", "timeout": "60"})
        self.assertContains(r, "Für Microsoft 365 erforderlich")

    def test_verbindungstest_in_der_oberflaeche(self):
        FakeGraph.postfach("rechnung@pyron.de")
        self.client.force_login(self.admin)
        r = self.client.post(reverse("postfach:postfach_test", args=[self.m365.pk]),
                             {"testmail_an": "it@pyron.de"}, follow=True)
        self.assertContains(r, "OAuth2-Token")
        self.assertContains(r, "Testmail an it@pyron.de gesendet")
        pf = Postfach.objects.get(pk=self.m365.pk)
        self.assertTrue(pf.letzter_test_ok)
        self.assertNotIn("graph-geheim", pf.letzter_test_meldung)
        self.assertEqual(FakeGraph.gesendet[0]["message"]["toRecipients"][0]["emailAddress"]["address"],
                         "it@pyron.de")

    def test_rechte(self):
        vertrieb = get_user_model().objects.create_user("vk", password="x")
        Rolle.objects.get(name="Vertrieb").benutzer.add(vertrieb)
        self.client.force_login(vertrieb)
        self.assertEqual(self.client.get(reverse("postfach:postfach_neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("postfach:postfach_test", args=[self.smtp.pk])).status_code, 403)


@override_settings(ERP_MAIL_GRAPH_BASIS="https://graph.microsoft.com/v1.0")
class ProviderRegistryTests(PostfachBasis):
    def test_unbekannte_anbindung(self):
        from .provider.base import PostfachKonfig

        with self.assertRaises(MailFehler):
            provider_fuer(PostfachKonfig(anbindung="GIBTSNICHT"))
