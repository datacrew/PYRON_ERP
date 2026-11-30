"""Tests Belegversand: Vorlagen, Empfängervorschlag, ZUGFeRD-Anhang, Protokoll (unveränderbar), Wiederholung,
Sammelversand Mahnlauf, Oberfläche und Rechte. SMTP und Graph sind gemockt."""
import io
import shutil
import smtplib
import tempfile
from datetime import date, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import DatabaseError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from apps.belege.models import Beleg
from apps.core.models import Modul, Recht, Rolle
from apps.stammdaten.models import Geschaeftspartner

from . import versand as V
from .models import EmailVorlage, Postfach, Versand
from .provider.graph import token_cache_leeren
from .testhilfen import FakeGraph, FakeSmtp, mail_lesen

MEDIA = tempfile.mkdtemp(prefix="erp-mail-test-")


@override_settings(MEDIA_ROOT=MEDIA)
class VersandBasis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = get_user_model().objects.get(username="admin")
        cls.pf = Postfach.objects.create(
            name="Buchhaltung", absender_adresse="buchhaltung@pyron.de", absender_name="PYRON Buchhaltung",
            smtp_host="smtp.example.de", benutzer="buchhaltung@pyron.de", passwort="geheim", standard=True,
            bcc_kopie="archiv@pyron.de")
        cls.rechnung = Beleg.objects.filter(belegart="RECHNUNG", status="FESTGESCHRIEBEN").order_by("pk").first()
        p = cls.rechnung.partner
        p.email, p.email_rechnung = "info@kunde.example", "rechnung@kunde.example"
        p.save()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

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

    def senden(self, objekt=None, **kw):
        q = V.quelle_fuer(objekt or self.rechnung)
        v = V.vorschlag(q, self.admin)
        werte = {"an": v["an"], "betreff": v["betreff"], "text": v["text"], "benutzer": self.admin}
        werte.update(kw)
        return V.senden(q, **werte)


class VorlagenTests(VersandBasis):
    def test_standardvorlagen_und_platzhalter(self):
        self.assertTrue(EmailVorlage.objects.filter(belegart="RECHNUNG").exists())
        self.assertTrue(EmailVorlage.objects.filter(belegart__isnull=True).exists())  # Rückfallvorlage
        v = V.vorschlag(V.quelle_fuer(self.rechnung), self.admin)
        self.assertEqual(v["an"], "rechnung@kunde.example")  # Rechnungsadresse vor allgemeiner Adresse
        self.assertEqual(v["betreff"].split(" – ")[0], f"Rechnung {self.rechnung.nummer}")
        self.assertIn(V._geld(self.rechnung.summe_brutto), v["text"])  # deutsches Format, z. B. 6.747,30 EUR
        self.assertIn("ZUGFeRD", v["text"])
        self.assertEqual(v["postfach"], self.pf)
        self.assertIn(("info@kunde.example", "Allgemein"), v["adressen"])

    def test_ungueltige_vorlage_und_kein_include(self):
        vorlage = EmailVorlage(belegart="LIEFERSCHEIN", betreff="{% if %}", text="ok")
        with self.assertRaises(ValidationError) as ctx:
            vorlage.full_clean(validate_unique=False)
        self.assertIn("betreff", ctx.exception.message_dict)
        with self.assertRaises(V.VorlageFehler):
            V.rendern('{% include "base.html" %}', {})
        self.assertEqual(V.rendern("{{ nummer }}<b>", {"nummer": "RE&1"}), "RE&1<b>")  # Klartext, kein Escaping

    def test_adressen_pruefung(self):
        self.assertEqual(V.adressen("a@b.de; A@b.de,\nc@d.de"), ["a@b.de", "c@d.de"])
        with self.assertRaises(ValidationError):
            V.adressen("kein-mail")


