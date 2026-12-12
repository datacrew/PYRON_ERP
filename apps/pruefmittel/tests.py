"""Tests Prüfmittel & QS-Dokumentation (P5 E6): Fälligkeit/Ampel und Sperr-Job, Kalibrierung (NIO sperrt, IO
entsperrt), 8D-Statusübergänge mit Pflichtfeldern, Erstmuster-Bewertung und Entscheidungsregeln, PDF-Berichte,
GoBD-Trigger, Rechte, REST-API, Reklamations-Verknüpfung, Oberfläche, Hilfe und Query-Budget.
Schnelles Setup ohne Demodaten: Grunddaten, ein Kunde, ein Lieferant, ein Artikel."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.jobs import queue
from apps.jobs.models import Job, Zeitplan
from apps.stammdaten.models import Artikel, Einheit, Geschaeftspartner, Steuersatz

from . import pdf
from . import services as S
from .models import (AchtDReport, EmpbMerkmal, Erstmusterbericht, Kalibrierung, PMFehler, PMProtokoll, Pruefmittel,
                     sha256)

D = Decimal
St8 = AchtDReport.Status
E = Erstmusterbericht.Entscheidung
ACHTD_VOLL = {"d1_team": "QS, Fertigung", "d2_problem": "Grat", "d3_sofort": "100 %-Prüfung",
              "d4_ursache": "Werkzeug verschlissen", "d5_massnahmen": "Werkzeugwechsel", "d6_umsetzung": "KW 50",
              "d7_vorbeugung": "Standzeit im Plan", "d8_abschluss": "Team gewürdigt"}


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        U = get_user_model()

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, password="x")
            if rolle:
                u.groups.add(Rolle.objects.get(name=rolle))
            return u

        cls.qs = benutzer("pm_qs", "Qualitätsbeauftragter")
        cls.prod = benutzer("pm_prod", "Produktion")
        cls.fl = benutzer("pm_fl", "Fertigungsleitung")
        cls.leitung = benutzer("pm_leitung", "Leitung")
        cls.leser = benutzer("pm_leser", "Nur Lesen")
        cls.gast = benutzer("pm_gast")
        cls.kunde = Geschaeftspartner.objects.create(name="Kunde Prüf GmbH", ist_kunde=True)
        cls.lieferant = Geschaeftspartner.objects.create(name="Lieferant Mess AG", ist_lieferant=True)
        cls.artikel = Artikel.objects.create(artikelnummer="PM-TEIL", bezeichnung="Drehteil", art="FERTIGWARE",
                                             einheit=Einheit.objects.get(code="Stk"),
                                             steuersatz=Steuersatz.objects.get(code="UST19"))
        cls.heute = timezone.localdate()

    def pm(self, kalibriert_vor=10, ergebnis="IO", **kw):
        daten = {"bezeichnung": "Messschieber", "intervall_monate": 12, "warn_tage": 30}
        daten.update(kw)
        pm = S.pruefmittel_anlegen(benutzer=self.qs, **daten)
        if kalibriert_vor is not None:
            S.kalibrieren(pm, datum=self.heute - timedelta(days=kalibriert_vor), ergebnis=ergebnis,
                          durchgefuehrt_von="Labor", benutzer=self.qs)
        return pm

    def achtd(self, **kw):
        kw.setdefault("titel", "Grat an Bohrung")
        return S.achtd_anlegen(benutzer=self.qs, **kw)

    def achtd_bis_d8(self):
        r = self.achtd()
        S.achtd_bearbeiten(r, ACHTD_VOLL, benutzer=self.qs)
        for _ in range(5):
            r = S.achtd_weiter(r, benutzer=self.qs)
        self.assertEqual(r.status, St8.D8)
        return r

    def empb(self, pm=None, istwert=D("10.05")):
        b = S.empb_anlegen(benutzer=self.qs, artikel=self.artikel, zeichnung="Z-1")
        S.merkmal_hinzufuegen(b, self.qs, merkmal="Länge", sollwert=D("10"), toleranz_unten=D("-0.1"),
                              toleranz_oben=D("0.1"), istwert=istwert, pruefmittel=pm)
        S.merkmal_hinzufuegen(b, self.qs, merkmal="Optik", art=EmpbMerkmal.Art.ATTRIBUTIV, vorgabe="gratfrei",
                              ergebnis=EmpbMerkmal.Ergebnis.IO)
        return b

    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()


class FaelligkeitTests(Basis):
    def test_ampel_und_naechste_faelligkeit(self):
        pm = self.pm(kalibriert_vor=None)
        self.assertEqual(pm.ampel(self.heute), "ueberfaellig")                    # nie kalibriert
        self.assertTrue(pm.nummer.startswith("PM-"))
        k = S.kalibrieren(pm, datum=self.heute, ergebnis="IO", durchgefuehrt_von="Labor")
        self.assertEqual(pm.naechste_faelligkeit, S.monate_addieren(self.heute, 12))
        self.assertEqual(k.naechste_faelligkeit, pm.naechste_faelligkeit)
        self.assertEqual(pm.ampel(self.heute), "ok")
        self.assertEqual(pm.ampel(pm.naechste_faelligkeit - timedelta(days=30)), "bald")
        self.assertEqual(pm.ampel(pm.naechste_faelligkeit - timedelta(days=31)), "ok")
        self.assertEqual(pm.ampel(pm.naechste_faelligkeit + timedelta(days=1)), "ueberfaellig")
        self.assertTrue(pm.verwendbar(self.heute))
        self.assertFalse(pm.verwendbar(pm.naechste_faelligkeit + timedelta(days=1)))

    def test_faelligkeitspruefung_sperrt_ueberfaellige_und_meldet_baldige(self):
        ok = self.pm(kalibriert_vor=10)
        bald = self.pm(kalibriert_vor=350, bezeichnung="Lehrdorn")
        alt = self.pm(kalibriert_vor=400, bezeichnung="Bügelmessschraube")
        nie = self.pm(kalibriert_vor=None, bezeichnung="Höhenmessgerät")
        erg = S.faelligkeiten_pruefen(benutzer=self.qs)
        self.assertEqual(erg.geprueft, 4)
        self.assertEqual(sorted(erg.gesperrt), sorted([alt.nummer, nie.nummer]))
        self.assertEqual(erg.bald, [bald.nummer])
        for pm, status in ((ok, "AKTIV"), (bald, "AKTIV"), (alt, "GESPERRT"), (nie, "GESPERRT")):
            pm.refresh_from_db()
            self.assertEqual(pm.status, status, pm.bezeichnung)
        alt.refresh_from_db()
        self.assertIn("überfällig", alt.sperrgrund)
        self.assertEqual(S.faelligkeiten_pruefen().geprueft, 2)                   # gesperrte nicht erneut
        k = S.kennzahlen(self.heute)
        self.assertEqual((k["aktiv"], k["gesperrt"], k["ueberfaellig"], k["bald"]), (2, 2, 0, 1))

    def test_job_ueber_zeitplan_und_rechtepruefung(self):
        alt = self.pm(kalibriert_vor=400)
        queue.standard_zeitplaene_anlegen()
        zp = Zeitplan.objects.get(typ="pruefmittel.faelligkeit")
        self.assertTrue(zp.aktiv)
        job, _ = queue.einreihen("pruefmittel.faelligkeit", benutzer=None)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)                     # ohne Benutzer nur per Zeitplan
        job, _ = queue.einreihen("pruefmittel.faelligkeit", benutzer=self.prod)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)                     # Produktion darf nicht ändern
        alt.refresh_from_db()
        self.assertEqual(alt.status, "AKTIV")
        job, _ = queue.einreihen("pruefmittel.faelligkeit", zeitplan=zp)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        self.assertEqual(job.ergebnis["gesperrt"], [alt.nummer])
        alt.refresh_from_db()
        self.assertEqual(alt.status, "GESPERRT")


class KalibrierungTests(Basis):
    def test_nio_sperrt_io_entsperrt(self):
        pm = self.pm()
        k = S.kalibrieren(pm, ergebnis="NIO", durchgefuehrt_von="Labor", benutzer=self.qs)
        pm.refresh_from_db()
        self.assertEqual((pm.status, pm.ampel_heute), ("GESPERRT", "gesperrt"))
        self.assertIsNone(k.naechste_faelligkeit)
        self.assertIn(k.nummer, pm.sperrgrund)
        with self.assertRaises(PMFehler):
            S.entsperren(pm, benutzer=self.qs)                                    # Fälligkeit liegt nicht vor
        S.kalibrieren(pm, ergebnis="IO_JUSTIERT", durchgefuehrt_von="Labor", benutzer=self.qs)
        pm.refresh_from_db()
        self.assertEqual((pm.status, pm.sperrgrund), ("AKTIV", ""))
        self.assertEqual(pm.kalibrierungen.count(), 3)
        aktionen = set(PMProtokoll.objects.filter(pruefmittel=pm).values_list("aktion", flat=True))
        self.assertTrue({"KALIBRIERUNG", "GESPERRT", "ENTSPERRT"} <= aktionen, aktionen)

    def test_validierungen(self):
        pm = self.pm()
        with self.assertRaisesMessage(PMFehler, "Zukunft"):
            S.kalibrieren(pm, datum=self.heute + timedelta(days=1), ergebnis="IO", durchgefuehrt_von="x")
        with self.assertRaisesMessage(PMFehler, "nachgetragen"):
            S.kalibrieren(pm, datum=self.heute - timedelta(days=30), ergebnis="IO", durchgefuehrt_von="x")
        with self.assertRaises(PMFehler):
            S.kalibrieren(pm, ergebnis="IO", durchgefuehrt_von=" ")
        with self.assertRaises(PMFehler):
            S.kalibrieren(pm, ergebnis="QUATSCH", durchgefuehrt_von="x")
        S.ausmustern(pm, "verschlissen", benutzer=self.qs)
        with self.assertRaisesMessage(PMFehler, "ausgemustert"):
            S.kalibrieren(pm, ergebnis="IO", durchgefuehrt_von="x")
        with self.assertRaises(PMFehler):
            S.sperren(pm, "x")

    def test_sperren_entsperren(self):
        pm = self.pm()
        with self.assertRaises(PMFehler):
            S.sperren(pm, "")
        S.sperren(pm, "heruntergefallen", benutzer=self.qs)
        pm.refresh_from_db()
        self.assertFalse(pm.verwendbar())
        S.entsperren(pm, benutzer=self.qs)
        pm.refresh_from_db()
        self.assertEqual(pm.status, "AKTIV")


class AchtDTests(Basis):
    def test_statuskette_pflichtfelder_und_abschluss(self):
        r = self.achtd()
        self.assertEqual((r.status, r.nummer[:3]), (St8.D2, "8D-"))
        with self.assertRaisesMessage(PMFehler, "D1 Team"):
            S.achtd_weiter(r)
        with self.assertRaisesMessage(PMFehler, "ersten Stufe"):
            S.achtd_zurueck(r)
        S.achtd_bearbeiten(r, {"d1_team": "A", "d2_problem": "P"}, benutzer=self.qs)
        r = S.achtd_weiter(r, benutzer=self.qs)
        self.assertEqual(r.status, St8.D3)
        with self.assertRaisesMessage(PMFehler, "D8"):
            S.achtd_abschliessen(r)
        r = S.achtd_zurueck(r, benutzer=self.qs)
        self.assertEqual(r.status, St8.D2)
        S.achtd_bearbeiten(r, ACHTD_VOLL, benutzer=self.qs)
        stati = []
        for _ in range(5):
            r = S.achtd_weiter(r, benutzer=self.qs)
            stati.append(r.status)
        self.assertEqual(stati, ["D3", "D4", "D5", "D7", "D8"])
        with self.assertRaisesMessage(PMFehler, "abschließen"):
            S.achtd_weiter(r)
        r = S.achtd_abschliessen(r, benutzer=self.leitung)
        self.assertEqual(r.status, St8.ABGESCHLOSSEN)
        self.assertEqual(r.nachweis_pruefsumme, sha256(r.nachweis))
        self.assertTrue(r.nachweis_ok)
        self.assertIn("Werkzeug verschlissen", r.nachweis)
        with self.assertRaisesMessage(PMFehler, "unveränderbar"):
            S.achtd_bearbeiten(r, {"titel": "neu"})
        with self.assertRaises(PMFehler):
            S.achtd_stornieren(r, "x")

    def test_leere_pflichtfelder_auf_d8_verhindern_abschluss(self):
        r = self.achtd_bis_d8()
        S.achtd_bearbeiten(r, {"d4_ursache": ""}, benutzer=self.qs)
        with self.assertRaisesMessage(PMFehler, "D4"):
            S.achtd_abschliessen(r)

    def test_vorbelegung_aus_reklamationen_und_storno(self):
        from apps.qualitaet import services as Q
        from apps.rma import services as R
        ab = Q.abweichung_anlegen(lieferant=self.lieferant, titel="Maßabweichung", artikel=self.artikel,
                                  beschreibung="Durchmesser zu groß", sofortmassnahme="Ware gesperrt",
                                  benutzer=self.qs)
        r = self.achtd(titel="", abweichung=ab)
        self.assertEqual((r.art, r.partner_id, r.artikel_id, r.titel, r.d2_problem, r.d3_sofort),
                         ("LIEFERANT", self.lieferant.pk, self.artikel.pk, "Maßabweichung", "Durchmesser zu groß",
                          "Ware gesperrt"))
        rg = R.rueckgabe_anlegen(kunde=self.kunde, beschreibung="Teile klemmen", benutzer=self.qs,
                                 positionen=[{"artikel": self.artikel, "menge": 1, "grund": "QUALITAET"}])
        r2 = self.achtd(titel="", rueckgabe=rg)
        self.assertEqual((r2.art, r2.partner_id, r2.d2_problem), ("KUNDE", self.kunde.pk, "Teile klemmen"))
        self.assertIn(rg.nummer, r2.titel)
        with self.assertRaises(PMFehler):
            S.achtd_stornieren(r2, " ")
        r2 = S.achtd_stornieren(r2, "doppelt", benutzer=self.qs)
        self.assertEqual(r2.status, St8.STORNIERT)
        # Verknüpfung in den Reklamationsansichten
        self.client.force_login(self.qs)
        h = self.client.get(reverse("qualitaet:abweichung", args=[ab.pk])).content.decode()
        self.assertIn(r.nummer, h)
        self.assertIn(f"{reverse('pruefmittel:achtd_neu')}?abweichung={ab.pk}", h)
        h = self.client.get(reverse("rma:detail", args=[rg.pk])).content.decode()
        self.assertIn(r2.nummer, h)
        self.assertIn(f"?rueckgabe={rg.pk}", h)
        self.client.force_login(self.leser)                                      # ohne Anlegerecht kein Button
        h = self.client.get(reverse("qualitaet:abweichung", args=[ab.pk])).content.decode()
        self.assertIn(r.nummer, h)
        self.assertNotIn("8D-Report anlegen", h)


class ErstmusterTests(Basis):
    def test_bewertung_und_freigabe(self):
        pm = self.pm()
        b = self.empb(pm)
        self.assertTrue(b.nummer.startswith("EMPB-"))
        laenge, optik = b.merkmale.order_by("position")
        self.assertEqual((laenge.untergrenze, laenge.obergrenze), (D("9.9"), D("10.1")))
        self.assertEqual((laenge.ergebnis, optik.ergebnis), ("IO", "IO"))
        laenge = S.merkmal_erfassen(laenge, istwert=D("10.2"), benutzer=self.qs)
        self.assertEqual(laenge.ergebnis, "NIO")
        with self.assertRaisesMessage(PMFehler, "bedingt"):
            S.empb_abschliessen(b, E.FREIGEGEBEN)
        with self.assertRaisesMessage(PMFehler, "Begründung"):
            S.empb_abschliessen(b, E.BEDINGT)
        laenge = S.merkmal_erfassen(laenge, istwert=D("10.1"), benutzer=self.qs)          # Grenze inklusive
        self.assertEqual(laenge.ergebnis, "IO")
        b = S.empb_abschliessen(b, E.FREIGEGEBEN, benutzer=self.leitung)
        self.assertEqual((b.status, b.entscheidung), ("ABGESCHLOSSEN", "FREIGEGEBEN"))
        self.assertTrue(b.nachweis_ok)
        self.assertIn(pm.nummer, b.nachweis)
        with self.assertRaisesMessage(PMFehler, "unveränderbar"):
            S.merkmal_erfassen(laenge, istwert=D("11"))
        with self.assertRaises(PMFehler):
            S.merkmal_hinzufuegen(b, merkmal="nachträglich", sollwert=D("1"))

    def test_offene_merkmale_und_leerer_bericht(self):
        b = S.empb_anlegen(artikel=self.artikel)
        with self.assertRaisesMessage(PMFehler, "keine Merkmale"):
            S.empb_abschliessen(b, E.ABGELEHNT, "x")
        S.merkmal_hinzufuegen(b, merkmal="Länge", sollwert=D("5"))
        with self.assertRaisesMessage(PMFehler, "ohne Ergebnis"):
            S.empb_abschliessen(b, E.ABGELEHNT, "Nachbemusterung")
        with self.assertRaises(PMFehler):
            S.merkmal_hinzufuegen(b, merkmal="ohne Soll")                                  # messend ohne Sollwert
        with self.assertRaises(PMFehler):
            S.merkmal_hinzufuegen(b, merkmal="Pos doppelt", sollwert=D("1"), position=1)
        with self.assertRaises(PMFehler):
            S.empb_anlegen(artikel=None)

    def test_gesperrtes_oder_ueberfaelliges_pruefmittel_abgelehnt(self):
        gesperrt = self.pm()
        S.sperren(gesperrt, "defekt")
        with self.assertRaisesMessage(PMFehler, "gesperrt"):
            self.empb(gesperrt)
        alt = self.pm(kalibriert_vor=400, bezeichnung="alt")
        with self.assertRaisesMessage(PMFehler, "überfällig"):
            self.empb(alt)
        b = self.empb(None)
        m = b.merkmale.get(position=1)
        with self.assertRaises(PMFehler):
            S.merkmal_erfassen(m, pruefmittel=alt)

    def test_ablehnung_und_merkmal_entfernen(self):
        b = self.empb(istwert=D("12"))
        m = b.merkmale.get(position=2)
        S.merkmal_entfernen(m, benutzer=self.qs)
        self.assertEqual(b.merkmale.count(), 1)
        b = S.empb_abschliessen(b, E.ABGELEHNT, "Länge außerhalb Toleranz", benutzer=self.qs)
        self.assertEqual(b.get_entscheidung_display(), "Abgelehnt – Nachbemusterung")


class PdfTests(Basis):
    def test_berichte_sind_pdf(self):
        pm = self.pm()
        k = pm.kalibrierungen.get()
        r = S.achtd_abschliessen(self.achtd_bis_d8(), benutzer=self.qs)
        b = self.empb(pm)
        offen = pdf.empb_pdf(b)
        b = S.empb_abschliessen(b, E.FREIGEGEBEN, benutzer=self.qs)
        for inhalt in (pdf.kalibrierung_pdf(k), pdf.achtd_pdf(r), offen, pdf.empb_pdf(b),
                       pdf.achtd_pdf(self.achtd(titel="offen"))):
            self.assertTrue(inhalt.startswith(b"%PDF"))
            self.assertGreater(len(inhalt), 1000)
        self.client.force_login(self.leser)
        for url in (reverse("pruefmittel:kalibrierung_pdf", args=[k.pk]), reverse("pruefmittel:achtd_pdf", args=[r.pk]),
                    reverse("pruefmittel:empb_pdf", args=[b.pk])):
            antwort = self.client.get(url)
            self.assertEqual((antwort.status_code, antwort["Content-Type"]), (200, "application/pdf"), url)


class GoBDTests(Basis):
    def test_trigger(self):
        pm = self.pm()
        k = pm.kalibrierungen.get()
        q = Kalibrierung.objects.filter(pk=k.pk)
        self.assertDbFehler(lambda: q.update(ergebnis="NIO"))
        self.assertDbFehler(lambda: q.update(datum=self.heute - timedelta(days=1)))
        self.assertDbFehler(lambda: q.delete())
        q.update(benutzer=None)                                                   # Verweis leeren ist erlaubt
        self.assertDbFehler(lambda: Kalibrierung.objects.create(
            nummer="KAL-X", pruefmittel=pm, datum=self.heute, ergebnis="IO", durchgefuehrt_von="x",
            nachweis="manipuliert", nachweis_pruefsumme="0" * 64, erfasst_am=timezone.now()))
        r = S.achtd_abschliessen(self.achtd_bis_d8(), benutzer=self.qs)
        q8 = AchtDReport.objects.filter(pk=r.pk)
        self.assertDbFehler(lambda: q8.update(d4_ursache="anders"))
        self.assertDbFehler(lambda: q8.update(status="D8"))
        self.assertDbFehler(lambda: q8.delete())
        offen = self.achtd(titel="offen")
        self.assertDbFehler(lambda: AchtDReport.objects.filter(pk=offen.pk).delete())   # nie löschen
        self.assertDbFehler(lambda: AchtDReport.objects.filter(pk=offen.pk).update(
            status="ABGESCHLOSSEN", abgeschlossen_am=self.heute, nachweis="x", nachweis_pruefsumme="0" * 64))
        b = S.empb_abschliessen(self.empb(pm), E.FREIGEGEBEN, benutzer=self.qs)
        qb = Erstmusterbericht.objects.filter(pk=b.pk)
        self.assertDbFehler(lambda: qb.update(entscheidung="ABGELEHNT"))
        self.assertDbFehler(lambda: qb.delete())
        m = b.merkmale.first()
        self.assertDbFehler(lambda: EmpbMerkmal.objects.filter(pk=m.pk).update(istwert=D("99")))
        self.assertDbFehler(lambda: EmpbMerkmal.objects.filter(pk=m.pk).delete())
        self.assertDbFehler(lambda: EmpbMerkmal.objects.create(bericht=b, position=9, merkmal="neu",
                                                               sollwert=D("1")))
        b2 = S.empb_anlegen(artikel=self.artikel)
        self.assertDbFehler(lambda: Erstmusterbericht.objects.filter(pk=b2.pk).update(
            status="ABGESCHLOSSEN", abgeschlossen_am=self.heute, entscheidung="",
            nachweis="x", nachweis_pruefsumme=sha256("x")))
        p = PMProtokoll.objects.first()
        self.assertDbFehler(lambda: PMProtokoll.objects.filter(pk=p.pk).update(text="x"))
        self.assertDbFehler(lambda: PMProtokoll.objects.filter(pk=p.pk).delete())

    def test_erp_pruefen_kennt_trigger(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER
        with connection.cursor() as c:
            c.execute("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
            vorhanden = {r[0] for r in c.fetchall()}
        pm = [t for t in PFLICHT_TRIGGER if t.startswith("pm_")]
        self.assertEqual(len(pm), 5)
        for name in pm:
            self.assertIn(name, vorhanden)


class RechteTests(Basis):
    def test_profile_und_oberflaeche(self):
        pm = self.pm()
        detail = reverse("pruefmittel:detail", args=[pm.pk])
        # Produktion: lesen + anlegen (Kalibrierung erfassen), aber nicht sperren/pflegen
        self.client.force_login(self.prod)
        self.assertEqual(self.client.get(reverse("pruefmittel:index")).status_code, 200)
        self.assertEqual(self.client.post(detail, {"aktion": "sperren", "grund": "x"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("pruefmittel:neu")).status_code, 403)
        r = self.client.post(detail, {"aktion": "kalibrieren", "datum": self.heute.strftime("%d.%m.%Y"),
                                      "ergebnis": "IO", "durchgefuehrt_von": "Werker"})
        self.assertEqual(r.status_code, 302, r.content[:400])
        self.assertEqual(pm.kalibrierungen.count(), 2)
        # Fertigungsleitung: ändern ja, freigeben nein
        r8 = self.achtd_bis_d8()
        self.client.force_login(self.fl)
        self.assertEqual(self.client.get(reverse("pruefmittel:neu")).status_code, 200)
        self.assertEqual(self.client.post(reverse("pruefmittel:achtd_detail", args=[r8.pk]),
                                          {"aktion": "abschliessen"}).status_code, 403)
        # Leitung: freigeben
        self.client.force_login(self.leitung)
        self.assertEqual(self.client.post(reverse("pruefmittel:achtd_detail", args=[r8.pk]),
                                          {"aktion": "abschliessen"}).status_code, 302)
        r8.refresh_from_db()
        self.assertEqual(r8.status, St8.ABGESCHLOSSEN)
        # Nur Lesen und ohne Recht
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(detail).status_code, 200)
        self.assertEqual(self.client.get(reverse("pruefmittel:achtd_neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("pruefmittel:index")).status_code, 403)
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("pruefmittel:index")).status_code, 403)

    def test_api_rechte(self):
        pm = self.pm()
        api = APIClient()
        api.force_authenticate(self.prod)
        base = "/api/v1/pruefmittel/pruefmittel/"
        self.assertEqual(api.get(base).status_code, 200)
        self.assertEqual(api.post(f"{base}{pm.pk}/kalibrieren/", {"ergebnis": "IO", "durchgefuehrt_von": "x"},
                                  format="json").status_code, 201)
        self.assertEqual(api.post(f"{base}{pm.pk}/sperren/", {"grund": "x"}, format="json").status_code, 403)
        self.assertEqual(api.post(base, {"bezeichnung": "x"}, format="json").status_code, 403)
        api.force_authenticate(self.leser)
        self.assertEqual(api.get("/api/v1/pruefmittel/kennzahlen/").status_code, 200)
        self.assertEqual(api.post("/api/v1/pruefmittel/8d/", {"titel": "x"}, format="json").status_code, 403)
        api.force_authenticate(self.gast)
        self.assertEqual(api.get(base).status_code, 403)
        self.assertEqual(api.get("/api/v1/pruefmittel/kennzahlen/").status_code, 403)


class ApiTests(Basis):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.qs)

    def test_ablauf_ueber_api(self):
        B = "/api/v1/pruefmittel/"
        r = self.api.post(B + "pruefmittel/", {"bezeichnung": "Bügelmessschraube", "intervall_monate": 6},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pid = r.data["id"]
        self.assertEqual(r.data["ampel"], "ueberfaellig")
        r = self.api.post(B + f"pruefmittel/{pid}/kalibrieren/", {"ergebnis": "IO", "durchgefuehrt_von": "Labor"},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.data["nachweis_ok"])
        r = self.api.post(B + f"pruefmittel/{pid}/kalibrieren/",
                          {"ergebnis": "IO", "durchgefuehrt_von": "x", "datum": str(self.heute + timedelta(days=2))},
                          format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("fehler", r.data)
        r = self.api.patch(B + f"pruefmittel/{pid}/", {"nummer": "ANDERS"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api.post(B + "pruefmittel/faelligkeit/")
        self.assertEqual((r.status_code, r.data["geprueft"]), (200, 1))
        # 8D
        r = self.api.post(B + "8d/", {"titel": "Riefen"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        did = r.data["id"]
        self.assertEqual(self.api.post(B + f"8d/{did}/weiter/").status_code, 409)
        r = self.api.patch(B + f"8d/{did}/", ACHTD_VOLL, format="json")
        self.assertEqual((r.status_code, r.data["fehlende_pflichtfelder"]), (200, []))
        for _ in range(5):
            r = self.api.post(B + f"8d/{did}/weiter/")
        self.assertEqual(r.data["status"], "D8")
        r = self.api.post(B + f"8d/{did}/abschliessen/")
        self.assertEqual((r.status_code, r.data["status"], r.data["nachweis_ok"]), (200, "ABGESCHLOSSEN", True))
        self.assertEqual(self.api.patch(B + f"8d/{did}/", {"titel": "x"}, format="json").status_code, 409)
        self.assertTrue(self.api.get(B + f"8d/{did}/pdf/").content.startswith(b"%PDF"))
        # Erstmuster
        r = self.api.post(B + "erstmuster/", {"artikel": self.artikel.pk}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        eid = r.data["id"]
        r = self.api.post(B + f"erstmuster/{eid}/merkmal/", {"merkmal": "Länge", "sollwert": "10",
                                                             "toleranz_unten": "-0.1", "toleranz_oben": "0.1",
                                                             "pruefmittel": pid}, format="json")
        self.assertEqual((r.status_code, r.data["ergebnis"]), (201, "OFFEN"), r.content)
        mid = r.data["id"]
        r = self.api.patch(B + f"merkmale/{mid}/", {"istwert": "10.3"}, format="json")
        self.assertEqual(r.data["ergebnis"], "NIO")
        r = self.api.post(B + f"erstmuster/{eid}/abschliessen/", {"entscheidung": "FREIGEGEBEN"}, format="json")
        self.assertEqual(r.status_code, 409)
        r = self.api.post(B + f"erstmuster/{eid}/abschliessen/",
                          {"entscheidung": "BEDINGT", "begruendung": "Sonderfreigabe 50 Stk"}, format="json")
        self.assertEqual((r.status_code, r.data["entscheidung"]), (200, "BEDINGT"))
        self.assertEqual(self.api.delete(B + f"merkmale/{mid}/").status_code, 409)
        self.assertEqual(self.api.get(B + "erstmuster/?status=QUATSCH").status_code, 400)
        self.assertEqual(self.api.get(B + "protokoll/?empb=" + str(eid)).data["count"], 4)
        r = self.api.get(B + "kennzahlen/")
        self.assertEqual((r.status_code, r.data["aktiv"]), (200, 1))


class OberflaecheTests(Basis):
    def test_seiten_und_ablauf(self):
        self.client.force_login(self.qs)
        pm = self.pm()
        k = pm.kalibrierungen.get()
        r = self.achtd()
        b = self.empb(pm)
        m = b.merkmale.get(position=1)
        self.assertEqual(self.client.post(reverse("pruefmittel:index")).status_code, 302)
        for name, args in (("index", []), ("liste", []), ("neu", []), ("detail", [pm.pk]), ("bearbeiten", [pm.pk]),
                           ("kalibrierungen", []), ("achtd_liste", []), ("achtd_neu", []), ("achtd_detail", [r.pk]),
                           ("empb_liste", []), ("empb_neu", []), ("empb_detail", [b.pk]),
                           ("merkmal_bearbeiten", [b.pk, m.pk]), ("protokoll", [])):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(f"pruefmittel:{name}", args=args)).status_code, 200)
        self.assertEqual(self.client.get(reverse("pruefmittel:kalibrierung_pdf", args=[k.pk])).status_code, 200)
        # Messwerte für alle Zeilen auf einmal
        antwort = self.client.post(reverse("pruefmittel:empb_detail", args=[b.pk]),
                                   {"aktion": "messwerte", f"ist_{m.pk}": "10,2", f"befund_{m.pk}": "zu lang"})
        self.assertEqual(antwort.status_code, 302)
        m.refresh_from_db()
        self.assertEqual((m.istwert, m.ergebnis), (D("10.2"), "NIO"))
        # Prüfmittel anlegen über das Formular
        antwort = self.client.post(reverse("pruefmittel:neu"), {"bezeichnung": "Lehrring", "art": "LEHRE",
                                                                "intervall_monate": "24", "warn_tage": "30"})
        self.assertEqual(antwort.status_code, 302, antwort.content[:600])
        self.assertTrue(Pruefmittel.objects.filter(bezeichnung="Lehrring", intervall_monate=24).exists())

    def test_hilfe_artikel_zuordnung_und_rechtefilter(self):
        from apps.core import hilfe
        hilfe.neu_laden()
        self.assertEqual(hilfe.fuer_seite(self.qs, "pruefmittel:achtd_liste").slug, "pruefmittel")
        self.assertIn("pruefmittel", {x.slug for x in hilfe.sichtbare(self.prod)})
        self.assertNotIn("pruefmittel", {x.slug for x in hilfe.sichtbare(self.gast)})

    def test_query_budget_listen(self):
        for i in range(6):
            pm = self.pm(bezeichnung=f"Prüfmittel {i}", kalibriert_vor=10 + i * 70)
            self.achtd(titel=f"8D {i}", partner=self.kunde, artikel=self.artikel)
            self.empb(pm if pm.verwendbar() else None)
        self.client.force_login(self.qs)
        api = APIClient()
        api.force_authenticate(self.qs)
        seiten = ("index", "liste", "kalibrierungen", "achtd_liste", "empb_liste", "protokoll")
        urls = [reverse(f"pruefmittel:{n}") for n in seiten] + [reverse("pruefmittel:liste") + "?filter=bald"]
        api_urls = [f"/api/v1/pruefmittel/{n}/" for n in ("pruefmittel", "kalibrierungen", "8d", "erstmuster",
                                                          "merkmale", "protokoll", "kennzahlen")]
        for url in urls + api_urls:
            client = api if url.startswith("/api/") else self.client
            client.get(url)                                  # Caches (Rechte/Menü) aufwärmen
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, f"{url}: {len(ctx)} Queries")
