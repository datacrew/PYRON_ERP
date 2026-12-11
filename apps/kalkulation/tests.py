"""Tests Kalkulation (P5 D1): Umlageverfahren (Lehrbuchbeispiele), Zuschlagsrechnung, BAB mit Periodenabgrenzung,
Sätze mit Gültigkeitszeitraum, Vor-/Angebotskalkulation, Soll/Ist, GoBD (Trigger, keine Rückwirkung), Rechte, API.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.fibu import services as fibu
from apps.produktion import services as prod
from apps.stammdaten.models import Arbeitsplatz, Artikel

from . import services as S
from .models import (BABKostenzeile, BABPeriode, Kalkulation, KalkulationFehler, Kostenart, Kostenstelle,
                     Leistungsbeziehung, Verteilungsschluessel, Zuschlagssatz)

D = Decimal

# Lehrbuchbeispiel: zwei Vorkostenstellen mit gegenseitigem Leistungsaustausch
PRIMAER = {"V1": D(10000), "V2": D(5000), "M": D(20000), "F": D(40000)}
LEISTUNGEN = {("V1", "V2"): 100, ("V1", "M"): 200, ("V1", "F"): 700,
              ("V2", "V1"): 50, ("V2", "M"): 150, ("V2", "F"): 300}


class UmlageTests(SimpleTestCase):
    def test_stufenleiterverfahren(self):
        kosten, umlagen, hinweise = S.umlage_stufenleiter(PRIMAER, ["V1", "V2"], LEISTUNGEN)
        # V1 (10.000 €, 1.000 Einheiten): 1.000 an V2, 2.000 an M, 7.000 an F; Rückleistung V2→V1 entfällt.
        # V2 (5.000 + 1.000 = 6.000 €, 450 Einheiten): 2.000 an M, 4.000 an F.
        self.assertEqual(dict(kosten), {"V1": D("0.00"), "V2": D("0.00"), "M": D("24000.00"), "F": D("51000.00")})
        self.assertEqual([u["verrechnungssatz"] for u in umlagen], [D("10.0000"), D("13.3333")])
        self.assertEqual(umlagen[1]["gesamt"], D("6000.00"))
        self.assertEqual(hinweise, [])

    def test_gleichungsverfahren(self):
        kosten, umlagen, hinweise = S.umlage_gleichung(PRIMAER, ["V1", "V2"], LEISTUNGEN)
        # 1.000 q1 = 10.000 + 50 q2 ; 500 q2 = 5.000 + 100 q1  →  q1 = 10,6061 ; q2 = 12,1212
        self.assertEqual([u["verrechnungssatz"] for u in umlagen], [D("10.6061"), D("12.1212")])
        self.assertEqual(dict(kosten), {"V1": D("0.00"), "V2": D("0.00"), "M": D("23939.39"), "F": D("51060.61")})
        self.assertEqual(sum(kosten.values()), D("75000.00"))
        self.assertEqual(hinweise, [])

    def test_gleichungsverfahren_nicht_loesbar_und_hinweise(self):
        with self.assertRaises(KalkulationFehler):
            S.umlage_gleichung({"V1": D(100), "V2": D(100)}, ["V1", "V2"], {("V1", "V2"): 1, ("V2", "V1"): 1})
        kosten, _, hinweise = S.umlage_stufenleiter({"V1": D(100), "M": D(0)}, ["V1"], {})
        self.assertEqual(kosten["V1"], D("100.00"))
        self.assertIn("nicht umgelegt", hinweise[0])
        _, _, hinweise = S.umlage_gleichung({"V1": D(100), "M": D(0)}, ["V1"], {})
        self.assertIn("keine Leistungsabgabe", hinweise[0])

    def test_verteilen_centgenau(self):
        self.assertEqual(list(S.verteilen(D(100), {"a": 1, "b": 1, "c": 1}).values()),
                         [D("33.34"), D("33.33"), D("33.33")])
        teile = S.verteilen(D("1000.01"), {"a": 3, "b": 7, "c": 0})
        self.assertEqual((list(teile), sum(teile.values())), (["a", "b"], D("1000.01")))
        self.assertEqual(S.verteilen(D(50), {"a": 0}), {})


class ZuschlagsrechnungTests(SimpleTestCase):
    def test_lehrbuchschema(self):
        erg = S.zuschlagsrechnung(mek=100, fl=50, mgk=10, fgk=120, vwgk=8, vtgk=5, gewinn=10, skonto=2, rabatt=10)
        s = erg["summen"]
        # MK 110 ; FK 50 + 60 = 110 ; HK 220 ; VwGK 17,60 ; VtGK 11 ; SK 248,60 ; Gewinn 24,86 ; BVP 273,46
        # ZVP = 273,46 / 0,98 = 279,04 ; LVP = 279,04 / 0,90 = 310,04
        self.assertEqual((s["MK"], s["FK"], s["HK"], s["VWGK"], s["VTGK"]),
                         (D("110.00"), D("110.00"), D("220.00"), D("17.60"), D("11.00")))
        self.assertEqual((s["SK"], s["GEWINN"], s["BVP"], s["ZVP"], s["LVP"]),
                         (D("248.60"), D("24.86"), D("273.46"), D("279.04"), D("310.04")))
        self.assertEqual(s["SKONTO"] + s["RABATT"], s["LVP"] - s["BVP"])

    def test_maschinen_sondereinzelkosten_und_stueck(self):
        erg = S.zuschlagsrechnung(mek=200, fl=100, maschine=80, sekf=20, sekv=10, mgk=5, fgk=50, vwgk=10, vtgk=0,
                                  menge=4)
        s = erg["summen"]
        self.assertEqual((s["FK"], s["HK"], s["SK"], s["LVP"]), (D("250.00"), D("460.00"), D("516.00"),
                                                                 D("516.00")))
        stueck = {z["code"]: z["stueck"] for z in erg["zeilen"]}
        self.assertEqual(stueck["SK"], D("129.0000"))


class Szenario(TestCase):
    """Demodaten + Kostenstellen (2 Vorkostenstellen, 4 Hauptkostenstellen), eine Gemeinkostenart (Konten
    4100–4199, Schlüssel 1:1), Leistungsbeziehungen wie im Smoke-Beispiel."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        U = get_user_model()
        cls.admin, cls.buchhaltung, cls.gast, cls.vertrieb, cls.einkauf = (
            U.objects.get(username=n) for n in ("admin", "buchhaltung", "gast", "vertrieb", "einkauf"))
        cls.ks = {}
        for nr, bereich, r in [("100", "VORKOSTENSTELLE", 1), ("200", "VORKOSTENSTELLE", 2), ("300", "MATERIAL", 3),
                               ("400", "FERTIGUNG", 4), ("500", "VERWALTUNG", 5), ("600", "VERTRIEB", 6)]:
            cls.ks[nr] = Kostenstelle.objects.create(nummer=nr, bezeichnung=f"KSt {nr}", bereich=bereich,
                                                     reihenfolge=r)
        cls.gk = Kostenart.objects.create(nummer="GK1", bezeichnung="Personal", konto_von="4100", konto_bis="4199")
        cls.mat = Kostenart.objects.create(nummer="MAT", bezeichnung="Fertigungsmaterial",
                                           art=Kostenart.Art.MATERIAL_EK)
        for k in cls.ks.values():
            Verteilungsschluessel.objects.create(kostenart=cls.gk, kostenstelle=k, anteil=1)
        Leistungsbeziehung.objects.create(von=cls.ks["100"], an=cls.ks["300"], menge=10)
        Leistungsbeziehung.objects.create(von=cls.ks["100"], an=cls.ks["400"], menge=30)
        Leistungsbeziehung.objects.create(von=cls.ks["200"], an=cls.ks["400"], menge=5)
        cls.b3100 = Artikel.objects.get(artikelnummer="B-3100")  # Handelsware, EK 3,20 €
        cls.f5000 = Artikel.objects.get(artikelnummer="F-5000")  # Stückliste + Arbeitsplan (MP-3, EP-63, SP-1)

    def saetze(self, ab=date(2026, 1, 1), mgk=10, fgk=120, vwgk=8, vtgk=5):
        for art, satz in (("MGK", mgk), ("FGK", fgk), ("VWGK", vwgk), ("VTGK", vtgk)):
            S.zuschlagssatz_anlegen(art, D(satz), ab)

    def periode(self, jahr=2026, monat=3, **felder):
        felder.setdefault("basis_material", D(10000))
        felder.setdefault("basis_lohn", D(5000))
        return S.periode_anlegen(jahr, monat, benutzer=self.buchhaltung, **felder)

    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()


