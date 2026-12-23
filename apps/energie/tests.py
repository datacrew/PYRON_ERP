"""Tests Energie & Medien (P6 D6): Erfassen je Datenquelle (Menge, Zählerablesung, Berechnung), Kennzeichnung von
Schätzungen, Prüfungen, Aufteilung auf Fertigungsaufträge (Vorgabezeit, Gutmenge, manuell), Storno, Auswertung ohne
Doppelzählung, Datenbank-Trigger, Rechte, Oberfläche, Abfragebudget und Registrierung."""
from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import resolve, reverse
from django.utils import timezone

from apps.core.models import Modul, Nummernkreis
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import hat_recht
from apps.core.profile import PROFILE
from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag, Rueckmeldung
from apps.stammdaten.models import Arbeitsplatz, Artikel, Einheit, Steuersatz

from . import services
from .models import EnergieFehler, Erfassung, Medium, Messstelle, Protokoll

User = get_user_model()
E = Erfassung
D = Decimal


class Basis(TestCase):
    """Eigene Testdaten (Präfix ENTX): Arbeitsplatz ENTX-AP mit Stromzähler, zwei laufende Aufträge mit
    Rückmeldungen am Arbeitsplatz (FA1: 1 h Rüsten + 10 × 6 min = 2 h, FA2: 0 h Rüsten + 30 × 6 min = 3 h)."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        for name in ("admin", "leitung", "meister", "produktion", "gast", "terminal", "betriebsrat", "einkauf",
                     "buchhaltung", "lager"):
            setattr(cls, name, User.objects.get(username=name))
        cls.heute = timezone.localdate()
        cls.strom = Medium.objects.get(code="STROM")
        cls.wasser = Medium.objects.get(code="WASSER")
        stk, ust = Einheit.objects.get(code="Stk"), Steuersatz.objects.get(code="UST19")
        art = Artikel.objects.create(artikelnummer="E-ENTX-1", bezeichnung="Energie-Testteil",
                                     art=Artikel.Art.FERTIGARTIKEL, einheit=stk, steuersatz=ust)
        cls.ap = Arbeitsplatz.objects.create(code="ENTX-AP", bezeichnung="Energie-Testplatz")
        cls.fa1 = Fertigungsauftrag.objects.create(nummer="ENTX-FA1", artikel=art, menge=D(10),
                                                   status=Fertigungsauftrag.Status.IN_ARBEIT, gut_menge=D(10))
        cls.fa2 = Fertigungsauftrag.objects.create(nummer="ENTX-FA2", artikel=art, menge=D(30),
                                                   status=Fertigungsauftrag.Status.IN_ARBEIT, gut_menge=D(30))
        cls.fa_entwurf = Fertigungsauftrag.objects.create(nummer="ENTX-FA3", artikel=art, menge=D(1),
                                                          status=Fertigungsauftrag.Status.ENTWURF)
        tz = timezone.get_current_timezone()
        mittag = timezone.make_aware(datetime.combine(cls.heute - timedelta(days=2), time(12, 0)), tz)
        for fa, ruesten, gut in ((cls.fa1, D(60), D(10)), (cls.fa2, D(0), D(30))):
            ag = FAArbeitsgang.objects.create(auftrag=fa, position=10, bezeichnung="Fräsen", arbeitsplatz=cls.ap,
                                              ruestzeit_min=ruesten, stueckzeit_min=D(6))
            Rueckmeldung.objects.create(arbeitsgang=ag, zeitpunkt=mittag, gut_menge=gut)
        cls.zaehler = services.messstelle_speichern(
            Messstelle(code="ENTX-Z1", bezeichnung="Stromzähler Testplatz", medium=cls.strom, arbeitsplatz=cls.ap,
                       faktor=D(1)), cls.leitung)

    def erfassen(self, **kw):
        daten = {"medium": self.strom, "datenquelle": E.Datenquelle.MESSGERAET, "bis": self.heute - timedelta(days=1),
                 "von": self.heute - timedelta(days=7), "menge": D("100"), "arbeitsplatz": self.ap}
        daten.update(kw)
        return services.erfassen(self.leitung, **daten)


class ErfassenTests(Basis):
    def test_menge_messgeraet(self):
        erf, hinweise = self.erfassen()
        self.assertTrue(erf.nummer.startswith("EN-"))
        self.assertEqual((erf.menge, erf.einheit, erf.geschaetzt, erf.zuordnung), (D(100), "kWh", False, "DIREKT"))
        self.assertEqual(hinweise, [])
        self.assertEqual(erf.protokoll.get().aktion, Protokoll.Aktion.ERFASST)

    def test_schaetzung_braucht_grundlage(self):
        with self.assertRaisesMessage(EnergieFehler, "Grundlage der Schätzung"):
            self.erfassen(datenquelle=E.Datenquelle.SCHAETZUNG)
        with self.assertRaisesMessage(EnergieFehler, "Grundlage der Schätzung"):
            self.erfassen(geschaetzt=True)
        erf, _ = self.erfassen(datenquelle=E.Datenquelle.SCHAETZUNG, schaetzgrundlage="Vorjahreswert")
        self.assertTrue(erf.geschaetzt)
        self.assertEqual(erf.schaetzgrundlage, "Vorjahreswert")
        # Rechnung mit Haken „geschätzt" (z. B. Abschlagsrechnung)
        erf, _ = self.erfassen(datenquelle=E.Datenquelle.RECHNUNG, geschaetzt=True, schaetzgrundlage="Abschlag",
                               von=self.heute - timedelta(days=60), bis=self.heute - timedelta(days=31))
        self.assertTrue(erf.geschaetzt)

    def test_gemessen_ohne_grundlage(self):
        erf, _ = self.erfassen(schaetzgrundlage="wird verworfen")
        self.assertEqual((erf.geschaetzt, erf.schaetzgrundlage), (False, ""))

    def test_berechnung_ist_schaetzung(self):
        erf, _ = self.erfassen(datenquelle=E.Datenquelle.BERECHNUNG, menge=None, leistung_kw=D("7.5"),
                               laufzeit_h=D(16), lastfaktor=D(80))
        self.assertEqual(erf.menge, D("96.0000"))
        self.assertTrue(erf.geschaetzt)
        self.assertIn("7,5 kW × Laufzeit 16 h × Lastfaktor 80 %", erf.schaetzgrundlage)
        self.assertEqual(erf.berechnung["leistung_kw"], "7.5")
        with self.assertRaisesMessage(EnergieFehler, "nur für Medien in kWh oder MWh"):
            self.erfassen(medium=self.wasser, datenquelle=E.Datenquelle.BERECHNUNG, menge=None, leistung_kw=D(1),
                          laufzeit_h=D(1))
        with self.assertRaisesMessage(EnergieFehler, "Lastfaktor"):
            self.erfassen(datenquelle=E.Datenquelle.BERECHNUNG, menge=None, leistung_kw=D(1), laufzeit_h=D(1),
                          lastfaktor=D(120))

    def test_zaehlerablesung(self):
        z = self.zaehler
        with self.assertRaisesMessage(EnergieFehler, "Erste Ablesung"):
            self.erfassen(datenquelle=E.Datenquelle.ZAEHLER, messstelle=z, medium=None, arbeitsplatz=None,
                          menge=None, stand_neu=D(1000))
        erste, _ = self.erfassen(datenquelle=E.Datenquelle.ZAEHLER, messstelle=z, medium=None, arbeitsplatz=None,
                                 menge=None, stand_alt=D(1000), stand_neu=D(1250), von=self.heute - timedelta(days=20),
                                 bis=self.heute - timedelta(days=10))
        self.assertEqual((erste.menge, erste.arbeitsplatz, erste.medium), (D(250), self.ap, self.strom))
        self.assertFalse(erste.geschaetzt)
        # zweite Ablesung: Vorstand und Zeitraumbeginn aus der letzten Ablesung
        zweite, hinweise = self.erfassen(datenquelle=E.Datenquelle.ZAEHLER, messstelle=z, medium=None,
                                         arbeitsplatz=None, menge=None, von=None, stand_neu=D("1400.5"),
                                         bis=self.heute - timedelta(days=1))
        self.assertEqual((zweite.stand_alt, zweite.menge, zweite.von), (D(1250), D("150.5"),
                                                                        self.heute - timedelta(days=9)))
        self.assertEqual(hinweise, [])
        with self.assertRaisesMessage(EnergieFehler, "muss größer als der alte"):
            self.erfassen(datenquelle=E.Datenquelle.ZAEHLER, messstelle=z, medium=None, arbeitsplatz=None,
                          menge=None, von=None, stand_neu=D(1400), bis=self.heute)

    def test_zaehler_faktor_und_abweichender_vorstand(self):
        gas = Medium.objects.get(code="ERDGAS")
        ms = services.messstelle_speichern(Messstelle(code="ENTX-G", bezeichnung="Gas", medium=gas,
                                                      arbeitsplatz=self.ap, faktor=D("10.5")))
        self.erfassen(datenquelle=E.Datenquelle.ZAEHLER, messstelle=ms, medium=None, menge=None, stand_alt=D(0),
                      stand_neu=D(2), bis=self.heute - timedelta(days=5))
        erf, hinweise = self.erfassen(datenquelle=E.Datenquelle.ZAEHLER, messstelle=ms, medium=None, menge=None,
                                      stand_alt=D(3), stand_neu=D(4), von=None, bis=self.heute)
        self.assertEqual(erf.menge, D("10.5"))
        self.assertIn("weicht von der letzten Ablesung", hinweise[0])
        # Medium und Faktor fest nach erster Erfassung
        ms.faktor = D(1)
        with self.assertRaises(EnergieFehler):
            services.messstelle_speichern(ms)

    def test_pruefungen(self):
        with self.assertRaisesMessage(EnergieFehler, "mindestens einen Bezug"):
            self.erfassen(arbeitsplatz=None)
        with self.assertRaisesMessage(EnergieFehler, "Zukunft"):
            self.erfassen(bis=self.heute + timedelta(days=1), von=self.heute)
        with self.assertRaisesMessage(EnergieFehler, "nicht vor dem Beginn"):
            self.erfassen(von=self.heute, bis=self.heute - timedelta(days=1))
        with self.assertRaisesMessage(EnergieFehler, "höchstens 366 Tage"):
            self.erfassen(von=self.heute - timedelta(days=400), bis=self.heute)
        with self.assertRaisesMessage(EnergieFehler, "größer als 0"):
            self.erfassen(menge=D(0))
        with self.assertRaisesMessage(EnergieFehler, "Entwurf"):
            self.erfassen(auftrag=self.fa_entwurf)
        with self.assertRaisesMessage(EnergieFehler, "misst Strom"):
            self.erfassen(medium=self.wasser, messstelle=self.zaehler)
        with self.assertRaisesMessage(EnergieFehler, "spätere Schnittstelle"):
            self.erfassen(datenquelle=E.Datenquelle.AUTOMATISCH)
        with self.assertRaisesMessage(EnergieFehler, "Aufteilungen entstehen nur"):
            self.erfassen(zuordnung=E.Zuordnung.MANUELL)

    def test_doppelerfassung_hinweis(self):
        self.erfassen()
        _, hinweise = self.erfassen(von=self.heute - timedelta(days=3), bis=self.heute - timedelta(days=2))
        self.assertIn("Mögliche Doppelerfassung", hinweise[0])
        _, hinweise = self.erfassen(medium=self.wasser)
        self.assertEqual(hinweise, [])

    def test_ereignis(self):
        with mock.patch.object(services, "veroeffentlichen") as ev:
            erf, _ = self.erfassen()
        ev.assert_called_once_with("energie.erfasst", erfassung=erf.pk, nummer=erf.nummer, medium="STROM",
                                   menge="100.0000", einheit="kWh", geschaetzt=False)

    def test_medium_einheit_fest(self):
        self.erfassen()
        self.strom.einheit = "MWh"
        with self.assertRaises(EnergieFehler):
            services.medium_speichern(self.strom)
        self.strom.refresh_from_db()
        self.strom.preis_je_einheit = D("0.25")
        services.medium_speichern(self.strom, self.leitung)   # Preis bleibt änderbar
        self.assertTrue(Protokoll.objects.filter(aktion=Protokoll.Aktion.MEDIUM, bezug="STROM").exists())


class AufteilungTests(Basis):
    def test_vorschlag(self):
        erf, _ = self.erfassen()
        v = {z["nummer"]: z for z in services.aufteilungsvorschlag(erf)}
        self.assertEqual(set(v), {"ENTX-FA1", "ENTX-FA2"})
        self.assertEqual((v["ENTX-FA1"]["stunden"], v["ENTX-FA1"]["gut"]), (D(2), D(10)))
        self.assertEqual((v["ENTX-FA2"]["stunden"], v["ENTX-FA2"]["gut"]), (D(3), D(30)))
        # außerhalb des Zeitraums keine Vorschläge
        alt, _ = self.erfassen(von=self.heute - timedelta(days=60), bis=self.heute - timedelta(days=50))
        self.assertEqual(services.aufteilungsvorschlag(alt), [])

    def test_laufzeit_mit_rundungsrest(self):
        erf, _ = self.erfassen(menge=D(100), datenquelle=E.Datenquelle.SCHAETZUNG, schaetzgrundlage="Vorjahr")
        neu = services.aufteilen(erf, E.Zuordnung.LAUFZEIT, [(self.fa1, D(1)), (self.fa2, D(2))], self.leitung)
        mengen = {e.auftrag.nummer: e.menge for e in neu}
        self.assertEqual(mengen, {"ENTX-FA1": D("33.3333"), "ENTX-FA2": D("66.6667")})
        self.assertEqual(sum(mengen.values()), D(100))
        for e in neu:   # Datenquelle und Schätzkennzeichen werden übernommen
            self.assertEqual((e.quelle, e.datenquelle, e.geschaetzt, e.schaetzgrundlage, e.arbeitsplatz),
                             (erf, "SCHAETZUNG", True, "Vorjahr", self.ap))
        self.assertEqual(services.aufteilbar(neu[0]), "Eine Aufteilung lässt sich nicht weiter aufteilen.")
        with self.assertRaisesMessage(EnergieFehler, "bereits aufgeteilt"):
            services.aufteilen(erf, E.Zuordnung.MENGE, [(self.fa1, D(1))])

    def test_manuell_rest(self):
        erf, _ = self.erfassen(menge=D(100))
        services.aufteilen(erf, E.Zuordnung.MANUELL, [(self.fa1, D(40))])
        self.assertEqual(services.aufgeteilt(erf), D(40))
        with self.assertRaisesMessage(EnergieFehler, "übersteigt den noch nicht aufgeteilten Rest"):
            services.aufteilen(erf, E.Zuordnung.MANUELL, [(self.fa2, D("60.0001"))])
        services.aufteilen(erf, E.Zuordnung.MANUELL, [(self.fa2, D(60))])
        self.assertEqual(services.aufgeteilt(erf), D(100))

    def test_pruefungen(self):
        erf, _ = self.erfassen()
        with self.assertRaisesMessage(EnergieFehler, "nur einmal"):
            services.aufteilen(erf, E.Zuordnung.MENGE, [(self.fa1, D(1)), (self.fa1, D(2))])
        with self.assertRaisesMessage(EnergieFehler, "Entwurf"):
            services.aufteilen(erf, E.Zuordnung.MENGE, [(self.fa_entwurf, D(1))])
        with self.assertRaisesMessage(EnergieFehler, "mindestens einen"):
            services.aufteilen(erf, E.Zuordnung.MENGE, [(self.fa1, D(0))])
        direkt, _ = self.erfassen(auftrag=self.fa1)
        self.assertIn("bereits einem Fertigungsauftrag", services.aufteilbar(direkt))

    def test_storno_mit_aufteilungen(self):
        erf, _ = self.erfassen()
        neu = services.aufteilen(erf, E.Zuordnung.MENGE, [(self.fa1, D(10)), (self.fa2, D(30))])
        with self.assertRaisesMessage(EnergieFehler, "Stornogrund"):
            services.stornieren(erf, " ")
        self.assertEqual(services.stornieren(erf, "Falscher Zähler", self.leitung), 3)
        for e in [erf] + neu:
            e.refresh_from_db()
            self.assertEqual((e.status, e.storno_grund), (E.Status.STORNIERT, "Falscher Zähler"))
        with self.assertRaisesMessage(EnergieFehler, "bereits storniert"):
            services.stornieren(erf, "nochmal")
        # einzelne Aufteilung stornieren gibt den Rest wieder frei
        erf2, _ = self.erfassen(medium=self.wasser, menge=D(10))
        a = services.aufteilen(erf2, E.Zuordnung.MANUELL, [(self.fa1, D(4))])[0]
        services.stornieren(a, "falscher Auftrag")
        self.assertEqual(services.aufgeteilt(erf2), D(0))


class AuswertungTests(Basis):
    def test_summen_ohne_doppelzaehlung(self):
        self.strom.preis_je_einheit = D("0.2")
        services.medium_speichern(self.strom)
        gemessen, _ = self.erfassen(menge=D(300))
        self.erfassen(menge=D(100), datenquelle=E.Datenquelle.SCHAETZUNG, schaetzgrundlage="Vergleich",
                      von=self.heute - timedelta(days=30), bis=self.heute - timedelta(days=20))
        services.aufteilen(gemessen, E.Zuordnung.LAUFZEIT, [(self.fa1, D(2)), (self.fa2, D(3))])
        storno, _ = self.erfassen(menge=D(999), auftrag=self.fa1, arbeitsplatz=None)
        services.stornieren(storno, "Tippfehler")
        a = services.auswertung(self.heute - timedelta(days=40), self.heute)
        z = next(m for m in a["medien"] if m["medium"] == self.strom)
        self.assertEqual((z["gesamt"], z["gemessen"], z["geschaetzt"], z["schaetzanteil"], z["anzahl"]),
                         (D(400), D(300), D(100), D("25.0"), 2))
        self.assertEqual((z["aufgeteilt"], z["kosten"]), (D(300), D("80.00")))
        ap = [r for r in a["arbeitsplaetze"] if r["arbeitsplatz__code"] == "ENTX-AP"]
        self.assertEqual(ap[0]["menge"], D(400))
        fa = {r["auftrag__nummer"]: r for r in a["auftraege"] if r["medium"] == self.strom}
        self.assertEqual((fa["ENTX-FA1"]["menge"], fa["ENTX-FA2"]["menge"]), (D(120), D(180)))
        self.assertEqual(fa["ENTX-FA1"]["je_stueck"], D(12))
        # Zeitraumzuordnung nach Ende „bis"
        a = services.auswertung(self.heute - timedelta(days=5), self.heute)
        z = next(m for m in a["medien"] if m["medium"] == self.strom)
        self.assertEqual(z["gesamt"], D(300))
        a = services.auswertung(self.heute - timedelta(days=40), self.heute, medium=self.wasser)
        self.assertEqual(a["medien"], [])


class TriggerTests(Basis):
    def test_trigger_vorhanden(self):
        with connection.cursor() as c:
            c.execute("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'en\\_%%' AND NOT tgisinternal")
            namen = {r[0] for r in c.fetchall()}
        self.assertEqual(namen, {"en_protokoll_unveraenderlich", "en_erfassung_schutz", "en_medium_schutz"})

    def test_erfassung_unveraenderlich(self):
        erf, _ = self.erfassen()
        for feld in ({"menge": D(1)}, {"geschaetzt": True, "schaetzgrundlage": "x"}, {"datenquelle": "RECHNUNG"},
                     {"bis": self.heute - timedelta(days=2)}, {"arbeitsplatz": None, "auftrag": self.fa1}):
            with self.subTest(feld=feld), self.assertRaises(DatabaseError), transaction.atomic():
                Erfassung.objects.filter(pk=erf.pk).update(**feld)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Erfassung.objects.filter(pk=erf.pk).delete()
        with self.assertRaises(DatabaseError), transaction.atomic():   # Storno ohne Grund
            Erfassung.objects.filter(pk=erf.pk).update(status="STORNIERT", storniert_am=timezone.now())
        with self.assertRaises(DatabaseError), transaction.atomic():   # Stornoangaben ohne Storno
            Erfassung.objects.filter(pk=erf.pk).update(storno_grund="x")
        services.stornieren(erf, "korrekt")
        with self.assertRaises(DatabaseError), transaction.atomic():   # Storno ist endgültig
            Erfassung.objects.filter(pk=erf.pk).update(status="GUELTIG")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Erfassung.objects.filter(pk=erf.pk).update(storno_grund="anders")
        # Benutzerverweise (ON DELETE SET NULL) bleiben möglich
        Erfassung.objects.filter(pk=erf.pk).update(erfasst_von=None, storniert_von=None)

    def test_protokoll_unveraenderlich(self):
        erf, _ = self.erfassen()
        p = erf.protokoll.get()
        with self.assertRaises(EnergieFehler):
            p.save()
        with self.assertRaises(EnergieFehler):
            p.delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Protokoll.objects.filter(pk=p.pk).update(text="x")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Protokoll.objects.filter(pk=p.pk).delete()

    def test_medium_schutz(self):
        Medium.objects.filter(pk=self.wasser.pk).update(einheit="l")   # ohne Erfassung erlaubt
        self.erfassen()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Medium.objects.filter(pk=self.strom.pk).update(einheit="MWh")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Medium.objects.filter(pk=self.strom.pk).update(code="ELEKTRO")
        Medium.objects.filter(pk=self.strom.pk).update(bezeichnung="Strom (Netz)", aktiv=True)


class OberflaecheTests(Basis):
    def test_ablauf_ueber_oberflaeche(self):
        self.client.force_login(self.produktion)   # Produktion: lesen/anlegen
        bis = (self.heute - timedelta(days=1)).isoformat()
        von = (self.heute - timedelta(days=7)).isoformat()
        r = self.client.get(reverse("energie:neu") + "?art=berechnung")
        self.assertContains(r, "Nennleistung (kW)")
        self.assertNotContains(r, 'name="stand_neu"')
        r = self.client.post(reverse("energie:neu") + "?art=berechnung", {
            "medium": self.strom.pk, "leistung_kw": "5,5", "laufzeit_h": "10", "lastfaktor": "100", "von": von,
            "bis": bis, "arbeitsplatz": self.ap.pk, "zuordnung": "DIREKT"})
        erf = Erfassung.objects.get(arbeitsplatz=self.ap, datenquelle="BERECHNUNG")
        self.assertRedirects(r, reverse("energie:detail", args=[erf.pk]))
        self.assertEqual((erf.menge, erf.geschaetzt), (D(55), True))
        r = self.client.get(reverse("energie:detail", args=[erf.pk]))
        self.assertContains(r, "Schätzung")
        self.assertContains(r, "Nennleistung 5,5 kW")
        self.assertContains(r, "Auf Aufträge aufteilen")
        self.assertNotContains(r, 'name="grund"')        # Produktion darf nicht stornieren
        # Ablesung über Messstelle
        r = self.client.get(reverse("energie:neu") + f"?art=ablesung&messstelle={self.zaehler.pk}")
        self.assertContains(r, "Zählerstand neu")
        r = self.client.post(reverse("energie:neu") + "?art=ablesung", {
            "messstelle": self.zaehler.pk, "stand_alt": "100", "stand_neu": "180", "von": von, "bis": bis,
            "zuordnung": "DIREKT"}, follow=True)
        self.assertContains(r, "Mögliche Doppelerfassung")
        abl = Erfassung.objects.get(datenquelle="ZAEHLER")
        self.assertEqual((abl.menge, abl.arbeitsplatz, abl.geschaetzt), (D(80), self.ap, False))
        # Fehler werden im Formular gezeigt
        r = self.client.post(reverse("energie:neu"), {"medium": self.strom.pk, "menge": "5", "datenquelle":
                                                      "SCHAETZUNG", "von": von, "bis": bis, "zuordnung": "DIREKT",
                                                      "arbeitsplatz": self.ap.pk})
        self.assertContains(r, "Grundlage der Schätzung")
        # Aufteilen mit Vorschlag
        url = reverse("energie:aufteilen", args=[erf.pk])
        r = self.client.get(url)
        self.assertContains(r, "ENTX-FA1")
        r = self.client.post(url, {"methode": "LAUFZEIT", "v_auftrag_0": self.fa1.pk, "v_wert_0": "2",
                                   "v_auftrag_1": self.fa2.pk, "v_wert_1": "3,0"})
        self.assertRedirects(r, reverse("energie:detail", args=[erf.pk]))
        self.assertEqual(sorted(a.menge for a in erf.aufteilungen.all()), [D(22), D(33)])
        # Liste und Filter
        r = self.client.get(reverse("energie:index") + "?schaetzung=ja")
        self.assertContains(r, erf.nummer)
        self.assertNotContains(r, abl.nummer)
        r = self.client.get(reverse("energie:auswertung"))
        self.assertContains(r, "Je Fertigungsauftrag")
        self.assertContains(r, "ENTX-FA2")
        # Storno durch Fertigungsleitung
        self.assertEqual(self.client.post(reverse("energie:stornieren", args=[erf.pk]), {"grund": "x"}).status_code,
                         403)
        self.client.force_login(self.meister)
        r = self.client.post(reverse("energie:stornieren", args=[erf.pk]), {"grund": "Laufzeit falsch"}, follow=True)
        self.assertContains(r, "mit 2 Aufteilungen")
        self.assertContains(r, "Laufzeit falsch")

    def test_stammdaten(self):
        self.client.force_login(self.meister)
        r = self.client.post(reverse("energie:medium_neu"), {"code": "STICK", "bezeichnung": "Stickstoff",
                                                             "einheit": "Nm³", "preis_je_einheit": "0,12",
                                                             "reihenfolge": "60", "aktiv": "on"})
        self.assertRedirects(r, reverse("energie:medien"))
        stick = Medium.objects.get(code="STICK")
        self.assertEqual(stick.preis_je_einheit, D("0.12"))
        r = self.client.post(reverse("energie:messstelle_neu"), {"code": "ENTX-N2", "bezeichnung": "N2-Zähler",
                                                                 "medium": stick.pk, "faktor": "1", "aktiv": "on"})
        self.assertRedirects(r, reverse("energie:messstellen"))
        r = self.client.get(reverse("energie:messstellen"))
        self.assertContains(r, "ENTX-N2")
        r = self.client.get(reverse("energie:protokoll") + "?aktion=MESSSTELLE")
        self.assertContains(r, "ENTX-N2")
        self.client.force_login(self.produktion)
        self.assertEqual(self.client.get(reverse("energie:medium_neu")).status_code, 403)

    def test_rechte(self):
        erf, _ = self.erfassen()
        lesend = [reverse("energie:index"), reverse("energie:index") + "?status=alle&q=EN",
                  reverse("energie:detail", args=[erf.pk]), reverse("energie:auswertung"),
                  reverse("energie:medien"), reverse("energie:messstellen"), reverse("energie:protokoll")]
        for u in (self.admin, self.leitung, self.meister, self.produktion, self.gast, self.buchhaltung):
            self.client.force_login(u)
            for url in lesend:
                with self.subTest(benutzer=u.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)
        for u in (self.terminal, self.betriebsrat, self.einkauf, self.lager):
            self.client.force_login(u)
            for url in lesend:
                with self.subTest(benutzer=u.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
        for u in (self.gast, self.buchhaltung):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse("energie:neu")).status_code, 403)
            self.assertEqual(self.client.get(reverse("energie:aufteilen", args=[erf.pk])).status_code, 403)
            self.assertEqual(self.client.post(reverse("energie:stornieren", args=[erf.pk]),
                                              {"grund": "x"}).status_code, 403)
        self.assertTrue(hat_recht(self.meister, "energie", "loeschen"))
        self.assertFalse(hat_recht(self.produktion, "energie", "loeschen"))
        self.assertFalse(hat_recht(self.produktion, "energie", "aendern"))

    def test_abfragebudget(self):
        erf = None
        for i in range(30):
            erf, _ = self.erfassen(menge=D(i + 1), von=self.heute - timedelta(days=i + 1),
                                   bis=self.heute - timedelta(days=i + 1),
                                   auftrag=None if i % 2 else self.fa1)
        services.aufteilen(erf, E.Zuordnung.MENGE, [(self.fa1, D(1)), (self.fa2, D(2))])
        for i in range(12):
            services.messstelle_speichern(Messstelle(code=f"ENTX-M{i}", bezeichnung="Zähler", medium=self.strom,
                                                     arbeitsplatz=self.ap))
        self.client.force_login(self.leitung)
        urls = [reverse("energie:index"), reverse("energie:index") + "?status=alle&schaetzung=nein",
                reverse("energie:auswertung"), reverse("energie:medien"), reverse("energie:messstellen"),
                reverse("energie:protokoll"), reverse("energie:detail", args=[erf.pk]),
                reverse("energie:aufteilen", args=[self.erfassen(medium=self.wasser)[0].pk])]
        for url in urls:
            self.client.get(url)
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE, url)


class RegistrierungTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)

    def test_modul_profile_ereignis_url(self):
        from apps.core.events import EREIGNISSE
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER
        from apps.core.signals import AUSGESCHLOSSEN

        self.assertEqual(Modul.objects.get(code="energie").name, "Energie & Medien")
        for profil in ("Leitung", "Fertigungsleitung"):
            self.assertEqual(list(PROFILE[profil][1]["energie"]), ["lesen", "anlegen", "aendern", "loeschen"])
        self.assertEqual(list(PROFILE["Instandhaltung"][1]["energie"]), ["lesen", "anlegen", "aendern"])
        self.assertEqual(list(PROFILE["Produktion"][1]["energie"]), ["lesen", "anlegen"])
        for profil in ("Arbeitsvorbereitung", "Qualitätsbeauftragter", "Buchhaltung"):
            self.assertEqual(list(PROFILE[profil][1]["energie"]), ["lesen"])
        for profil in ("Terminal", "Hallenmonitor", "Betriebsrat", "Sachbearbeiter Einkauf", "Vertrieb", "Lagerist"):
            self.assertNotIn("energie", PROFILE[profil][1])
        self.assertIn("energie.erfasst", EREIGNISSE)
        self.assertEqual(resolve("/energie/").view_name, "energie:index")
        for m in ("medium", "messstelle", "erfassung", "protokoll"):
            self.assertIn(f"energie.{m}", AUSGESCHLOSSEN)
        for t in ("en_protokoll_unveraenderlich", "en_erfassung_schutz", "en_medium_schutz"):
            self.assertIn(t, PFLICHT_TRIGGER)
        self.assertTrue(Nummernkreis.objects.filter(code="ENERGIE", praefix="EN-").exists())
        self.assertEqual(set(Medium.objects.values_list("code", flat=True)),
                         {"STROM", "ERDGAS", "WASSER", "DRUCKLUFT", "WAERME"})
        self.assertEqual(Medium.objects.get(code="DRUCKLUFT").einheit, "Nm³")