class SendenTests(VersandBasis):
    def test_rechnung_mit_zugferd_und_protokoll(self):
        from apps.vertrieb.erechnung import xml_aus_pdf

        v = self.senden(cc="chef@kunde.example")
        self.assertEqual(v.status, Versand.Status.GESENDET, v.fehler)
        self.assertIsNotNone(v.gesendet_am)
        self.assertEqual((v.belegart, v.belegnummer, v.partner), ("RECHNUNG", self.rechnung.nummer,
                                                                 self.rechnung.partner))
        self.assertEqual(v.bcc, "archiv@pyron.de")  # automatische Kopie des Postfachs
        self.assertEqual(v.benutzer, self.admin)
        g = FakeSmtp.gesendet[0]
        self.assertEqual(g["an"], ["rechnung@kunde.example", "chef@kunde.example", "archiv@pyron.de"])
        msg = mail_lesen(g["roh"])
        self.assertEqual(msg["Message-ID"], v.message_id)
        self.assertEqual(msg["X-PYRON-Beleg"], f"RECHNUNG:{self.rechnung.nummer}")
        anhang = next(msg.iter_attachments())
        pdf = anhang.get_content()
        name, xml = xml_aus_pdf(pdf)
        self.assertEqual(name, "factur-x.xml")
        self.assertIn(self.rechnung.nummer.encode(), xml)
        import hashlib

        self.assertEqual(v.anhaenge[0]["sha256"], hashlib.sha256(pdf).hexdigest())
        self.assertEqual(list(V.protokoll_fuer(self.rechnung)), [v])

    def test_nur_festgeschriebene_belege(self):
        entwurf = Beleg.objects.create(belegart="ANGEBOT", partner=self.rechnung.partner)
        with self.assertRaisesMessage(V.VersandFehler, "festschreiben"):
            self.senden(entwurf)
        partner = Geschaeftspartner.objects.exclude(pk=self.rechnung.partner_id).filter(
            belege__status="FESTGESCHRIEBEN").first()
        Geschaeftspartner.objects.filter(pk=partner.pk).update(email="", email_rechnung="")
        partner.ansprechpartner.update(email="")
        partner.refresh_from_db()  # partner.belege setzt beleg.partner auf diese (sonst veraltete) Instanz
        beleg = partner.belege.filter(status="FESTGESCHRIEBEN").first()
        with self.assertRaisesMessage(V.VersandFehler, "Keine Empfängeradresse"):
            self.senden(beleg)
        self.assertFalse(Versand.objects.exists())

    def test_angebot_archiv_pdf_unveraendert(self):
        beleg = Beleg.objects.filter(status="FESTGESCHRIEBEN").exclude(belegart__in=["RECHNUNG", "GUTSCHRIFT"]) \
            .exclude(pdf="").first()
        if beleg is None:
            self.skipTest("Demodaten ohne festgeschriebenen Nicht-Rechnungsbeleg")
        Geschaeftspartner.objects.filter(pk=beleg.partner_id).update(email="kunde@example.com")
        beleg.partner.refresh_from_db()
        v = self.senden(beleg)
        self.assertEqual(v.status, Versand.Status.GESENDET, v.fehler)
        self.assertEqual(v.anhaenge[0]["sha256"], beleg.pdf_pruefsumme)  # exakt das archivierte Original

    def test_bestellung_ueber_microsoft_graph(self):
        from apps.einkauf.models import Bestellung

        m365 = Postfach.objects.create(
            name="Einkauf M365", anbindung="M365_GRAPH", absender_adresse="einkauf@pyron.de",
            tenant_id="t-1", client_id="c-1", client_secret="graph-geheim")
        FakeGraph.postfach("einkauf@pyron.de")
        b = Bestellung.objects.filter(typ="BESTELLUNG").exclude(status__in=["ENTWURF", "STORNIERT"]).first()
        Geschaeftspartner.objects.filter(pk=b.lieferant_id).update(email="vertrieb@lieferant.example")
        b.lieferant.refresh_from_db()
        v = self.senden(b, postfach=m365)
        self.assertEqual(v.status, Versand.Status.GESENDET, v.fehler)
        n = FakeGraph.gesendet[0]["message"]
        self.assertEqual(n["toRecipients"][0]["emailAddress"]["address"], "vertrieb@lieferant.example")
        self.assertTrue(n["subject"].startswith(f"Bestellung {b.nummer}"))
        self.assertEqual(n["attachments"][0]["contentType"], "application/pdf")
        self.assertEqual(n["internetMessageId"], v.message_id)


