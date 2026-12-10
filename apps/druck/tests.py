"""Tests Druckerverwaltung & Druckaufträge (P5 Feature A1).

CUPS wird nie angesprochen: ``adapter_holen`` liefert einen Fake-Adapter, die Kommandozeile (``lp``/``lpstat``) wird
über ein gemocktes ``subprocess.run`` geprüft.
"""
import hashlib
import shutil
import subprocess
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE

from . import adapter as A
from . import services
from .models import Belegart, Drucker, Druckauftrag, DruckFehler, DruckProtokoll, Druckregel

MEDIA = tempfile.mkdtemp(prefix="erp-druck-test-")
ST = Druckauftrag.Status
PDF = b"%PDF-1.7\n% Testbeleg\n%%EOF"


class FakeAdapter(A.Adapter):
    """Druckserver-Attrappe: merkt sich gesendete Aufträge, Status und Fehler sind steuerbar."""
    name = "fake"
    beschreibung = "Test"
    verfuegbar = True

    def __init__(self):
        self.gesendet = []
        self.abgebrochen = []
        self.fehler = None
        self.auftragsstatus = (A.GESENDET, "")
        self.druckerstatus = (A.BEREIT, "idle")

    def drucken(self, warteschlange, daten, titel, opt):
        if self.fehler:
            raise A.AdapterFehler(self.fehler)
        self.gesendet.append({"warteschlange": warteschlange, "daten": daten, "titel": titel, "opt": opt})
        return f"{warteschlange}-{len(self.gesendet)}"

    def drucker_status(self, warteschlange):
        return self.druckerstatus

    def drucker_liste(self):
        return [{"name": "Versand_Laser", "status": A.BEREIT, "text": "idle", "beschreibung": "vorhanden"},
                {"name": "Neu_Laser", "status": A.BEREIT, "text": "idle", "beschreibung": "Büro 2"}]

    def auftrag_status(self, warteschlange, auftrag_id):
        return self.auftragsstatus

    def abbrechen(self, auftrag_id):
        self.abgebrochen.append(auftrag_id)


@override_settings(MEDIA_ROOT=MEDIA, ERP_DRUCK_SOFORT="ja")
class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        from apps.stammdaten.models import Geschaeftspartner

        U = get_user_model()
        cls.admin = U.objects.create_superuser("dr_admin", "dra@example.invalid", "geheim12345")

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, f"{name}@example.invalid", "geheim12345")
            if rolle:
                Rolle.objects.get(name=rolle).benutzer.add(u)
            return u

        cls.vertrieb = benutzer("dr_vertrieb", "Vertrieb")
        cls.vertrieb2 = benutzer("dr_vertrieb2", "Vertrieb")
        cls.leser = benutzer("dr_leser", "Nur Lesen")
        cls.ohne = benutzer("dr_ohne")
        cls.kunde = Geschaeftspartner.objects.create(name="Druck Test GmbH", ist_kunde=True)
        cls.laser = Drucker.objects.create(name="Versand Laser", warteschlange="Versand_Laser", schacht="Tray2")
        cls.buero = Drucker.objects.create(name="Büro", warteschlange="Buero", papierformat="A4", duplex=True)
        cls.zebra = Drucker.objects.create(name="Zebra", warteschlange="Zebra_ZPL", raw=True,
                                           papierformat="Custom.100x50mm")
        Druckregel.objects.create(belegart=Belegart.SONSTIGE, drucker=cls.buero)
        Druckregel.objects.create(belegart=Belegart.RECHNUNG, drucker=cls.laser, kopien=2, schacht="Tray1")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.fake = FakeAdapter()
        p = mock.patch("apps.druck.adapter.adapter_holen", return_value=self.fake)
        p.start()
        self.addCleanup(p.stop)

    def beleg(self, belegart="RECHNUNG"):
        from apps.belege.models import Beleg, BelegPosition

        b = Beleg.objects.create(belegart=belegart, partner=self.kunde, erstellt_von=self.admin)
        BelegPosition.objects.create(beleg=b, bezeichnung="Montage", menge=1, einzelpreis=Decimal("100"),
                                     steuersatz=Decimal("19"))
        b.berechne_summen()
        b.save()
        return b

    def auftrag(self, benutzer=None, drucker=None, **kw):
        return services.auftrag_anlegen(daten=kw.pop("daten", PDF), dateiname=kw.pop("dateiname", "test.pdf"),
                                        titel=kw.pop("titel", "Test"), belegart=kw.pop("belegart", Belegart.RECHNUNG),
                                        benutzer=benutzer or self.admin, drucker=drucker, **kw)