class BABTests(Szenario):
    def test_bab_saetze_und_umlage(self):
        p = self.periode(monat=11)
        basis = D(p.ergebnis["fibu"]["GK1"])
        BABKostenzeile.objects.create(periode=p, kostenart=self.gk, betrag=D(6000) - basis)
        p = S.bab_berechnen(p)
        erg = p.ergebnis
        # 6.000 € je 1.000 € auf 6 Kostenstellen; KSt 100 → 300 (25 %) / 400 (75 %); KSt 200 → 400
        self.assertEqual(erg["endkosten"], {"100": "0.00", "200": "0.00", "300": "1250.00", "400": "2750.00",
                                            "500": "1000.00", "600": "1000.00"})
        self.assertEqual(erg["saetze"], {"MGK": "12.5000", "FGK": "55.0000", "VWGK": "5.2632", "VTGK": "5.2632"})
        self.assertEqual(erg["basis"]["hk_umsatz"], "19000.00")
        with self.assertRaises(KalkulationFehler):
            self.periode(monat=11)

    def test_gleichungsverfahren_im_bab(self):
        Leistungsbeziehung.objects.create(von=self.ks["200"], an=self.ks["100"], menge=5)
        p = self.periode(monat=5, verfahren=BABPeriode.Verfahren.GLEICHUNG)
        BABKostenzeile.objects.create(periode=p, kostenart=self.gk, betrag=D(6000) - D(p.ergebnis["fibu"]["GK1"]))
        erg = S.bab_berechnen(p).ergebnis
        end = {k: D(v) for k, v in erg["endkosten"].items()}
        self.assertEqual((end["100"], end["200"]), (D(0), D(0)))
        self.assertEqual(sum(end.values()), D(6000))
        # 40 q1 = 1.000 + 5 q2 ; 10 q2 = 1.000  →  q2 = 100 ; q1 = 37,50 → KSt 300 = 1.000 + 375
        self.assertEqual(end["300"], D("1375.00"))
        self.assertEqual(erg["saetze"]["MGK"], "13.7500")

    def test_periodenabgrenzung_fibu(self):
        # Fibu-Perioden bis 09/2026 sind in den Demodaten gesperrt → Abgrenzung am November prüfen
        vorher = S.primaerkosten(2026, 11)["fibu"]["GK1"]
        for datum, betrag in ((date(2026, 10, 31), 700), (date(2026, 11, 1), 1000), (date(2026, 11, 30), 200),
                              (date(2026, 12, 1), 2500)):
            fibu.buchen(datum, f"L-{datum:%m%d}", "Gehälter", [{"konto": "4120", "soll": str(betrag)},
                                                                {"konto": "1200", "haben": str(betrag)}])
        self.assertEqual(S.primaerkosten(2026, 11)["fibu"]["GK1"], vorher + D(1200))
        self.assertEqual(S.primaerkosten(2026, 12)["fibu"]["GK1"], D(2500))
        p = self.periode(monat=11)
        self.assertEqual(D(p.ergebnis["fibu"]["GK1"]), vorher + D(1200))
        self.assertEqual(sum(D(v) for v in p.ergebnis["kostenarten"][0]["werte"].values()), vorher + D(1200))
        # Einzelkosten mit Kostenstelle werden abgewiesen; ohne Kostenstelle erhöhen sie die Basis (wenn nicht manuell)
        with self.assertRaises(KalkulationFehler):
            S.kostenzeile_speichern(p, {"kostenart": self.mat, "kostenstelle": self.ks["300"], "betrag": D(5)})
        p.basis_material = None
        p.save()
        S.kostenzeile_speichern(p, {"kostenart": self.mat, "kostenstelle": None, "betrag": D(8000)})
        p.refresh_from_db()
        self.assertEqual(p.ergebnis["basis"]["material"], "8000.00")

    def test_abschluss_gobd_und_uebernahme(self):
        with self.assertRaises(KalkulationFehler):
            S.bab_abschliessen(self.periode(jahr=2027, monat=6))
        p = self.periode(monat=11)
        BABKostenzeile.objects.create(periode=p, kostenart=self.gk, betrag=D(6000) - D(p.ergebnis["fibu"]["GK1"]))
        with self.assertRaises(KalkulationFehler):
            S.saetze_uebernehmen(p)
        p = S.bab_abschliessen(p, self.buchhaltung)
        self.assertEqual((p.status, p.pruefsumme_ok), ("ABGESCHLOSSEN", True))
        for f in (lambda: S.bab_berechnen(p), lambda: S.periode_loeschen(p),
                  lambda: S.kostenzeile_speichern(p, {"kostenart": self.gk, "kostenstelle": None, "betrag": D(1)})):
            with self.assertRaises(KalkulationFehler):
                f()
        self.assertDbFehler(lambda: BABPeriode.objects.filter(pk=p.pk).update(bemerkung="x"))
        self.assertDbFehler(lambda: BABPeriode.objects.filter(pk=p.pk).delete())
        self.assertDbFehler(lambda: BABKostenzeile.objects.filter(periode=p).update(betrag=1))
        self.assertDbFehler(lambda: BABKostenzeile.objects.create(periode=p, kostenart=self.gk, betrag=1))
        neu = S.saetze_uebernehmen(p, benutzer=self.buchhaltung)
        self.assertEqual({(z.art, z.satz, z.gueltig_ab, z.quelle_id) for z in neu},
                         {("MGK", D("12.5000"), date(2026, 12, 1), p.pk), ("FGK", D("55.0000"), date(2026, 12, 1), p.pk),
                          ("VWGK", D("5.2632"), date(2026, 12, 1), p.pk), ("VTGK", D("5.2632"), date(2026, 12, 1), p.pk)})

    def test_trigger_prueft_pruefsumme(self):
        p = self.periode(monat=10)
        self.assertDbFehler(lambda: BABPeriode.objects.filter(pk=p.pk).update(status="ABGESCHLOSSEN",
                                                                              pruefsumme="0" * 64))


