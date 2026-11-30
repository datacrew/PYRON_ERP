"""Tests Belegempfang: Abruf der Postfächer „Für Belegempfang“ (IMAP und Microsoft 365/Graph) ins DMS über das
Provider-Interface – Dublettenschutz, Kennzeichnung, Fehlerisolation je Postfach, Abruf-Schaltfläche.
IMAP und Graph sind gemockt (apps.dms.tests.FakeImap, testhilfen.FakeGraph)."""
import io
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from apps.core.models import Rolle
from apps.dms import mailabruf as MA
from apps.dms import testdaten as T
from apps.dms.models import Dokument, MailEingang
from apps.dms.tests import DmsTestBasis, FakeImap, _mail
from apps.stammdaten.models import Geschaeftspartner

from .models import Postfach
from .provider.graph import token_cache_leeren
from .testhilfen import FakeGraph

UPN = "rechnungen@pyron.de"


class EmpfangBasis(DmsTestBasis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.lieferant = Geschaeftspartner.objects.create(name="Bürobedarf Schneider GmbH", ist_lieferant=True,
                                                         email_rechnung="rechnung@schneider-buero.de")
        cls.graph = Postfach.objects.create(
            name="Rechnungseingang M365", anbindung=Postfach.Anbindung.M365_GRAPH, absender_adresse=UPN,
            tenant_id="11111111-2222-3333-4444-555555555555", client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            client_secret=FakeGraph.secret, fuer_versand=False, fuer_empfang=True, ordner="Inbox",
            zielordner="Inbox/ERP/Verarbeitet", fehlerordner="Inbox/ERP/Fehler")

    def setUp(self):
        FakeGraph.zuruecksetzen()
        FakeImap.postfach = {"INBOX": {}, "Erledigt": {}}
        FakeImap.instanzen = []
        token_cache_leeren()
        for ziel, ersatz in (("apps.postfach.provider.graph.requests.Session", FakeGraph),
                             ("apps.postfach.provider.smtp_imap.imaplib.IMAP4_SSL", FakeImap)):
            p = mock.patch(ziel, ersatz)
            p.start()
            self.addCleanup(p.stop)
        einst = self.settings(ERP_DMS_IMAP_HOST="")
        einst.enable()
        self.addCleanup(einst.disable)

    def abruf(self, *args):
        ausgabe = io.StringIO()
        call_command("dms_mailabruf", "--ohne-verarbeitung", *args, stdout=ausgabe, stderr=io.StringIO())
        return ausgabe.getvalue()


class GraphEmpfangTests(EmpfangBasis):
    def test_graph_abruf_ins_dms_mit_verschieben(self):
        pdf = T.pdf()
        pf = FakeGraph.postfach(UPN, [
            _mail(anhaenge=[("RE-2026-0815.pdf", pdf, "application/pdf")]),
            _mail(betreff="Newsletter", message_id="<n1@x.de>", von="info@x.de")])
        ausgabe = self.abruf()
        self.assertIn("Rechnungseingang M365", ausgabe)
        self.assertIn("1 übernommen (1 Dokumente)", ausgabe)
        mail = MailEingang.objects.get(message_id="<a1@schneider-buero.de>")
        self.assertEqual((mail.status, mail.anhaenge), ("UEBERNOMMEN", 1))
        self.assertEqual(mail.postfach, "Rechnungseingang M365: Inbox")
        d = mail.stapel.dokumente.get()
        self.assertEqual(d.partner, self.lieferant)  # Lieferantenzuordnung über die Rechnungs-E-Mail
        self.assertEqual(d.metadaten["email"]["message_id"], "<a1@schneider-buero.de>")
        # Kennzeichnung über Graph: gelesen + verschoben (Rechnung → Verarbeitet, ohne Anhang → Fehler)
        self.assertEqual(pf["mails"]["M1"], {**pf["mails"]["M1"], "ordner": "ID-VERARBEITET", "gelesen": True})
        self.assertEqual(pf["mails"]["M2"]["ordner"], "ID-FEHLER")
        self.assertEqual(MailEingang.objects.get(message_id="<n1@x.de>").status, "OHNE_ANHANG")
        self.graph.refresh_from_db()
        self.assertIsNotNone(self.graph.letzter_abruf_am)
        # Rohmail wurde als MIME über /$value geladen, OAuth2-Token im Kopf
        abrufe = [a for a in FakeGraph.anfragen if a["url"].endswith("/$value")]
        self.assertEqual(len(abrufe), 2)
        self.assertTrue(abrufe[0]["headers"]["Authorization"].startswith("Bearer token-"))

    def test_dublette_per_message_id_und_datei(self):
        pdf = T.pdf()
        roh = _mail(anhaenge=[("re.pdf", pdf, "application/pdf")])
        pf = FakeGraph.postfach(UPN, [roh])
        self.abruf()
        # dieselbe Mail wieder ungelesen im Posteingang und dieselbe Datei in einer neuen Mail
        pf["mails"]["M7"] = {"roh": roh, "ordner": "inbox", "gelesen": False}
        pf["mails"]["M8"] = {"roh": _mail(message_id="<a2@schneider-buero.de>",
                                          anhaenge=[("kopie.pdf", pdf, "application/pdf")]),
                             "ordner": "inbox", "gelesen": False}
        ausgabe = self.abruf()
        self.assertIn("1 bereits bekannt", ausgabe)
        self.assertEqual(Dokument.objects.count(), 1)
        self.assertIn("identisch mit", MailEingang.objects.get(message_id="<a2@schneider-buero.de>").hinweise)
        self.assertEqual(pf["mails"]["M7"]["ordner"], "ID-VERARBEITET")

    def test_trockenlauf_ohne_aenderung(self):
        pf = FakeGraph.postfach(UPN, [_mail(anhaenge=[("re.pdf", T.pdf(), "application/pdf")])])
        ausgabe = self.abruf("--trocken")
        self.assertIn("rechnung@schneider-buero.de", ausgabe)
        self.assertFalse(MailEingang.objects.exists())
        self.assertFalse(pf["mails"]["M1"]["gelesen"])
        self.assertFalse(any(a["methode"] in ("PATCH", "POST") and "graph" in a["url"] for a in FakeGraph.anfragen))


class MehrerePostfaecherTests(EmpfangBasis):
    def setUp(self):
        super().setUp()
        self.imap = Postfach.objects.create(
            name="Rechnungen IMAP", absender_adresse="eingang@pyron.de", fuer_versand=False, fuer_empfang=True,
            imap_host="imap.example.de", imap_port=993, benutzer="eingang@pyron.de", passwort="geheim",
            zielordner="Erledigt", absender_filter="@schneider-buero.de")

    def test_alle_quellen_und_fehlerisolation(self):
        FakeImap.postfach["INBOX"][1] = {"roh": _mail(message_id="<i1@schneider-buero.de>",
                                                      anhaenge=[("i.pdf", T.pdf(), "application/pdf")]),
                                         "flags": set()}
        FakeImap.postfach["INBOX"][2] = {"roh": _mail(message_id="<spam@w.de>", von="spam@werbung.de",
                                                      anhaenge=[("x.pdf", T.pdf(), "application/pdf")]),
                                         "flags": set()}
        # Graph-Postfach mit falschem Secret: Fehler darf den IMAP-Abruf nicht verhindern
        Postfach.objects.filter(pk=self.graph.pk).update(client_secret="falsch")
        FakeGraph.postfach(UPN, [])
        with self.assertRaisesMessage(CommandError, "Rechnungseingang M365"):
            self.abruf()
        self.assertEqual(MailEingang.objects.get(message_id="<i1@schneider-buero.de>").postfach,
                         "Rechnungen IMAP: INBOX")
        self.assertEqual(MailEingang.objects.get(message_id="<spam@w.de>").status, "IGNORIERT")  # Absenderfilter
        self.assertEqual(list(FakeImap.postfach["Erledigt"]), [1])
        self.assertIn("\\Seen", FakeImap.postfach["INBOX"][2]["flags"])
        self.assertIsNotNone(FakeImap.instanzen[0].ssl_context)

    def test_einzelnes_postfach_und_umgebung(self):
        FakeGraph.postfach(UPN, [])
        ausgabe = self.abruf("--postfach", "Rechnungen IMAP")
        self.assertIn("Rechnungen IMAP", ausgabe)
        self.assertNotIn("M365", ausgabe)
        self.assertEqual(FakeGraph.anfragen, [])
        with self.assertRaisesMessage(CommandError, "nicht gefunden"):
            self.abruf("--postfach", "Gibtsnicht")
        with self.assertRaisesMessage(CommandError, "nicht konfiguriert"):
            self.abruf("--postfach", "umgebung")
        Postfach.objects.update(fuer_empfang=False)
        self.assertIn("deaktiviert", self.abruf())
        with self.assertRaisesMessage(CommandError, "nicht für den Belegempfang"):
            self.abruf("--postfach", "Rechnungen IMAP")

    def test_konfiguration_aus_postfach(self):
        k = MA.konfiguration_postfach(self.imap)
        self.assertEqual((k["ordner"], k["zielordner"], k["absender"], k["art"]),
                         ("INBOX", "Erledigt", ["@schneider-buero.de"], "ER"))
        self.assertEqual(k["konfig"].imap_passwort, "geheim")
        self.assertNotIn("geheim", repr(k["konfig"]))  # Geheimnisse nie in repr/Logs
        self.assertNotEqual(k["sperre"], MA.konfigurationen(postfach="Rechnungseingang M365")[0]["sperre"])


class AbrufOberflaecheTests(EmpfangBasis):
    def test_jetzt_abrufen_und_rechte(self):
        FakeGraph.postfach(UPN, [_mail(anhaenge=[("re.pdf", T.pdf(), "application/pdf")])])
        self.client.force_login(self.user)
        r = self.client.get(reverse("postfach:postfaecher"))
        self.assertContains(r, "Jetzt abrufen")
        r = self.client.post(reverse("postfach:postfach_abruf", args=[self.graph.pk]), follow=True)
        self.assertContains(r, "1 übernommen")
        self.assertEqual(MailEingang.objects.count(), 1)
        r = self.client.get(reverse("dms:mails"))
        self.assertContains(r, "Rechnungseingang M365")
        nutzer = get_user_model().objects.create_user("bh", password="x")
        Rolle.objects.get(name="Buchhaltung").benutzer.add(nutzer)  # postfach ohne „freigeben“
        self.client.force_login(nutzer)
        self.assertEqual(self.client.post(reverse("postfach:postfach_abruf", args=[self.graph.pk])).status_code, 403)

    def test_abruf_fehler_als_meldung(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse("postfach:postfach_abruf", args=[self.graph.pk]), follow=True)
        self.assertContains(r, "unbekanntes Postfach")  # Postfach im (gemockten) Tenant unbekannt