class RegelTests(Basis):
    def test_aufloesung_benutzer_vor_standard_vor_sonstige(self):
        self.assertEqual(services.regel_fuer(Belegart.RECHNUNG, self.vertrieb).drucker, self.laser)
        self.assertEqual(services.regel_fuer(Belegart.LIEFERSCHEIN, self.vertrieb).drucker, self.buero)
        Druckregel.objects.create(belegart=Belegart.RECHNUNG, benutzer=self.vertrieb, drucker=self.buero)
        self.assertEqual(services.regel_fuer(Belegart.RECHNUNG, self.vertrieb).drucker, self.buero)
        self.assertEqual(services.regel_fuer(Belegart.RECHNUNG, self.vertrieb2).drucker, self.laser)
        # Benutzerregel für „Sonstige“ schlägt nicht die Standardregel der passenden Belegart
        Druckregel.objects.create(belegart=Belegart.SONSTIGE, benutzer=self.vertrieb2, drucker=self.zebra)
        self.assertEqual(services.regel_fuer(Belegart.RECHNUNG, self.vertrieb2).drucker, self.laser)

    def test_inaktiver_drucker_wird_ignoriert(self):
        Drucker.objects.filter(pk=self.laser.pk).update(aktiv=False)
        self.assertEqual(services.regel_fuer(Belegart.RECHNUNG).drucker, self.buero)
        Drucker.objects.filter(pk=self.buero.pk).update(aktiv=False)
        self.assertIsNone(services.regel_fuer(Belegart.RECHNUNG))
        with self.assertRaisesMessage(DruckFehler, "kein Standarddrucker"):
            self.auftrag()

    def test_regel_eindeutig(self):
        from django.db import IntegrityError

        with self.assertRaises(IntegrityError), transaction.atomic():
            Druckregel.objects.create(belegart=Belegart.RECHNUNG, drucker=self.buero)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Druckregel.objects.create(belegart=Belegart.ETIKETT, drucker=self.buero, kopien=0)