class SatzTests(Szenario):
    def test_gueltigkeit_und_vorgaenger(self):
        a = S.zuschlagssatz_anlegen("MGK", D(10), date(2026, 1, 1))
        b = S.zuschlagssatz_anlegen("MGK", D(12), date(2026, 7, 1))
        a.refresh_from_db()
        self.assertEqual((a.gueltig_bis, b.gueltig_bis), (date(2026, 6, 30), None))
        # Einfügen dazwischen: Vorgänger endet am Vortag, der neue am Vortag des Nachfolgers
        c = S.zuschlagssatz_anlegen("MGK", D(11), date(2026, 4, 1))
        a.refresh_from_db()
        self.assertEqual((a.gueltig_bis, c.gueltig_bis), (date(2026, 3, 31), date(2026, 6, 30)))
        self.assertEqual(S.zuschlag_gueltig("MGK", date(2025, 12, 31)), None)
        self.assertEqual([S.zuschlag_gueltig("MGK", t).satz for t in (date(2026, 3, 31), date(2026, 4, 1),
                                                                       date(2026, 6, 30), date(2026, 7, 1))],
                         [D(10), D(11), D(11), D(12)])
        with self.assertRaises(KalkulationFehler):
            S.zuschlagssatz_anlegen("MGK", D(9), date(2026, 7, 1))
        befristet = S.zuschlagssatz_anlegen("FGK", D(100), date(2026, 1, 1), gueltig_bis=date(2026, 12, 31))
        with self.assertRaises(KalkulationFehler):
            S.zuschlagssatz_anlegen("FGK", D(90), date(2026, 6, 1), gueltig_bis=date(2026, 8, 31))
        with self.assertRaises(KalkulationFehler):
            S.satz_aendern(c, {"gueltig_bis": date(2026, 8, 1)})
        S.satz_aendern(befristet, {"satz": D(105)})
        self.assertEqual(set(S.zuschlaege_gueltig(date(2026, 5, 1))), {"MGK", "FGK"})

    def test_stundensatz(self):
        mp3 = Arbeitsplatz.objects.get(code="MP-3")
        s1 = S.stundensatz_anlegen(mp3, D(40), date(2026, 1, 1), lohnsatz=D(30))
        S.stundensatz_anlegen(mp3, D(45), date(2026, 10, 1))
        s1.refresh_from_db()
        self.assertEqual(s1.gueltig_bis, date(2026, 9, 30))
        self.assertEqual(S.stundensaetze_gueltig(date(2026, 9, 30), [mp3.pk])[mp3.pk].maschinensatz, D(40))
        self.assertEqual(S.stundensaetze_gueltig(date(2026, 10, 1), [mp3.pk])[mp3.pk].lohnsatz, None)