class ProtokollTests(VersandBasis):
    def test_fehler_wiederholung_und_unveraenderbarkeit(self):
        FakeSmtp.fehler = smtplib.SMTPServerDisconnected("Verbindung verloren")
        v1 = self.senden()
        self.assertEqual(v1.status, Versand.Status.FEHLER)
        self.assertTrue(v1.voruebergehend)
        self.assertIn("Verbindung verloren", v1.fehler)
        # unveränderbar
        for aenderung in ({"an": "boese@example.com"}, {"status": "GESENDET"}):
            with self.assertRaises(DatabaseError), transaction.atomic():
                Versand.objects.filter(pk=v1.pk).update(**aenderung)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Versand.objects.filter(pk=v1.pk).delete()
        # Wiederholung: neuer Datensatz, Verweis auf Fehlversuch
        FakeSmtp.fehler = None
        v2 = V.wiederholen(v1, self.admin)
        self.assertEqual((v2.status, v2.versuch, v2.wiederholung_von), (Versand.Status.GESENDET, 2, v1))
        self.assertNotEqual(v1.message_id, v2.message_id)
        self.assertEqual((v2.an, v2.betreff, v2.bcc), (v1.an, v1.betreff, v1.bcc))
        v1.refresh_from_db()
        self.assertEqual(v1.status, Versand.Status.FEHLER)
        with self.assertRaises(V.VersandFehler):
            V.wiederholen(v1, self.admin)  # nur einmal wiederholbar

    def test_automatische_wiederholung_command(self):
        FakeSmtp.fehler = smtplib.SMTPServerDisconnected("weg")
        v1 = self.senden()
        FakeSmtp.fehler = smtplib.SMTPRecipientsRefused({"x@y.de": (550, b"unbekannt")})
        endgueltig = self.senden()
        self.assertFalse(endgueltig.voruebergehend)
        out = io.StringIO()
        call_command("mail_versand_wiederholen", stdout=out)  # Wartezeit 10 min noch nicht erreicht
        self.assertIn("0 Wiederholung", out.getvalue())
        FakeSmtp.fehler = smtplib.SMTPServerDisconnected("immer noch weg")
        spaeter = timezone.now() + timedelta(minutes=11)
        with mock.patch("apps.postfach.versand.timezone.now", return_value=spaeter):
            call_command("mail_versand_wiederholen", stdout=out)
            call_command("mail_versand_wiederholen", "--wartezeit", "0", stdout=out)
            call_command("mail_versand_wiederholen", "--wartezeit", "0", stdout=out)
        kette = Versand.objects.filter(belegnummer=self.rechnung.nummer, an=v1.an).exclude(pk=endgueltig.pk)
        self.assertEqual(sorted(kette.values_list("versuch", flat=True)), [1, 2, 3])  # max. 3 Versuche
        self.assertFalse(Versand.objects.filter(wiederholung_von=endgueltig).exists())  # 550 nicht wiederholt
        self.assertEqual(kette.get(versuch=3).benutzer_name, "System (automatischer Wiederholversuch)")


class MahnlaufTests(VersandBasis):
    def test_sammelversand(self):
        from apps.fibu import mahnwesen as MW

        bh = get_user_model().objects.get(username="buchhaltung")
        lauf = MW.vorschlag(date(2026, 11, 20), bh)
        m = lauf.mahnungen.get()
        self.client.force_login(self.admin)
        r = self.client.post(reverse("postfach:mahnlauf_senden", args=[lauf.pk]), follow=True)
        self.assertContains(r, "erst nach dem Ausführen")
        MW.ausfuehren(lauf, bh)
        Geschaeftspartner.objects.filter(pk=m.partner_id).update(email_rechnung="buchhaltung@weber.example")
        r = self.client.post(reverse("postfach:mahnlauf_senden", args=[lauf.pk]), follow=True)
        self.assertContains(r, "1 gesendet, 0 fehlgeschlagen")
        v = Versand.objects.get(belegart="MAHNUNG")
        self.assertEqual((v.sammelversand, v.an, v.status), (lauf.nummer, "buchhaltung@weber.example", "GESENDET"))
        msg = mail_lesen(FakeSmtp.gesendet[0]["roh"])
        self.assertIn(m.stufe.bezeichnung, msg["Subject"])
        self.assertTrue(next(msg.iter_attachments()).get_filename().startswith("Mahnung_"))
        self.assertContains(r, "Gesendet")  # Status je Mahnung auf der Laufseite
        r = self.client.post(reverse("postfach:mahnlauf_senden", args=[lauf.pk]), follow=True)
        self.assertContains(r, "0 gesendet, 0 fehlgeschlagen, 0 ohne E-Mail-Adresse, 1 bereits versendet")