class AuftragTests(Basis):
    def test_anlegen_und_senden_mit_regel(self):
        a = self.auftrag(self.vertrieb)
        self.assertEqual(a.status, ST.GESENDET)
        self.assertEqual(a.drucker, self.laser)
        self.assertEqual((a.kopien, a.schacht, a.papierformat), (2, "Tray1", "A4"))
        self.assertEqual(a.cups_auftrag, "Versand_Laser-1")
        self.assertEqual(a.pruefsumme, hashlib.sha256(PDF).hexdigest())
        self.assertEqual(a.versuche, 1)
        self.assertIsNotNone(a.job_id)
        self.assertEqual(a.erstellt_von, self.vertrieb)
        gesendet = self.fake.gesendet[0]
        self.assertEqual(gesendet["daten"], PDF)
        self.assertEqual(gesendet["opt"], {"copies": "2", "media": "A4", "InputSlot": "Tray1", "sides": "one-sided"})
        aktionen = list(a.protokoll.order_by("pk").values_list("aktion", flat=True))
        self.assertEqual(aktionen, [DruckProtokoll.Aktion.ANGELEGT, DruckProtokoll.Aktion.GESENDET])
        self.assertEqual(a.protokoll.first().benutzer, self.vertrieb)

    def test_expliziter_drucker_kopien_schacht(self):
        a = self.auftrag(drucker=self.buero, kopien=3, schacht="Tray3")
        self.assertEqual((a.drucker, a.kopien, a.schacht), (self.buero, 3, "Tray3"))
        self.assertEqual(self.fake.gesendet[0]["opt"]["sides"], "two-sided-long-edge")
        b = self.auftrag(drucker=self.laser)
        self.assertEqual((b.kopien, b.schacht), (1, "Tray2"))  # ohne Regel: Schacht des Druckers

    def test_kopien_grenzen(self):
        for k in (0, 100, -1):
            with self.subTest(kopien=k), self.assertRaisesMessage(DruckFehler, "zwischen 1 und 99"):
                self.auftrag(drucker=self.buero, kopien=k)
        self.assertEqual(self.auftrag(drucker=self.buero, kopien=99).kopien, 99)

    def test_leere_datei_und_inaktiver_drucker(self):
        with self.assertRaisesMessage(DruckFehler, "leer"):
            self.auftrag(daten=b"")
        Drucker.objects.filter(pk=self.buero.pk).update(aktiv=False)
        self.buero.refresh_from_db()
        with self.assertRaisesMessage(DruckFehler, "deaktiviert"):
            self.auftrag(drucker=self.buero)

    def test_adapterfehler_setzt_fehler(self):
        self.fake.fehler = "Warteschlange existiert nicht"
        a = self.auftrag()
        self.assertEqual(a.status, ST.FEHLER)
        self.assertIn("Warteschlange existiert nicht", a.fehler)
        self.assertTrue(a.wiederholbar)
        self.assertTrue(a.protokoll.filter(aktion=DruckProtokoll.Aktion.FEHLER).exists())
        from apps.jobs.models import Job

        self.assertEqual(a.job.status, Job.Status.FEHLER)

    @override_settings(ERP_DRUCK_SOFORT="nein")
    def test_manipulierte_druckdatei(self):
        a = self.auftrag()
        self.assertEqual(a.status, ST.WARTEND)
        with open(a.datei.path, "wb") as f:
            f.write(b"%PDF- manipuliert")
        services.senden(a.pk)
        a.refresh_from_db()
        self.assertEqual(a.status, ST.FEHLER)
        self.assertIn("Prüfsumme", a.fehler)
        self.assertEqual(self.fake.gesendet, [])

    @override_settings(ERP_DRUCK_SOFORT="nein")
    def test_versand_ueber_job_queue(self):
        from apps.jobs import queue

        a = self.auftrag()
        self.assertEqual((a.status, a.job.typ, a.job.parameter), (ST.WARTEND, "druck.senden", {"auftrag": a.pk}))
        queue.sofort_ausfuehren(a.job)
        a.refresh_from_db()
        self.assertEqual(a.status, ST.GESENDET)
        # Zweiter Lauf sendet nicht doppelt
        self.assertTrue(services.senden(a.pk)["uebersprungen"])
        self.assertEqual(len(self.fake.gesendet), 1)

    def test_status_abgleich(self):
        a = self.auftrag()
        services.status_abgleichen(a)
        a.refresh_from_db()
        self.assertEqual(a.status, ST.GESENDET)  # CUPS meldet noch „in Arbeit“
        self.fake.auftragsstatus = (A.GEDRUCKT, "")
        self.assertEqual(services.offene_abgleichen(), {"geprueft": 1, "abgeschlossen": 1})
        a.refresh_from_db()
        self.assertEqual(a.status, ST.GEDRUCKT)
        self.assertIsNotNone(a.abgeschlossen_am)
        self.assertTrue(a.protokoll.filter(aktion=DruckProtokoll.Aktion.GEDRUCKT).exists())
        b = self.auftrag()
        self.fake.auftragsstatus = (A.FEHLER, "Papierstau")
        services.status_abgleichen(b)
        b.refresh_from_db()
        self.assertEqual((b.status, b.fehler), (ST.FEHLER, "Papierstau"))

    def test_status_job_zeitplan(self):
        from apps.jobs import queue
        from apps.jobs.models import Zeitplan

        queue.standard_zeitplaene_anlegen()
        self.assertTrue(Zeitplan.objects.filter(typ="druck.status").exists())
        a = self.auftrag()
        self.fake.auftragsstatus = (A.GEDRUCKT, "")
        job, _ = queue.einreihen("druck.status", {})
        queue.sofort_ausfuehren(job)
        a.refresh_from_db()
        self.assertEqual(a.status, ST.GEDRUCKT)

    def test_wiederholen(self):
        a = self.auftrag()
        with self.assertRaisesMessage(DruckFehler, "Nur fehlgeschlagene"):
            services.wiederholen(a, self.admin)
        self.fake.fehler = "offline"
        b = self.auftrag()
        self.assertEqual(b.status, ST.FEHLER)
        self.fake.fehler = None
        b = services.wiederholen(b, self.admin)
        self.assertEqual(b.status, ST.GESENDET)
        self.assertEqual((b.versuche, b.fehler), (2, ""))
        self.assertTrue(b.protokoll.filter(aktion=DruckProtokoll.Aktion.WIEDERHOLT).exists())

    @override_settings(ERP_DRUCK_SOFORT="nein")
    def test_abbrechen_wartend_ueber_job(self):
        from apps.jobs.models import Job

        a = self.auftrag()
        a = services.abbrechen(a, self.admin)
        self.assertEqual(a.status, ST.ABGEBROCHEN)
        self.assertEqual(Job.objects.get(pk=a.job_id).status, Job.Status.ABGEBROCHEN)
        self.assertEqual(self.fake.abgebrochen, [])
        with self.assertRaisesMessage(DruckFehler, "bereits abgeschlossen"):
            services.abbrechen(a, self.admin)
        self.assertTrue(services.wiederholen(a, self.admin).status in (ST.WARTEND, ST.GESENDET))

    def test_abbrechen_gesendet_ueber_cups(self):
        a = services.abbrechen(self.auftrag(), self.admin)
        self.assertEqual(a.status, ST.ABGEBROCHEN)
        self.assertEqual(self.fake.abgebrochen, ["Versand_Laser-1"])
        self.assertTrue(a.protokoll.filter(aktion=DruckProtokoll.Aktion.ABGEBROCHEN).exists())

    def test_raw_zpl(self):
        with self.assertRaisesMessage(DruckFehler, "kein PDF"):
            self.auftrag(drucker=self.zebra)
        with self.assertRaisesMessage(DruckFehler, "nicht als Raw-Drucker"):
            services.raw_drucken(self.laser, "^XA^XZ", "Etikett", self.admin)
        a = services.raw_drucken(self.zebra, "^XA^FDHallo^FS^XZ", "Etikett", self.admin, kopien=4)
        self.assertEqual((a.status, a.raw, a.inhaltstyp, a.kopien), (ST.GESENDET, True, "application/vnd.zebra-zpl", 4))
        self.assertEqual(self.fake.gesendet[0]["opt"], {"copies": "4", "raw": "true"})
        self.assertEqual(self.fake.gesendet[0]["daten"], b"^XA^FDHallo^FS^XZ")
        t = services.testseite(self.zebra, self.admin)
        self.assertTrue(self.fake.gesendet[1]["daten"].startswith(b"^XA"))
        self.assertEqual(t.belegart, Belegart.SONSTIGE)

    def test_testseite_pdf(self):
        a = services.testseite(self.buero, self.admin)
        self.assertEqual(a.status, ST.GESENDET)
        self.assertTrue(self.fake.gesendet[0]["daten"].startswith(b"%PDF-"))

    def test_drucker_pruefen_und_import(self):
        d = services.drucker_pruefen(self.laser)
        self.assertEqual(d.status, Drucker.Status.BEREIT)
        self.fake.drucker_status = mock.Mock(side_effect=A.AdapterFehler("Verbindung abgelehnt"))
        d = services.drucker_pruefen(self.laser)
        self.laser.refresh_from_db()
        self.assertEqual((self.laser.status, self.laser.status_text),
                         (Drucker.Status.NICHT_ERREICHBAR, "Verbindung abgelehnt"))
        self.assertEqual(services.drucker_importieren(self.admin), 1)
        neu = Drucker.objects.get(warteschlange="Neu_Laser")
        self.assertFalse(neu.aktiv)
        self.assertEqual(services.drucker_importieren(self.admin), 0)

    def test_druck_moeglich(self):
        self.assertTrue(services.druck_moeglich(self.vertrieb))
        self.assertFalse(services.druck_moeglich(self.leser))
        self.assertFalse(services.druck_moeglich(self.ohne))
        with mock.patch("apps.druck.adapter.adapter_holen", return_value=A.Adapter()):  # ERP_DRUCK_ADAPTER=aus
            self.assertFalse(services.druck_moeglich(self.vertrieb))
        Drucker.objects.update(aktiv=False)
        self.assertFalse(services.druck_moeglich(self.admin))