class KalkulationTests(Szenario):
    def test_angebotskalkulation_handelsware(self):
        self.saetze()
        k = S.kalkulation_anlegen(self.vertrieb, art="ANGEBOT", artikel=self.b3100, menge=D(10),
                                  gewinn_prozent=D(10), skonto_prozent=D(2), rabatt_prozent=D(10),
                                  stichtag=date(2026, 12, 1))
        s = k.ergebnis["summen"]
        # MEK 32,00 ; MGK 3,20 ; HK 35,20 ; VwGK 2,82 ; VtGK 1,76 ; SK 39,78 ; BVP 43,76 ; ZVP 44,65 ; LVP 49,61
        self.assertEqual((s["MEK"], s["MGK"], s["HK"], s["VWGK"], s["VTGK"], s["SK"], s["BVP"], s["ZVP"], s["LVP"]),
                         ("32.00", "3.20", "35.20", "2.82", "1.76", "39.78", "43.76", "44.65", "49.61"))
        self.assertEqual((k.selbstkosten, k.angebotspreis, k.nummer[:10]), (D("39.78"), D("49.61"), "KALK-2026-"))
        self.assertEqual(set(k.ergebnis["saetze"]), {"MGK", "FGK", "VWGK", "VTGK"})

    def test_vorkalkulation_artikel_und_fa_wie_produktion(self):
        self.saetze()
        fa = prod.fa_anlegen(self.f5000, D(10))
        soll = prod.soll_kosten(fa)
        ka = S.kalkulation_anlegen(art="ARTIKEL", artikel=self.f5000, menge=D(10), stichtag=date(2026, 12, 1))
        kf = S.kalkulation_anlegen(art="FA", fertigungsauftrag=fa, stichtag=date(2026, 12, 1))
        self.assertEqual((kf.artikel, kf.menge), (self.f5000, D(10)))
        for k in (ka, kf):
            s = {c: D(v) for c, v in k.ergebnis["summen"].items()}
            self.assertAlmostEqual(s["MEK"], soll["material"], delta=D("0.05"))
            self.assertAlmostEqual(s["FL"], soll["lohn"], delta=D("0.05"))
            self.assertAlmostEqual(s["MASCH"], soll["platz"], delta=D("0.05"))
            self.assertEqual(s["FGK"], S.geld(s["FL"] * D("1.2")))
        self.assertEqual(len(kf.ergebnis["arbeitsgaenge"]), 4)
        self.assertTrue(any("Platzkostensatz aus dem Stamm" in h for h in kf.ergebnis["hinweise"]))
        # Stundensatz des Arbeitsplatzes ersetzt den Stamm-Platzkostensatz
        mp3 = Arbeitsplatz.objects.get(code="MP-3")
        S.stundensatz_anlegen(mp3, D(40), date(2026, 1, 1))
        k2 = S.kalkulation_neu_berechnen(kf)
        ag = [a for a in k2.ergebnis["arbeitsgaenge"] if a["arbeitsplatz"] == "MP-3"]
        self.assertEqual({a["maschinensatz"] for a in ag}, {"40.00"})
        self.assertAlmostEqual(D(k2.ergebnis["summen"]["MASCH"]) - D(kf.ergebnis["summen"]["MASCH"]),
                               sum(D(a["stunden"]) * 15 for a in ag), delta=D("0.02"))

    def test_kopf_pruefungen(self):
        fa = prod.fa_anlegen(self.f5000, D(5))
        with self.assertRaises(KalkulationFehler):
            S.kalkulation_anlegen(art="FA", artikel=self.f5000)
        with self.assertRaises(KalkulationFehler):
            S.kalkulation_anlegen(art="ARTIKEL", artikel=self.b3100, fertigungsauftrag=fa)
        k = S.kalkulation_anlegen(art="ARTIKEL", artikel=self.b3100)
        self.assertTrue(any("Kein Materialgemeinkosten" in h for h in k.ergebnis["hinweise"]))
        self.assertEqual(k.stichtag, S.heute())

    def test_keine_rueckwirkung(self):
        self.saetze()
        k = S.kalkulation_anlegen(art="ANGEBOT", artikel=self.b3100, menge=D(10), stichtag=date(2026, 6, 1))
        k = S.kalkulation_festschreiben(k, self.vertrieb)
        self.assertEqual((k.status, k.pruefsumme_ok), ("FESTGESCHRIEBEN", True))
        sk = k.selbstkosten
        mgk = Zuschlagssatz.objects.get(art="MGK")
        for f in (lambda: S.satz_aendern(mgk, {"satz": D(50)}), lambda: S.satz_loeschen(mgk),
                  lambda: S.kalkulation_aendern(k, {"gewinn_prozent": D(5)}), lambda: S.kalkulation_loeschen(k),
                  lambda: S.kalkulation_festschreiben(k)):
            with self.assertRaises(KalkulationFehler):
                f()
        self.assertDbFehler(lambda: Kalkulation.objects.filter(pk=k.pk).update(selbstkosten=1))
        self.assertDbFehler(lambda: Kalkulation.objects.filter(pk=k.pk).delete())
        # Neuer Satz ab später: festgeschriebene Kalkulation bleibt, Kopie mit neuem Stichtag rechnet neu
        S.zuschlagssatz_anlegen("MGK", D(50), date(2026, 7, 1))
        k.refresh_from_db()
        self.assertEqual((k.selbstkosten, k.ergebnis["saetze"]["MGK"]["satz"]), (sk, "10.0000"))
        kopie = S.kalkulation_kopieren(k, stichtag=date(2026, 7, 1))
        self.assertEqual((kopie.status, kopie.ergebnis["summen"]["MGK"]), ("ENTWURF", "16.00"))
        # unbenutzter Satz bleibt änderbar
        S.satz_aendern(Zuschlagssatz.objects.get(art="MGK", gueltig_ab=date(2026, 7, 1)), {"satz": D(40)})

    def test_soll_ist(self):
        self.saetze()
        fa = prod.fa_anlegen(self.f5000, D(10))
        k = S.kalkulation_anlegen(art="FA", fertigungsauftrag=fa, stichtag=date(2026, 12, 1))
        self.assertIsNone(S.soll_ist(S.kalkulation_anlegen(art="ARTIKEL", artikel=self.f5000)))
        erg = S.soll_ist(k)
        z = {r["code"]: r for r in erg["zeilen"]}
        self.assertEqual(erg["vergleichsmenge"], D(10))
        self.assertIn("Auftragsmenge", erg["basis"])
        self.assertEqual(z["MEK"]["soll"], D(k.ergebnis["summen"]["MEK"]))
        self.assertEqual((z["MEK"]["ist"], z["MEK"]["abweichung"], z["MEK"]["prozent"]),
                         (D("0.00"), -z["MEK"]["soll"], D("-100.0")))
        self.assertEqual(z["HK"]["soll"], D(k.ergebnis["summen"]["HK"]))