class OberflaecheTests(VersandBasis):
    def test_senden_formular_und_versandstatus(self):
        self.client.force_login(self.admin)
        url = reverse("postfach:senden", args=["beleg", self.rechnung.pk])
        r = self.client.get(url)
        self.assertContains(r, "rechnung@kunde.example")
        self.assertContains(r, "ZUGFeRD-PDF")
        r = self.client.post(url, {"postfach": self.pf.pk, "an": "rechnung@kunde.example, falsch", "betreff": "x",
                                   "text": "y"})
        self.assertContains(r, "Ungültige E-Mail-Adresse: falsch")
        r = self.client.post(url, {"postfach": self.pf.pk, "an": "rechnung@kunde.example", "cc": "",
                                   "bcc": "", "betreff": "Ihre Rechnung", "text": "Anbei."}, follow=True)
        self.assertRedirects(r, reverse("vertrieb:rechnung", args=[self.rechnung.pk]))
        self.assertContains(r, "an rechnung@kunde.example gesendet")
        self.assertContains(r, "Versendet am")
        v = Versand.objects.get()
        r = self.client.get(reverse("belege:detail", args=[self.rechnung.pk]))
        self.assertContains(r, escape(v.message_id))
        r = self.client.get(reverse("postfach:protokoll") + "?q=" + self.rechnung.nummer)
        self.assertContains(r, "Ihre Rechnung")
        r = self.client.get(reverse("postfach:versand", args=[v.pk]))
        self.assertContains(r, v.anhaenge[0]["sha256"])
        self.assertNotContains(r, "Erneut senden")

    def test_wiederholen_ueber_oberflaeche(self):
        FakeSmtp.fehler = smtplib.SMTPServerDisconnected("weg")
        v = self.senden()
        FakeSmtp.fehler = None
        self.client.force_login(self.admin)
        r = self.client.get(reverse("postfach:versand", args=[v.pk]))
        self.assertContains(r, "Erneut senden")
        r = self.client.post(reverse("postfach:versand_wiederholen", args=[v.pk]), follow=True)
        self.assertContains(r, "Wiederholung erfolgreich")

    def test_rechte(self):
        User = get_user_model()
        gast = User.objects.get(username="gast")
        self.client.force_login(gast)
        self.assertEqual(self.client.get(reverse("postfach:senden", args=["beleg", self.rechnung.pk])).status_code,
                         403)
        # Versandrecht ohne Leserecht im Quellmodul (vertrieb/belege) genügt nicht
        nur_mail = User.objects.create_user("nur-mail", password="x")
        rolle = Rolle.objects.create(name="Nur E-Mail")
        Recht.objects.create(rolle=rolle, modul=Modul.objects.get(code="postfach"), lesen=True, anlegen=True)
        rolle.benutzer.add(nur_mail)
        self.client.force_login(nur_mail)
        self.assertEqual(self.client.get(reverse("postfach:senden", args=["beleg", self.rechnung.pk])).status_code,
                         403)
        self.assertEqual(self.client.get(reverse("postfach:vorlage_neu")).status_code, 403)
        vertrieb = User.objects.get(username="vertrieb")
        self.client.force_login(vertrieb)
        self.assertEqual(self.client.get(reverse("postfach:senden", args=["beleg", self.rechnung.pk])).status_code,
                         200)

    def test_vorlage_bearbeiten(self):
        self.client.force_login(self.admin)
        vorlage = EmailVorlage.objects.get(belegart="ANGEBOT")
        r = self.client.post(reverse("postfach:vorlage_bearbeiten", args=[vorlage.pk]), {
            "belegart": "ANGEBOT", "aktiv": "on", "betreff": "Angebot {% if nummer %}", "text": "x"})
        self.assertContains(r, "Ungültiger Platzhalter")
        r = self.client.post(reverse("postfach:vorlage_bearbeiten", args=[vorlage.pk]), {
            "belegart": "ANGEBOT", "aktiv": "on", "betreff": "Unser Angebot {{ nummer }}", "text": "Hallo"})
        self.assertRedirects(r, reverse("postfach:vorlagen"))