class GoBDTests(Basis):
    def test_protokoll_unveraenderlich(self):
        a = self.auftrag()
        eintrag = a.protokoll.first()
        with self.assertRaises(DruckFehler):
            eintrag.save()
        with self.assertRaises(DruckFehler):
            eintrag.delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            DruckProtokoll.objects.filter(pk=eintrag.pk).update(text="geändert")
        with self.assertRaises(DatabaseError), transaction.atomic():
            DruckProtokoll.objects.filter(pk=eintrag.pk).delete()
        self.assertEqual(DruckProtokoll.objects.get(pk=eintrag.pk).text, eintrag.text)

    def test_protokoll_bleibt_nach_drucker_loeschen(self):
        d = Drucker.objects.create(name="Kurzzeit", warteschlange="Kurz")
        services.drucker_speichern(d, self.admin)
        d.delete()
        self.assertTrue(DruckProtokoll.objects.filter(objekt="Kurzzeit").exists())

    def test_entwurf_druck_aendert_beleg_nicht(self):
        b = self.beleg()
        vorher = type(b).objects.filter(pk=b.pk).values().get()
        with mock.patch("apps.belege.pdf.beleg_pdf", return_value=PDF) as render:
            a = services.quelle_drucken("beleg", b.pk, self.vertrieb)
        render.assert_called_once()
        self.assertEqual((a.quelle, a.quelle_id, a.belegart), ("beleg", b.pk, Belegart.RECHNUNG))
        self.assertEqual(type(b).objects.filter(pk=b.pk).values().get(), vorher)