class OberflaecheTests(Szenario):
    def setUp(self):
        self.client.force_login(self.buchhaltung)

    def daten(self):
        self.saetze()
        p = self.periode(monat=11)
        z = BABKostenzeile.objects.create(periode=p, kostenart=self.gk, betrag=D(100))
        k = S.kalkulation_anlegen(art="ANGEBOT", artikel=self.b3100, menge=D(10), stichtag=date(2026, 12, 1))
        return p, z, k

    def test_seiten(self):
        p, z, k = self.daten()
        satz = Zuschlagssatz.objects.first()
        urls = [reverse("kalkulation:index"), reverse("kalkulation:grundlagen"), reverse("kalkulation:perioden"),
                reverse("kalkulation:periode_neu"), reverse("kalkulation:periode_detail", args=[p.pk]),
                reverse("kalkulation:periode_bearbeiten", args=[p.pk]),
                reverse("kalkulation:kostenzeile_neu", args=[p.pk]), reverse("kalkulation:kostenzeile", args=[p.pk, z.pk]),
                reverse("kalkulation:saetze"), reverse("kalkulation:satz_bearbeiten", args=["zuschlag", satz.pk]),
                reverse("kalkulation:kalkulationen"), reverse("kalkulation:kalkulationen") + "?art=ANGEBOT&q=KALK",
                reverse("kalkulation:kalkulation_neu"), reverse("kalkulation:kalkulation_detail", args=[k.pk]),
                reverse("kalkulation:kalkulation_bearbeiten", args=[k.pk])]
        urls += [reverse("kalkulation:grundlage_neu", args=[t]) for t in ("kostenstelle", "kostenart", "schluessel",
                                                                        "leistung")]
        urls.append(reverse("kalkulation:grundlage_bearbeiten", args=["kostenstelle", self.ks["100"].pk]))
        for url in urls:
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("kalkulation:grundlage_neu", args=["unbekannt"])).status_code, 404)
        self.assertContains(self.client.get(reverse("kalkulation:periode_detail", args=[p.pk])), "Umlage")

    def test_ablauf(self):
        r = self.client.post(reverse("kalkulation:saetze"), {"aktion": "zuschlag", "z-art": "MGK", "z-satz": "10",
                                                             "z-gueltig_ab": "2026-01-01"})
        self.assertRedirects(r, reverse("kalkulation:saetze"))
        self.assertEqual(Zuschlagssatz.objects.get().satz, D(10))
        r = self.client.post(reverse("kalkulation:periode_neu"), {"jahr": 2026, "monat": 11,
                                                                  "verfahren": "STUFENLEITER"})
        p = BABPeriode.objects.get()
        self.assertRedirects(r, reverse("kalkulation:periode_detail", args=[p.pk]))
        url = reverse("kalkulation:periode_detail", args=[p.pk])
        self.client.post(url, {"aktion": "abschliessen"})
        p.refresh_from_db()
        self.assertEqual(p.status, "ABGESCHLOSSEN")
        r = self.client.post(url, {"aktion": "loeschen"}, follow=True)
        self.assertTrue(BABPeriode.objects.filter(pk=p.pk).exists())
        k = S.kalkulation_anlegen(art="ANGEBOT", artikel=self.b3100, menge=D(10), stichtag=date(2026, 12, 1))
        url = reverse("kalkulation:kalkulation_detail", args=[k.pk])
        self.client.post(url, {"aktion": "festschreiben"})
        k.refresh_from_db()
        self.assertEqual((k.status, k.pruefsumme_ok), ("FESTGESCHRIEBEN", True))
        r = self.client.post(url, {"aktion": "loeschen"}, follow=True)
        self.assertTrue(Kalkulation.objects.filter(pk=k.pk).exists())
        self.assertContains(r, "unlöschbar")

    def test_rechte_lesen_getrennt_von_pflege(self):
        p, z, k = self.daten()
        satz = Zuschlagssatz.objects.first()
        for benutzer in (self.gast, self.einkauf, self.vertrieb):
            self.client.force_login(benutzer)
            with self.subTest(benutzer.username):
                for url in (reverse("kalkulation:index"), reverse("kalkulation:saetze"),
                            reverse("kalkulation:periode_detail", args=[p.pk]),
                            reverse("kalkulation:kalkulation_detail", args=[k.pk])):
                    self.assertEqual(self.client.get(url).status_code, 200)
                r = self.client.post(reverse("kalkulation:saetze"), {"aktion": "zuschlag", "z-art": "MGK",
                                                                     "z-satz": "99", "z-gueltig_ab": "2027-01-01"})
                self.assertEqual(r.status_code, 403)
                for url in (reverse("kalkulation:satz_bearbeiten", args=["zuschlag", satz.pk]),
                            reverse("kalkulation:grundlage_neu", args=["kostenstelle"]),
                            reverse("kalkulation:kostenzeile", args=[p.pk, z.pk])):
                    self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(reverse("kalkulation:kalkulation_detail", args=[k.pk]),
                                                  {"aktion": "festschreiben"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("kalkulation:kalkulation_neu")).status_code, 200)  # Vertrieb: anlegen
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("kalkulation:kalkulation_neu")).status_code, 403)
        self.assertFalse(Zuschlagssatz.objects.filter(satz=99).exists())
        k.refresh_from_db()
        self.assertEqual(k.status, "ENTWURF")

    def test_query_budget(self):
        p, _, k = self.daten()
        for monat in range(1, 11):
            self.periode(monat=monat)
        for i in range(15):
            S.kalkulation_anlegen(art="ANGEBOT", artikel=self.b3100, menge=D(i + 1), stichtag=date(2026, 12, 1))
        api = APIClient()
        api.force_authenticate(self.buchhaltung)
        for client, url in [(self.client, reverse("kalkulation:index")),
                            (self.client, reverse("kalkulation:grundlagen")),
                            (self.client, reverse("kalkulation:perioden")),
                            (self.client, reverse("kalkulation:periode_detail", args=[p.pk])),
                            (self.client, reverse("kalkulation:saetze")),
                            (self.client, reverse("kalkulation:kalkulationen")),
                            (self.client, reverse("kalkulation:kalkulation_detail", args=[k.pk])),
                            (api, "/api/v1/kalkulation/kalkulationen/"), (api, "/api/v1/kalkulation/bab/"),
                            (api, "/api/v1/kalkulation/zuschlagssaetze/"), (api, "/api/v1/kalkulation/schluessel/"),
                            (api, "/api/v1/kalkulation/leistungen/")]:
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, url)