@override_settings(MEDIA_ROOT=MEDIA, ERP_DRUCK_SOFORT="ja")
class FestgeschriebenTests(TestCase):
    """GoBD mit echtem, festgeschriebenem Beleg: gedruckt wird das archivierte Original, unverändert."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = get_user_model().objects.get(username="admin")
        cls.laser = Drucker.objects.create(name="Laser", warteschlange="Laser")
        Druckregel.objects.create(belegart=Belegart.SONSTIGE, drucker=cls.laser)

    def setUp(self):
        self.fake = FakeAdapter()
        p = mock.patch("apps.druck.adapter.adapter_holen", return_value=self.fake)
        p.start()
        self.addCleanup(p.stop)

    def _festgeschrieben(self):
        from apps.belege import services as bs
        from apps.belege.models import Beleg, BelegPosition
        from apps.stammdaten.models import Artikel, Geschaeftspartner

        b = Beleg.objects.create(belegart="RECHNUNG", erstellt_von=self.admin,
                                 partner=Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH"))
        BelegPosition.objects.create(beleg=b, artikel=Artikel.objects.get(artikelnummer="F-5000"), menge=2,
                                     einzelpreis=Decimal("10"), steuersatz=Decimal("19"))
        b.berechne_summen()
        b.save()
        return bs.festschreiben(bs.freigeben(b, self.admin), self.admin)

    def test_archiv_pdf_unveraendert_gedruckt(self):
        from apps.belege.models import Beleg

        b = self._festgeschrieben()
        with b.pdf.open("rb") as f:
            archiv = f.read()
        vorher = Beleg.objects.filter(pk=b.pk).values().get()
        with mock.patch("apps.belege.pdf.beleg_pdf") as render:
            a = services.quelle_drucken("beleg", b.pk, self.admin)
        render.assert_not_called()  # kein Neu-Rendern
        self.assertEqual(a.status, ST.GESENDET)
        self.assertEqual(a.pruefsumme, hashlib.sha256(archiv).hexdigest())
        self.assertEqual(self.fake.gesendet[0]["daten"], archiv)
        self.assertEqual(a.dateiname, f"{b.nummer}.pdf")
        self.assertEqual(Beleg.objects.filter(pk=b.pk).values().get(), vorher)
        with b.pdf.open("rb") as f:
            self.assertEqual(f.read(), archiv)

    def test_button_auf_belegansicht(self):
        b = self._festgeschrieben()
        self.client.force_login(self.admin)
        url = reverse("belege:detail", args=[b.pk])
        ziel = reverse("druck:drucken", args=["beleg", b.pk])
        r = self.client.get(url)
        self.assertContains(r, ziel)
        with mock.patch("apps.druck.adapter.adapter_holen", return_value=A.Adapter()):
            r = self.client.get(url)
        self.assertNotContains(r, ziel)  # ohne Druckserver bleibt es beim PDF-Download
        r = self.client.post(ziel, {"kopien": 2})
        self.assertRedirects(r, url, fetch_redirect_response=False)
        a = Druckauftrag.objects.get(quelle="beleg", quelle_id=b.pk)
        self.assertEqual((a.kopien, a.drucker, a.status), (2, self.laser, ST.GESENDET))

    def test_button_lieferschein(self):
        from apps.belege.models import Beleg

        ls = Beleg.objects.filter(belegart="LIEFERSCHEIN").first()
        if ls is None:
            self.skipTest("Demodaten ohne Lieferschein")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("druck:drucken", args=["beleg", ls.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Lieferschein")


class LpAdapterTests(TestCase):
    def _lauf(self, stdout=b"", rc=0, stderr=b""):
        return subprocess.CompletedProcess([], rc, stdout=stdout, stderr=stderr)

    @override_settings(ERP_DRUCK_CUPS_SERVER="druck.firma.local:631")
    def test_drucken(self):
        with mock.patch("apps.druck.adapter.subprocess.run",
                        return_value=self._lauf(b"request id is Laser-12 (1 file(s))\n")) as run:
            cups_id = A.LpAdapter().drucken("Laser", PDF, "Rechnung RE-1", A.optionen(2, "A4", "Tray2", True))
        self.assertEqual(cups_id, "Laser-12")
        befehl = run.call_args.args[0]
        self.assertEqual(befehl[:9], ["lp", "-h", "druck.firma.local:631", "-d", "Laser", "-t", "Rechnung RE-1",
                                      "-n", "2"])
        self.assertIn("media=A4", befehl)
        self.assertIn("InputSlot=Tray2", befehl)
        self.assertIn("sides=two-sided-long-edge", befehl)
        self.assertEqual(befehl[-2:], ["--", "-"])
        self.assertEqual(run.call_args.kwargs["input"], PDF)

    def test_raw_option(self):
        with mock.patch("apps.druck.adapter.subprocess.run",
                        return_value=self._lauf(b"request id is Z-1 (0 file(s))\n")) as run:
            A.LpAdapter().drucken("Z", b"^XA^XZ", "Etikett", A.optionen(1, raw=True))
        befehl = run.call_args.args[0]
        self.assertIn("raw", befehl)
        self.assertNotIn("-h", befehl)

    def test_fehler(self):
        with mock.patch("apps.druck.adapter.subprocess.run", side_effect=FileNotFoundError()):
            with self.assertRaisesMessage(A.AdapterFehler, "cups-client"):
                A.LpAdapter().drucken("Laser", PDF, "x", {"copies": "1"})
        with mock.patch("apps.druck.adapter.subprocess.run", side_effect=subprocess.TimeoutExpired("lp", 30)):
            with self.assertRaisesMessage(A.AdapterFehler, "Zeitüberschreitung"):
                A.LpAdapter().drucken("Laser", PDF, "x", {"copies": "1"})
        with mock.patch("apps.druck.adapter.subprocess.run",
                        return_value=self._lauf(rc=1, stderr=b"lp: The printer or class does not exist.")):
            with self.assertRaisesMessage(A.AdapterFehler, "does not exist"):
                A.LpAdapter().drucken("X", PDF, "x", {"copies": "1"})
        with mock.patch("apps.druck.adapter.subprocess.run", return_value=self._lauf(b"ok")):
            with self.assertRaisesMessage(A.AdapterFehler, "keine Auftrags-ID"):
                A.LpAdapter().drucken("Laser", PDF, "x", {"copies": "1"})

    def test_lpstat(self):
        aus = (b"printer Laser is idle.  enabled since Mon 07 Dec 2026\n"
               b"printer Zebra disabled since Mon 07 Dec 2026 -\n"
               b"printer Buero now printing Buero-7.  enabled since Tue\n")
        with mock.patch("apps.druck.adapter.subprocess.run", return_value=self._lauf(aus)):
            liste = A.LpAdapter().drucker_liste()
        self.assertEqual([(d["name"], d["status"]) for d in liste],
                         [("Laser", A.BEREIT), ("Zebra", A.GESTOPPT), ("Buero", A.BESCHAEFTIGT)])
        with mock.patch("apps.druck.adapter.subprocess.run",
                        return_value=self._lauf(rc=1, stderr=b"lpstat: Invalid destination name in list \"X\".")):
            self.assertEqual(A.LpAdapter().drucker_status("X")[0], A.NICHT_ERREICHBAR)

    def test_auftrag_status_und_abbrechen(self):
        offen = self._lauf(b"Laser-12 markus 1024 Thu 10 Dec 2026\n")
        leer = self._lauf(b"")
        erledigt = self._lauf(b"Laser-12 markus 1024 Thu 10 Dec 2026\n")
        with mock.patch("apps.druck.adapter.subprocess.run", side_effect=[offen]):
            self.assertEqual(A.LpAdapter().auftrag_status("Laser", "Laser-12")[0], A.GESENDET)
        with mock.patch("apps.druck.adapter.subprocess.run", side_effect=[leer, erledigt]):
            self.assertEqual(A.LpAdapter().auftrag_status("Laser", "Laser-12")[0], A.GEDRUCKT)
        with mock.patch("apps.druck.adapter.subprocess.run", return_value=leer) as run:
            A.LpAdapter().abbrechen("Laser-12")
        self.assertEqual(run.call_args.args[0], ["cancel", "Laser-12"])

    def test_optionen_und_auswahl(self):
        self.assertEqual(A.optionen(), {"copies": "1", "sides": "one-sided"})
        self.assertEqual(A.optionen(3, "A5", "Tray1"), {"copies": "3", "media": "A5", "InputSlot": "Tray1",
                                                         "sides": "one-sided"})
        with override_settings(ERP_DRUCK_ADAPTER="aus"):
            self.assertFalse(A.adapter_holen().verfuegbar)
            with self.assertRaises(A.AdapterFehler):
                A.adapter_holen().drucken("x", PDF, "x", {})
        with override_settings(ERP_DRUCK_ADAPTER="lp"):
            self.assertIsInstance(A.adapter_holen(), A.LpAdapter)
        with override_settings(ERP_DRUCK_ADAPTER="pycups"):
            self.assertIsInstance(A.adapter_holen(), A.PycupsAdapter)
        with override_settings(ERP_DRUCK_ADAPTER="auto"), \
                mock.patch("apps.druck.adapter._pycups_vorhanden", return_value=False), \
                mock.patch("apps.druck.adapter.shutil.which", return_value=None):
            self.assertEqual(type(A.adapter_holen()), A.Adapter)

    def test_pycups_gemockt(self):
        verbindung = mock.Mock()
        verbindung.printFile.return_value = 77
        verbindung.getPrinters.return_value = {"Laser": {"printer-state": 3, "printer-state-message": "",
                                                         "printer-info": "Versand"}}
        verbindung.getJobAttributes.return_value = {"job-state": 9}
        cups = mock.Mock(Connection=mock.Mock(return_value=verbindung))
        with mock.patch.dict("sys.modules", {"cups": cups}):
            p = A.PycupsAdapter()
            self.assertEqual(p.drucken("Laser", PDF, "Rechnung", {"copies": "1"}), "77")
            self.assertEqual(p.drucker_status("Laser"), (A.BEREIT, ""))
            self.assertEqual(p.drucker_status("Fehlt")[0], A.NICHT_ERREICHBAR)
            self.assertEqual(p.auftrag_status("Laser", "77")[0], A.GEDRUCKT)
            cups.Connection.side_effect = RuntimeError("cupsd läuft nicht")
            with self.assertRaisesMessage(A.AdapterFehler, "nicht erreichbar"):
                p.drucken("Laser", PDF, "x", {})


class OberflaecheTests(Basis):
    def test_seiten(self):
        self.client.force_login(self.admin)
        a = self.auftrag()
        for name, args in (("index", []), ("drucker", []), ("drucker_neu", []), ("drucker_bearbeiten", [self.laser.pk]),
                           ("regeln", []), ("regel_neu", []), ("auftraege", []), ("auftrag", [a.pk]),
                           ("protokoll", [])):
            with self.subTest(seite=name):
                self.assertEqual(self.client.get(reverse(f"druck:{name}", args=args)).status_code, 200)
        r = self.client.get(reverse("druck:auftrag_datei", args=[a.pk]))
        self.assertEqual(b"".join(r.streaming_content), PDF)
        r = self.client.get(reverse("druck:auftraege") + "?status=GESENDET&belegart=RECHNUNG&q=Test&meine=1")
        self.assertContains(r, "Test")

    def test_drucker_anlegen_und_regel(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("druck:drucker_neu"), {"name": "Lager", "warteschlange": "Lager_Laser",
                                                            "papierformat": "A4", "aktiv": "on"})
        self.assertRedirects(r, reverse("druck:drucker"), fetch_redirect_response=False)
        d = Drucker.objects.get(name="Lager")
        self.assertTrue(DruckProtokoll.objects.filter(aktion=DruckProtokoll.Aktion.DRUCKER, drucker=d).exists())
        r = self.client.post(reverse("druck:regel_neu"), {"belegart": "LIEFERSCHEIN", "drucker": d.pk, "kopien": 1})
        self.assertEqual(r.status_code, 302)
        r = self.client.post(reverse("druck:regel_neu"), {"belegart": "LIEFERSCHEIN", "drucker": d.pk, "kopien": 1})
        self.assertContains(r, "bereits eine Standardregel")
        r = self.client.post(reverse("druck:regel_neu"), {"belegart": "MAHNUNG", "drucker": d.pk, "kopien": 100})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Druckregel.objects.filter(belegart="MAHNUNG").exists())

    def test_drucker_loeschen_nur_ohne_auftraege(self):
        self.client.force_login(self.admin)
        self.auftrag(drucker=self.buero)
        self.client.post(reverse("druck:drucker_loeschen", args=[self.buero.pk]))
        self.assertTrue(Drucker.objects.filter(pk=self.buero.pk).exists())
        d = Drucker.objects.create(name="Weg", warteschlange="Weg")
        self.client.post(reverse("druck:drucker_loeschen", args=[d.pk]))
        self.assertFalse(Drucker.objects.filter(pk=d.pk).exists())

    def test_druckdialog_beleg(self):
        b = self.beleg()
        self.client.force_login(self.vertrieb)
        url = reverse("druck:drucken", args=["beleg", b.pk])
        with mock.patch("apps.belege.pdf.beleg_pdf", return_value=PDF):
            r = self.client.get(url)
            self.assertContains(r, "Versand Laser")
            self.assertNotContains(r, "Zebra")  # Raw-Drucker stehen im PDF-Dialog nicht zur Wahl
            r = self.client.post(url, {"drucker": "", "kopien": "", "schacht": ""})
        self.assertRedirects(r, reverse("belege:detail", args=[b.pk]), fetch_redirect_response=False)
        a = Druckauftrag.objects.get(quelle="beleg", quelle_id=b.pk)
        self.assertEqual((a.drucker, a.kopien, a.erstellt_von), (self.laser, 2, self.vertrieb))

    def test_druckdialog_mahnung(self):
        from apps.fibu.models import Mahnlauf, Mahnstufe, Mahnung

        stufe, _ = Mahnstufe.objects.get_or_create(stufe=1, defaults={"bezeichnung": "Erinnerung", "tage": 7})
        lauf = Mahnlauf.objects.create(nummer="ML-TEST-1", stichtag=timezone.localdate())
        m = Mahnung.objects.create(mahnlauf=lauf, partner=self.kunde, stufe=stufe,
                                   frist=timezone.localdate() + timedelta(days=10))
        Druckregel.objects.create(belegart=Belegart.MAHNUNG, drucker=self.buero)
        self.client.force_login(self.admin)
        url = reverse("druck:drucken", args=["mahnung", m.pk])
        with mock.patch("apps.fibu.mahnwesen.mahnung_pdf", return_value=PDF):
            self.assertContains(self.client.get(url), "Mahnung")
            r = self.client.post(url, {"kopien": 1})
        self.assertRedirects(r, reverse("fibu:mahnlauf", args=[lauf.pk]), fetch_redirect_response=False)
        a = Druckauftrag.objects.get(quelle="mahnung", quelle_id=m.pk)
        self.assertEqual((a.belegart, a.drucker), (Belegart.MAHNUNG, self.buero))

    def test_ohne_druckserver_zurueck_zum_pdf(self):
        b = self.beleg()
        self.client.force_login(self.admin)
        with mock.patch("apps.druck.adapter.adapter_holen", return_value=A.Adapter()):
            r = self.client.get(reverse("druck:drucken", args=["beleg", b.pk]))
        self.assertRedirects(r, reverse("belege:detail", args=[b.pk]), fetch_redirect_response=False)
        self.assertFalse(Druckauftrag.objects.exists())

    def test_rechte(self):
        b = self.beleg()
        url = reverse("druck:drucken", args=["beleg", b.pk])
        self.client.force_login(self.ohne)
        self.assertEqual(self.client.get(reverse("druck:auftraege")).status_code, 403)
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("druck:auftraege")).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("druck:drucker_neu")).status_code, 403)
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.get(reverse("druck:drucker_neu")).status_code, 403)  # Verwaltung = aendern
        self.assertEqual(self.client.get(reverse("druck:drucken", args=["beleg", 999999])).status_code, 404)
        self.assertEqual(self.client.get(reverse("druck:drucken", args=["unbekannt", b.pk])).status_code, 404)

    def test_fremden_auftrag_steuern(self):
        self.fake.fehler = "offline"
        a = self.auftrag(self.vertrieb)
        self.fake.fehler = None
        url = reverse("druck:auftrag_aktion", args=[a.pk, "wiederholen"])
        self.client.force_login(self.vertrieb2)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.post(url).status_code, 302)
        a.refresh_from_db()
        self.assertEqual(a.status, ST.GESENDET)
        self.client.force_login(self.admin)
        self.client.post(reverse("druck:auftrag_aktion", args=[a.pk, "abbrechen"]))
        a.refresh_from_db()
        self.assertEqual(a.status, ST.ABGEBROCHEN)
        self.assertEqual(self.client.post(reverse("druck:auftrag_aktion", args=[a.pk, "xyz"])).status_code, 404)


class ApiTests(Basis):
    basis = "/api/v1/druck/"

    def test_drucker_und_regeln(self):
        self.client.force_login(self.admin)
        r = self.client.post(self.basis + "drucker/", {"name": "API", "warteschlange": "API_Q", "papierformat": "A5"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        r = self.client.put(f"{self.basis}drucker/{pk}/", {"name": "x", "warteschlange": "y"},
                            content_type="application/json")
        self.assertEqual(r.status_code, 405)
        r = self.client.patch(f"{self.basis}drucker/{pk}/", {"standort": "Halle 2"}, content_type="application/json")
        self.assertEqual(r.json()["standort"], "Halle 2")
        r = self.client.post(f"{self.basis}drucker/{pk}/pruefen/")
        self.assertEqual(r.json()["status"], "BEREIT")
        self.assertEqual(self.client.post(self.basis + "drucker/importieren/").json(), {"neu": 1})
        r = self.client.get(self.basis + "drucker/?aktiv=ja&q=API")
        self.assertEqual([d["name"] for d in r.json()["results"]], ["API"])
        self.assertEqual(self.client.get(self.basis + "drucker/?aktiv=vielleicht").status_code, 400)
        r = self.client.post(self.basis + "regeln/", {"belegart": "RECHNUNG", "drucker": pk},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)  # Standardregel gibt es schon
        r = self.client.post(self.basis + "regeln/", {"belegart": "RECHNUNG", "drucker": pk,
                                                      "benutzer": self.vertrieb.pk, "kopien": 3},
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.get(self.basis + "regeln/?standard=ja")
        self.assertTrue(all(x["benutzer"] is None for x in r.json()["results"]))
        r = self.client.get(f"{self.basis}regeln/?benutzer={self.vertrieb.pk}")
        self.assertEqual(r.json()["count"], 1)

    def test_auftraege(self):
        b = self.beleg()
        self.client.force_login(self.vertrieb)
        with mock.patch("apps.belege.pdf.beleg_pdf", return_value=PDF):
            r = self.client.post(self.basis + "auftraege/", {"quelle": "beleg", "quelle_id": b.pk},
                                 content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        daten = r.json()
        self.assertEqual((daten["status"], daten["drucker_name"], daten["kopien"]), ("GESENDET", "Versand Laser", 2))
        r = self.client.get(self.basis + "auftraege/?status=GESENDET&quelle=beleg")
        j = r.json()
        self.assertEqual((j["count"], j["seite"], j["seiten"]), (1, 1, 1))
        self.assertEqual(self.client.get(self.basis + "auftraege/?status=KAPUTT").status_code, 400)
        self.assertEqual(self.client.post(self.basis + "auftraege/", {"quelle": "beleg"},
                                          content_type="application/json").status_code, 400)
        r = self.client.post(f"{self.basis}auftraege/{daten['id']}/wiederholen/")
        self.assertEqual(r.status_code, 409)
        self.assertIn("fehler", r.json())
        r = self.client.post(f"{self.basis}auftraege/{daten['id']}/abbrechen/")
        self.assertEqual(r.json()["status"], "ABGEBROCHEN")
        # Raw-Druck
        r = self.client.post(self.basis + "auftraege/", {"quelle": "raw", "raw_inhalt": "^XA^XZ",
                                                         "drucker": self.zebra.pk},
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.post(self.basis + "auftraege/", {"quelle": "raw", "raw_inhalt": "^XA^XZ",
                                                         "drucker": self.laser.pk},
                             content_type="application/json")
        self.assertEqual(r.status_code, 409)
        r = self.client.get(self.basis + f"protokoll/?auftrag={daten['id']}")
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(r.json()["count"], 3)

    def test_rechte(self):
        b = self.beleg()
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(self.basis + "auftraege/").status_code, 200)
        self.assertEqual(self.client.post(self.basis + "auftraege/", {"quelle": "beleg", "quelle_id": b.pk},
                                          content_type="application/json").status_code, 403)
        self.client.force_login(self.vertrieb)
        r = self.client.post(self.basis + "drucker/", {"name": "X", "warteschlange": "X"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 403)
        fremd = self.auftrag(self.vertrieb2)
        self.assertEqual(self.client.post(f"{self.basis}auftraege/{fremd.pk}/abbrechen/").status_code, 403)
        self.client.force_login(self.ohne)
        self.assertEqual(self.client.get(self.basis + "drucker/").status_code, 403)


class QueryBudgetTests(Basis):
    def test_listen_konstant(self):
        self.client.force_login(self.admin)

        def messen(url):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            return len(ctx.captured_queries)

        urls = [reverse("druck:index"), reverse("druck:drucker"), reverse("druck:regeln"), reverse("druck:auftraege"),
                reverse("druck:protokoll"), "/api/v1/druck/drucker/", "/api/v1/druck/regeln/",
                "/api/v1/druck/auftraege/", "/api/v1/druck/protokoll/"]
        self.auftrag()
        vorher = {u: messen(u) for u in urls}
        U = get_user_model()
        for i in range(12):
            d = Drucker.objects.create(name=f"Drucker {i}", warteschlange=f"Q{i}")
            u = U.objects.create_user(f"dr_q{i}", f"q{i}@example.invalid", "geheim12345")
            Druckregel.objects.create(belegart=Belegart.LIEFERSCHEIN, benutzer=u, drucker=d)
            self.auftrag(benutzer=u, drucker=d)
            if i % 3 == 0:
                self.fake.fehler = "offline"
                self.auftrag(benutzer=u, drucker=d)
                self.fake.fehler = None
        for u in urls:
            with self.subTest(url=u):
                n = messen(u)
                self.assertLessEqual(n, BUDGET_QUERIES_LISTE)
                self.assertLessEqual(n, vorher[u] + 1)