class ApiTests(Szenario):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.buchhaltung)

    def test_ablauf(self):
        r = self.api.post("/api/v1/kalkulation/zuschlagssaetze/", {"art": "MGK", "satz": "10",
                                                                   "gueltig_ab": "2026-01-01"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.api.get("/api/v1/kalkulation/zuschlagssaetze/", {"gueltig_am": "2025-12-31"})
        self.assertEqual(r.json()["count"], 0)
        r = self.api.post("/api/v1/kalkulation/bab/", {"jahr": 2026, "monat": 11, "basis_material": "10000",
                                                       "basis_lohn": "5000"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pid = r.json()["id"]
        self.assertEqual(self.api.post(f"/api/v1/kalkulation/bab/{pid}/abschliessen/").json()["status"],
                         "ABGESCHLOSSEN")
        self.assertEqual(self.api.post(f"/api/v1/kalkulation/bab/{pid}/berechnen/").status_code, 409)
        self.assertEqual(self.api.delete(f"/api/v1/kalkulation/bab/{pid}/").status_code, 409)
        r = self.api.post(f"/api/v1/kalkulation/bab/{pid}/saetze-uebernehmen/", {}, format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        r = self.api.post("/api/v1/kalkulation/kalkulationen/", {"art": "ANGEBOT", "artikel": self.b3100.pk,
                                                                 "menge": "10", "gewinn_prozent": "10",
                                                                 "stichtag": "2026-12-01"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        kid = r.json()["id"]
        self.assertEqual(self.api.patch(f"/api/v1/kalkulation/kalkulationen/{kid}/", {"gewinn_prozent": "20"},
                                        format="json").status_code, 200)
        self.assertEqual(self.api.post(f"/api/v1/kalkulation/kalkulationen/{kid}/festschreiben/").status_code, 200)
        r = self.api.patch(f"/api/v1/kalkulation/kalkulationen/{kid}/", {"gewinn_prozent": "5"}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("unveränderbar", r.json()["fehler"])
        self.assertEqual(self.api.delete(f"/api/v1/kalkulation/kalkulationen/{kid}/").status_code, 409)
        self.assertEqual(self.api.get(f"/api/v1/kalkulation/kalkulationen/{kid}/soll-ist/").status_code, 409)
        self.assertEqual(self.api.post(f"/api/v1/kalkulation/kalkulationen/{kid}/kopieren/").status_code, 201)
        r = self.api.get("/api/v1/kalkulation/kalkulationen/", {"status": "FESTGESCHRIEBEN", "page_size": 1})
        self.assertEqual((r.json()["count"], len(r.json()["results"])), (1, 1))
        self.assertNotIn("ergebnis", r.json()["results"][0])
        self.assertIn("ergebnis", self.api.get(f"/api/v1/kalkulation/kalkulationen/{kid}/").json())

    def test_rechte(self):
        for benutzer in (self.gast, self.einkauf, self.vertrieb):
            api = APIClient()
            api.force_authenticate(benutzer)
            with self.subTest(benutzer.username):
                self.assertEqual(api.get("/api/v1/kalkulation/zuschlagssaetze/").status_code, 200)
                self.assertEqual(api.post("/api/v1/kalkulation/zuschlagssaetze/", {"art": "MGK", "satz": "10",
                                                                                   "gueltig_ab": "2026-01-01"},
                                          format="json").status_code, 403)
                self.assertEqual(api.post("/api/v1/kalkulation/kostenstellen/", {"nummer": "999", "bezeichnung": "x",
                                                                                 "bereich": "MATERIAL"},
                                          format="json").status_code, 403)
        self.assertFalse(Zuschlagssatz.objects.exists())
