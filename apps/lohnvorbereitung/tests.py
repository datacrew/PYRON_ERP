"""Tests Lohnvorbereitung und externe Übergabe (P6 C4): Mindestlohn-Regelstände mit Gültigkeit und Vier-Augen-Freigabe,
Lohnarten (Nacht nie anrechenbar), Zuschlagszeiten, Ermittlung je Person (Stunden, Zuschläge, Akkord, Fehlzeiten,
Prämien, Gehalt), Mindestlohnprüfung, Ablauf ermitteln → prüfen → freigeben, Unveränderlichkeit (Service und
Datenbank-Trigger), Korrekturversion, Abgleich mit aktuellen Quelldaten, Übergabe mit expliziter Freigabe und SHA-256,
Hash-Kette und ``erp_pruefen``, Rechte, Profile und Oberfläche."""
import hashlib
import shutil
import tempfile
from datetime import date, datetime, time
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.profile import AUSGENOMMEN, standardrechte
from apps.core.rechte import modulrechte_setzen
from apps.core.signals import AUSGESCHLOSSEN
from apps.produktion.models import Anwesenheit
from apps.schichtplanung.models import Abwesenheit
from apps.stammdaten.models import Mitarbeiter

from . import services
from .models import (Erfassung, Exportprofil, LohnFehler, Lohnart, Lohnperiode, Lohnposition, Lohnprotokoll,
                     Mindestlohnsatz, Personenergebnis, Uebergabe)

User = get_user_model()
ALLE = ["lesen", "anlegen", "aendern", "freigeben", "loeschen"]
MEDIA = tempfile.mkdtemp(prefix="lohn_test_")  # beachtet TMPDIR
PG = connection.vendor == "postgresql"
NOV = date(2026, 11, 1)  # Mindestlohn 13,90 €/h; 1.11. Allerheiligen (BY), 2.11. Montag, 7.11. Samstag


def _zeit(tag, stunde, minute=0):
    return timezone.make_aware(datetime.combine(tag, time(stunde, minute)), timezone.get_current_timezone())


@override_settings(MEDIA_ROOT=MEDIA, ERP_FEIERTAGE_LAND="BY")
class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0, stdout=StringIO())
        cls.lohn = User.objects.create_user("lohn", password="x")      # ermittelt und prüft
        modulrechte_setzen(cls.lohn, {"lohnvorbereitung": ALLE})
        cls.chef = User.objects.create_user("chef", password="x")      # gibt frei (zweite Person)
        modulrechte_setzen(cls.chef, {"lohnvorbereitung": ALLE})
        cls.leser = User.objects.create_user("leser", password="x")
        modulrechte_setzen(cls.leser, {"lohnvorbereitung": ["lesen"]})
        cls.fremd = User.objects.create_user("fremd", password="x")
        modulrechte_setzen(cls.fremd, {"stammdaten": ["lesen"], "personal": ALLE})
        cls.ma1 = Mitarbeiter.objects.create(personalnummer="L100", vorname="Anna", nachname="Alpha",
                                             stundenlohn=Decimal("15.00"))
        cls.ma2 = Mitarbeiter.objects.create(personalnummer="L200", vorname="Bernd", nachname="Beta",
                                             stundenlohn=Decimal("12.00"))

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def _anwesenheit(self, ma, tag, von, bis, bis_tag=None):
        return Anwesenheit.objects.create(mitarbeiter=ma, kommen=_zeit(tag, von), gehen=_zeit(bis_tag or tag, bis))

    def _standarddaten(self):
        # Anna: Mo 2.11. 8–16 Uhr; Sa 7.11. 22 Uhr bis So 8.11. 6 Uhr (7 h Nacht, 6 h Sonntag)
        self._anwesenheit(self.ma1, date(2026, 11, 2), 8, 16)
        self._anwesenheit(self.ma1, date(2026, 11, 7), 22, 6, bis_tag=date(2026, 11, 8))
        # Bernd: Mo 2.11. 8–16 Uhr zu 12,00 €/h → unter dem Mindestlohn 13,90 €/h
        self._anwesenheit(self.ma2, date(2026, 11, 2), 8, 16)

    def _freigegeben(self, monat=NOV):
        p = services.periode_anlegen(monat, self.lohn)
        services.ermitteln(p, self.lohn)
        for e in p.ergebnisse.filter(status=Personenergebnis.Status.VERSTOSS):
            services.vermerk_speichern(e, "Aufstockung veranlasst", self.lohn)
        services.pruefung_abschliessen(p, self.lohn)
        return services.freigeben(p, self.chef)

    def _verboten(self, funktion):
        if not PG:
            self.skipTest("Datenbank-Trigger nur unter PostgreSQL")
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                funktion()


class GrunddatenTests(Basis):
    def test_regelstaende_lohnarten_profile_nummernkreise(self):
        from apps.core.models import Nummernkreis

        self.assertEqual(Mindestlohnsatz.objects.filter(status="FREIGEGEBEN").count(), 13)
        self.assertTrue(all(len(s.pruefsumme) == 64 and "BMAS" in s.quelle for s in Mindestlohnsatz.objects.all()))
        self.assertTrue(Nummernkreis.objects.filter(code="LOHNPERIODE", praefix="LP-").exists())
        self.assertTrue(Nummernkreis.objects.filter(code="LOHNUEBERGABE", praefix="LU-").exists())
        self.assertEqual(Lohnart.objects.count(), 12)
        self.assertFalse(Lohnart.objects.get(kategorie="NACHT").anrechenbar)
        self.assertTrue(Lohnart.objects.get(kategorie="STUNDEN").anrechenbar)
        self.assertEqual(set(Exportprofil.objects.values_list("format", flat=True)), {"CSV", "LODAS"})
        self.assertEqual(len(services.benoetigte_lohnarten()), len(Lohnart.AUTOMATISCH))

    def test_regelstand_zeitlich_gueltig(self):
        saetze = services.mindestlohn_saetze()
        self.assertEqual(services.satz_am(saetze, date(2026, 12, 31)).betrag, Decimal("13.90"))
        self.assertEqual(services.satz_am(saetze, date(2027, 1, 1)).betrag, Decimal("14.60"))
        self.assertEqual(services.satz_am(saetze, date(2024, 6, 1)).betrag, Decimal("12.41"))
        self.assertEqual(services.satz_am(saetze, date(2022, 8, 1)).betrag, Decimal("10.45"))
        self.assertIsNone(services.satz_am(saetze, date(2014, 12, 31)))

    def test_mindestlohn_vier_augen_und_unveraenderlich(self):
        s = services.mindestlohn_speichern(Mindestlohnsatz(gueltig_ab=date(2028, 1, 1), betrag=Decimal("15.00"),
                                                           quelle="Test-Verordnung"), self.lohn)
        self.assertEqual(s.status, "ENTWURF")
        self.assertEqual(services.satz_am(services.mindestlohn_saetze(), date(2028, 2, 1)).betrag, Decimal("14.60"))
        with self.assertRaisesMessage(LohnFehler, "Vier-Augen"):
            services.mindestlohn_freigeben(s, self.lohn)
        services.mindestlohn_freigeben(s, self.chef)
        self.assertEqual(services.satz_am(services.mindestlohn_saetze(), date(2028, 2, 1)).betrag, Decimal("15.00"))
        with self.assertRaises(LohnFehler):
            services.mindestlohn_speichern(s, self.lohn)
        with self.assertRaises(LohnFehler):
            services.mindestlohn_loeschen(s, self.lohn)
        self._verboten(lambda: Mindestlohnsatz.objects.filter(pk=s.pk).update(betrag=Decimal("1.00")))

    def test_rueckwirkender_regelstand_fuer_freigegebene_periode_gesperrt(self):
        self._standarddaten()
        self._freigegeben()
        s = services.mindestlohn_speichern(Mindestlohnsatz(gueltig_ab=date(2026, 11, 15), betrag=Decimal("20.00"),
                                                           quelle="Test"), self.lohn)
        with self.assertRaisesMessage(LohnFehler, "bereits freigegebene Lohnperioden"):
            services.mindestlohn_freigeben(s, self.chef)

    def test_nacht_nie_anrechenbar(self):
        la = Lohnart.objects.get(kategorie="NACHT")
        la.anrechenbar = True
        with self.assertRaises(ValidationError):
            la.full_clean()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Lohnart.objects.filter(pk=la.pk).update(anrechenbar=True)

    def test_lohnart_aenderung_hebt_freigabe_auf(self):
        la = Lohnart.objects.get(kategorie="SONNTAG")
        la.zuschlag_prozent = Decimal("60")
        services.lohnart_speichern(la, self.lohn)
        la.refresh_from_db()
        self.assertFalse(la.regel_freigegeben)
        with self.assertRaisesMessage(LohnFehler, "nicht fachlich freigegeben"):
            services.benoetigte_lohnarten()
        services.lohnart_freigeben(la, self.chef)
        self.assertTrue(Lohnart.objects.get(pk=la.pk).regel_freigegeben)
        la.bemerkung = "nur Text"  # kein Regelfeld → Freigabe bleibt
        services.lohnart_speichern(la, self.lohn)
        self.assertTrue(Lohnart.objects.get(pk=la.pk).regel_freigegeben)


class ZuschlagTests(Basis):
    def test_nacht_ueber_mitternacht_und_sonntag(self):
        m = services.zuschlagsminuten(_zeit(date(2026, 11, 7), 22), _zeit(date(2026, 11, 8), 6), {})
        self.assertEqual(m, {"NACHT": 420.0, "SONNTAG": 360.0, "FEIERTAG": 0.0})

    def test_feiertag_vor_sonntag(self):
        # 27.12.2026 ist ein Sonntag – als Betriebsfeiertag markiert gilt nur der Feiertagszuschlag
        tag = date(2026, 12, 27)
        m = services.zuschlagsminuten(_zeit(tag, 8), _zeit(tag, 12), {tag: "Betriebsfeiertag"})
        self.assertEqual(m, {"NACHT": 0.0, "SONNTAG": 0.0, "FEIERTAG": 240.0})
        m = services.zuschlagsminuten(_zeit(date(2026, 12, 25), 5), _zeit(date(2026, 12, 25), 9),
                                      {date(2026, 12, 25): "1. Weihnachtstag"})
        self.assertEqual(m, {"NACHT": 60.0, "SONNTAG": 0.0, "FEIERTAG": 240.0})

    def test_werktag_ohne_zuschlag(self):
        m = services.zuschlagsminuten(_zeit(date(2026, 11, 2), 8), _zeit(date(2026, 11, 2), 16), {})
        self.assertEqual(m, {"NACHT": 0.0, "SONNTAG": 0.0, "FEIERTAG": 0.0})


class ErmittlungTests(Basis):
    def _pos(self, daten, ma, kategorie):
        return [p for p in daten[ma.pk]["positionen"] if p["kategorie"] == kategorie]

    def test_stunden_zuschlaege_und_mindestlohn(self):
        self._standarddaten()
        daten = services.berechnen(NOV)
        anna = daten[self.ma1.pk]["ergebnis"]
        self.assertEqual(anna["stunden"], Decimal("16.00"))
        self.assertEqual(self._pos(daten, self.ma1, "STUNDEN")[0]["betrag"], Decimal("240.00"))
        nacht = self._pos(daten, self.ma1, "NACHT")[0]
        self.assertEqual((nacht["menge"], nacht["betrag"], nacht["anrechenbar"]),
                         (Decimal("7.00"), Decimal("26.25"), False))
        self.assertEqual(self._pos(daten, self.ma1, "SONNTAG")[0]["betrag"], Decimal("45.00"))
        self.assertEqual(anna["entgelt_anrechenbar"], Decimal("240.00"))  # Zuschläge nicht angerechnet
        self.assertEqual(anna["entgelt_gesamt"], Decimal("311.25"))
        self.assertEqual(anna["mindestlohn_soll"], Decimal("222.40"))
        self.assertEqual(anna["differenz"], Decimal("17.60"))
        self.assertEqual(anna["status"], Personenergebnis.Status.HINWEIS)  # keine Personalakte
        self.assertTrue(any("Keine Personalakte" in h for h in anna["hinweise"]))
        self.assertEqual(len(anna["tage"]), 2)
        bernd = daten[self.ma2.pk]["ergebnis"]
        self.assertEqual(bernd["status"], Personenergebnis.Status.VERSTOSS)
        self.assertEqual(bernd["differenz"], Decimal("-15.20"))
        self.assertEqual(bernd["stundenlohn_effektiv"], Decimal("12.00"))

    def test_regelstand_je_tag_monatswechsel(self):
        Anwesenheit.objects.create(mitarbeiter=self.ma1, kommen=_zeit(date(2026, 12, 30), 8),
                                   gehen=_zeit(date(2026, 12, 30), 16))
        daten = services.berechnen(date(2026, 12, 1))
        self.assertEqual(daten[self.ma1.pk]["ergebnis"]["mindestlohn_soll"], Decimal("111.20"))  # 8 × 13,90
        self.assertIn("13,90 €/h ab 01.01.2026", daten[self.ma1.pk]["ergebnis"]["mindestlohnsatz"])

    def test_offene_anwesenheit_wird_gemeldet(self):
        Anwesenheit.objects.create(mitarbeiter=self.ma1, kommen=_zeit(date(2026, 11, 3), 8))
        daten = services.berechnen(NOV)
        self.assertTrue(any("offene Anwesenheit" in h for h in daten[self.ma1.pk]["ergebnis"]["hinweise"]))
        self.assertEqual(daten[self.ma1.pk]["ergebnis"]["stunden"], Decimal("0.00"))

    def test_fehlzeiten_in_arbeitstagen(self):
        Abwesenheit.objects.create(mitarbeiter=self.ma1, art=Abwesenheit.Art.URLAUB, von=date(2026, 10, 30),
                                   bis=date(2026, 11, 6), status=Abwesenheit.Status.GENEHMIGT)
        daten = services.berechnen(NOV)
        urlaub = self._pos(daten, self.ma1, "URLAUB")[0]
        self.assertEqual(urlaub["menge"], Decimal("5.00"))  # 2.–6.11. (1.11. Sonntag/Feiertag)
        self.assertIsNone(urlaub["betrag"])

    def test_praemie_manuell(self):
        la = Lohnart.objects.get(kategorie="PRAEMIE")
        e = services.erfassung_speichern(Erfassung(monat=date(2026, 11, 17), mitarbeiter=self.ma1, lohnart=la,
                                                   betrag=Decimal("50.00"), bemerkung="Verbesserungsvorschlag"),
                                         self.lohn)
        self.assertEqual(e.monat, NOV)
        daten = services.berechnen(NOV)
        p = self._pos(daten, self.ma1, "PRAEMIE")[0]
        self.assertEqual((p["betrag"], p["anrechenbar"], p["quelle"]), (Decimal("50.00"), False, "MANUELL"))
        with self.assertRaises(LohnFehler):
            services.erfassung_speichern(Erfassung(monat=NOV, mitarbeiter=self.ma1, lohnart=la, bemerkung="x"),
                                         self.lohn)

    def test_akkord_gegen_stunden_mit_differenz(self):
        self._anwesenheit(self.ma1, date(2026, 11, 2), 8, 16)
        zeile = {"mitarbeiter": self.ma1, "ist_akkord_min": Decimal("480"), "ist_zeit_min": Decimal("60"),
                 "vorgabe_min": Decimal("400"), "leistungsgrad": Decimal("83.3"),
                 "akkordverdienst": Decimal("100.00"), "anwesend_min": Decimal("480")}
        with mock.patch("apps.produktion.services.akkord_auswertung", return_value={"zeilen": [zeile]}):
            daten = services.berechnen(NOV)
        hinweise = daten[self.ma1.pk]["ergebnis"]["hinweise"]
        self.assertTrue(any("Stundenverdienst 12,50 €/h liegt unter dem Mindestlohn 13,90" in h for h in hinweise))
        self.assertTrue(any("übersteigt die Anwesenheit" in h for h in hinweise))
        akkord = self._pos(daten, self.ma1, "AKKORD")[0]
        self.assertEqual(akkord["menge"], Decimal("8.00"))
        self.assertEqual(akkord["betrag"], Decimal("0.00"))  # 100 € < 8 h × 15 € Grundlohn → kein Mehrverdienst
        self.assertEqual(daten[self.ma1.pk]["ergebnis"]["akkord_stunden"], Decimal("8.00"))

    def test_gehalt_ohne_zeiterfassung(self):
        from apps.personal import services as personal
        from apps.personal.models import Arbeitszeitmodell, Vertragsstand

        hr = User.objects.create_user("hr", password="x")
        modulrechte_setzen(hr, {"personal": ALLE, "personal_entgelt": ALLE})
        akte = personal.akte_anlegen(self.ma2, {"ort": "Musterstadt"}, hr)
        s = personal.entwurf_speichern(Vertragsstand(
            akte=akte, gueltig_ab=date(2026, 1, 1), eintritt=date(2026, 1, 1), wochenstunden=Decimal("40"),
            arbeitszeitmodell=Arbeitszeitmodell.objects.get(code="VZ40"),
            entgeltart=Vertragsstand.Entgeltart.MONATSGEHALT, monatsgehalt=Decimal("3000.00"),
            art=Vertragsstand.Art.EINTRITT, quelle=Vertragsstand.Quelle.ARBEITSVERTRAG), hr)
        personal.freigeben(s, hr)
        daten = services.berechnen(NOV)
        e = daten[self.ma2.pk]["ergebnis"]
        self.assertEqual(self._pos(daten, self.ma2, "GEHALT")[0]["betrag"], Decimal("3000.00"))
        self.assertEqual(e["stunden"], Decimal("173.33"))  # 40 × 13/3
        self.assertIn("Vertrag", e["stunden_quelle"])
        self.assertEqual(e["status"], Personenergebnis.Status.OK)


class AblaufTests(Basis):
    def test_vier_augen_und_unveraenderlich(self):
        self._standarddaten()
        p = services.periode_anlegen(NOV, self.lohn)
        self.assertTrue(p.nummer.startswith("LP-"))
        with self.assertRaises(LohnFehler):
            services.periode_anlegen(NOV, self.lohn)
        with self.assertRaisesMessage(LohnFehler, "zukünftige"):
            services.periode_anlegen(date(2027, 2, 1), self.lohn)
        services.ermitteln(p, self.lohn)
        self.assertEqual(p.ergebnisse.count(), 2)
        self.assertTrue(p.positionen.filter(kategorie="NACHT").exists())
        with self.assertRaisesMessage(LohnFehler, "ohne Klärungsvermerk: L200"):
            services.pruefung_abschliessen(p, self.lohn)
        services.vermerk_speichern(p.ergebnisse.get(mitarbeiter=self.ma2), "Aufstockung veranlasst", self.lohn)
        services.pruefung_abschliessen(p, self.lohn)
        with self.assertRaisesMessage(LohnFehler, "Vier-Augen"):
            services.freigeben(p, self.lohn)
        services.freigeben(p, self.chef)
        self.assertEqual(p.status, Lohnperiode.Status.FREIGEGEBEN)
        self.assertEqual(p.pruefsumme, services.pruefsumme_periode(p))
        with self.assertRaises(LohnFehler):
            services.ermitteln(p, self.lohn)
        with self.assertRaises(LohnFehler):
            services.periode_loeschen(p, self.lohn)
        self._verboten(lambda: Lohnposition.objects.filter(periode=p).update(menge=Decimal("99")))

    def test_trigger_periode_und_ergebnis(self):
        self._standarddaten()
        p = self._freigegeben()
        self._verboten(lambda: Lohnperiode.objects.filter(pk=p.pk).update(bemerkung="geändert"))
        self._verboten(lambda: Personenergebnis.objects.filter(periode=p).update(vermerk="x"))
        self._verboten(lambda: Lohnperiode.objects.filter(pk=p.pk).delete())
        self._verboten(lambda: Lohnposition.objects.create(periode=p, mitarbeiter=self.ma1,
                                                           lohnart=Lohnart.objects.get(kategorie="STUNDEN"),
                                                           lohnart_bezeichnung="x", kategorie="STUNDEN",
                                                           einheit="STD", quelle="MANUELL"))

    def test_korrektur_ersetzt_vorgaenger_ohne_ueberschreiben(self):
        self._standarddaten()
        alt = self._freigegeben()
        alt_summe = alt.pruefsumme
        # nachträgliche Zeitkorrektur: wird im Abgleich sichtbar, ändert die freigegebene Periode aber nicht
        self._anwesenheit(self.ma1, date(2026, 11, 3), 8, 12)
        zeilen = services.abweichungen(alt, self.chef)
        self.assertTrue(any(z["kategorie"] == "STUNDEN" and z["menge_diff"] == Decimal("4.00") for z in zeilen))
        with self.assertRaisesMessage(LohnFehler, "Grund"):
            services.korrektur_anlegen(alt, "", self.lohn)
        neu = services.korrektur_anlegen(alt, "Zeitkorrektur 03.11.", self.lohn)
        self.assertEqual((neu.version, neu.vorgaenger_id), (2, alt.pk))
        with self.assertRaises(LohnFehler):
            services.korrektur_anlegen(alt, "doppelt", self.lohn)
        services.ermitteln(neu, self.lohn)
        services.vermerk_speichern(neu.ergebnisse.get(mitarbeiter=self.ma2), "Aufstockung veranlasst", self.lohn)
        services.pruefung_abschliessen(neu, self.lohn)
        services.freigeben(neu, self.chef)
        alt.refresh_from_db()
        self.assertEqual(alt.status, Lohnperiode.Status.ERSETZT)
        self.assertEqual(alt.pruefsumme, alt_summe)
        self.assertEqual(services.pruefsumme_periode(alt), alt_summe)
        diff = services.vergleich_vorversion(neu)
        self.assertEqual(len([z for z in diff if z["kategorie"] == "STUNDEN"]), 1)
        self._verboten(lambda: Lohnperiode.objects.filter(pk=alt.pk).update(status="FREIGEGEBEN"))

    def test_offene_periode_loeschen(self):
        p = services.periode_anlegen(NOV, self.lohn)
        services.periode_loeschen(p, self.lohn)
        self.assertFalse(Lohnperiode.objects.filter(pk=p.pk).exists())
        self.assertTrue(Lohnprotokoll.objects.filter(aktion="GELOESCHT").exists())


class UebergabeTests(Basis):
    def test_nur_mit_bestaetigung_sha256_und_unveraenderlich(self):
        self._standarddaten()
        p = self._freigegeben()
        csv_profil = Exportprofil.objects.get(format="CSV")
        with self.assertRaisesMessage(LohnFehler, "bestätigen"):
            services.uebergabe_freigeben(p, csv_profil, self.chef, bestaetigt=False)
        u = services.uebergabe_freigeben(p, csv_profil, self.chef, bestaetigt=True)
        self.assertTrue(u.nummer.startswith("LU-"))
        inhalt = u.datei.open("rb").read()
        u.datei.close()
        self.assertEqual(hashlib.sha256(inhalt).hexdigest(), u.sha256)
        self.assertEqual(u.groesse, len(inhalt))
        text = inhalt.decode("utf-8-sig")
        self.assertIn("Personalnummer;Name;Lohnartennummer", text)
        self.assertIn("L100;Anna Alpha;100;Arbeitsstunden;STD;16,00;240,00", text)
        self.assertIn(";300;Nachtzuschlag;", text)
        self.assertTrue(services.datei_pruefen(u))
        with self.assertRaises(LohnFehler):
            u.save()
        self._verboten(lambda: Uebergabe.objects.filter(pk=u.pk).update(sha256="0" * 64))
        self._verboten(lambda: Uebergabe.objects.filter(pk=u.pk).delete())
        self.assertTrue(Lohnprotokoll.objects.filter(aktion="UEBERGABE", objekt=u.nummer).exists())

    def test_lodas_aehnlich(self):
        self._standarddaten()
        p = self._freigegeben()
        u = services.uebergabe_freigeben(p, Exportprofil.objects.get(format="LODAS"), self.chef, bestaetigt=True)
        text = u.datei.open("rb").read().decode("cp1252")
        u.datei.close()
        self.assertIn("[Bewegungsdaten]", text)
        self.assertIn("nicht zertifiziert", text)
        self.assertIn("10;01.11.2026;1;16,00;100;L100", text)
        self.assertTrue(u.dateiname.endswith(".txt"))

    def test_nur_freigegebene_periode(self):
        p = services.periode_anlegen(NOV, self.lohn)
        with self.assertRaises(LohnFehler):
            services.uebergabe_freigeben(p, Exportprofil.objects.first(), self.chef, bestaetigt=True)

    def test_manipulierte_datei_wird_erkannt(self):
        self._standarddaten()
        u = services.uebergabe_freigeben(self._freigegeben(), Exportprofil.objects.get(format="CSV"), self.chef,
                                         bestaetigt=True)
        with open(u.datei.path, "ab") as f:
            f.write(b"manipuliert")
        self.assertFalse(services.datei_pruefen(u))
        anzahl, fehler = services.integritaet_pruefen()
        self.assertTrue(any(u.nummer in f for f in fehler))
        self.assertFalse(services.integritaet_pruefen(mit_dateien=False)[1])


class IntegritaetTests(Basis):
    def test_hash_kette_und_erp_pruefen(self):
        self._standarddaten()
        self._freigegeben()
        anzahl, fehler = services.kette_pruefen()
        self.assertGreater(anzahl, 3)
        self.assertEqual(fehler, [])
        self.assertFalse(Lohnprotokoll.objects.filter(daten__has_key="betrag", aktion="ERMITTELT").exists())
        self._verboten(lambda: Lohnprotokoll.objects.all().delete())
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        self.assertEqual(len(PFLICHT_TRIGGER), 112)
        out = StringIO()
        call_command("erp_pruefen", "--ohne-pdf", stdout=out, stderr=StringIO())
        self.assertIn("Lohnvorbereitung", out.getvalue())
        self.assertIn("Integritätsprüfung bestanden", out.getvalue())

    def test_audit_ausschluss(self):
        for modell in ("lohnperiode", "lohnposition", "personenergebnis", "uebergabe", "erfassung",
                       "mindestlohnsatz", "lohnart", "lohnprotokoll"):
            self.assertIn(f"lohnvorbereitung.{modell}", AUSGESCHLOSSEN)


class RechteTests(Basis):
    def test_profile(self):
        module = ["lohnvorbereitung", "stammdaten", "personal"]
        self.assertIn("lohnvorbereitung", AUSGENOMMEN)
        self.assertNotIn("lohnvorbereitung", standardrechte("Nur Lesen", module))
        self.assertEqual(sorted(standardrechte("Personalverwaltung", module)["lohnvorbereitung"]), sorted(ALLE))
        self.assertEqual(sorted(standardrechte("Leitung", module)["lohnvorbereitung"]), ["freigeben", "lesen"])
        self.assertEqual(standardrechte("Buchhaltung", module)["lohnvorbereitung"], ["lesen"])

    def test_ohne_recht_403(self):
        self.client.force_login(self.fremd)
        for url in (reverse("lohnvorbereitung:index"), reverse("lohnvorbereitung:mindestlohn"),
                    reverse("lohnvorbereitung:uebergaben")):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_leser_ohne_freigaberecht(self):
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("lohnvorbereitung:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("lohnvorbereitung:protokoll")).status_code, 403)
        self.assertEqual(self.client.post(reverse("lohnvorbereitung:periode_neu"), {"monat": "2026-11"}).status_code,
                         403)


class OberflaecheTests(Basis):
    def test_ablauf_ueber_oberflaeche(self):
        self._standarddaten()
        self.client.force_login(self.lohn)
        r = self.client.post(reverse("lohnvorbereitung:periode_neu"), {"monat": "2026-11"})
        p = Lohnperiode.objects.get(monat=NOV)
        self.assertRedirects(r, reverse("lohnvorbereitung:periode", args=[p.pk]))
        self.client.post(reverse("lohnvorbereitung:ermitteln", args=[p.pk]))
        seite = self.client.get(reverse("lohnvorbereitung:periode", args=[p.pk]))
        self.assertContains(seite, "Anna Alpha")
        self.assertContains(seite, "Mindestlohn unterschritten")
        person = self.client.get(reverse("lohnvorbereitung:person", args=[p.pk, self.ma1.pk]))
        self.assertContains(person, "Nachtzuschlag")
        self.assertContains(person, "Keine Personalakte")
        e = p.ergebnisse.get(mitarbeiter=self.ma2)
        self.client.post(reverse("lohnvorbereitung:vermerk", args=[e.pk]), {"vermerk": "Aufstockung veranlasst"})
        self.client.post(reverse("lohnvorbereitung:pruefen", args=[p.pk]))
        self.client.post(reverse("lohnvorbereitung:freigeben", args=[p.pk]))  # gleiche Person → abgelehnt
        p.refresh_from_db()
        self.assertEqual(p.status, Lohnperiode.Status.GEPRUEFT)
        self.client.force_login(self.chef)
        self.client.post(reverse("lohnvorbereitung:freigeben", args=[p.pk]))
        p.refresh_from_db()
        self.assertEqual(p.status, Lohnperiode.Status.FREIGEGEBEN)
        profil = Exportprofil.objects.get(format="CSV")
        vorschau = self.client.get(reverse("lohnvorbereitung:uebergabe", args=[p.pk]), {"profil": profil.pk})
        self.assertContains(vorschau, "Personalnummer;Name;Lohnartennummer")
        r = self.client.post(reverse("lohnvorbereitung:uebergabe", args=[p.pk]), {"profil": profil.pk})
        self.assertEqual(r.status_code, 200)  # ohne Bestätigung keine Übergabe
        self.assertFalse(Uebergabe.objects.exists())
        r = self.client.post(reverse("lohnvorbereitung:uebergabe", args=[p.pk]),
                             {"profil": profil.pk, "bestaetigt": "on", "bestaetigung": "geprüft"})
        self.assertRedirects(r, reverse("lohnvorbereitung:uebergaben"))
        u = Uebergabe.objects.get()
        datei = self.client.get(reverse("lohnvorbereitung:uebergabe_datei", args=[u.pk]))
        self.assertEqual(datei.status_code, 200)
        self.assertEqual(hashlib.sha256(b"".join(datei.streaming_content)).hexdigest(), u.sha256)
        self.assertTrue(Lohnprotokoll.objects.filter(aktion="DOWNLOAD").exists())

    def test_listen_und_formulare(self):
        self.client.force_login(self.lohn)
        for name in ("index", "mindestlohn", "lohnarten", "erfassungen", "uebergaben", "protokoll", "profile_liste",
                     "mindestlohn_neu", "lohnart_neu", "erfassung_neu"):
            self.assertEqual(self.client.get(reverse(f"lohnvorbereitung:{name}")).status_code, 200, name)
        r = self.client.post(reverse("lohnvorbereitung:mindestlohn_neu"),
                             {"gueltig_ab": "2029-01-01", "betrag": "15,50", "quelle": "Test"})
        self.assertRedirects(r, reverse("lohnvorbereitung:mindestlohn"))
        s = Mindestlohnsatz.objects.get(gueltig_ab=date(2029, 1, 1))
        self.client.post(reverse("lohnvorbereitung:mindestlohn_freigeben", args=[s.pk]))
        self.assertEqual(Mindestlohnsatz.objects.get(pk=s.pk).status, "ENTWURF")  # Vier-Augen
        self.client.force_login(self.chef)
        self.client.post(reverse("lohnvorbereitung:mindestlohn_freigeben", args=[s.pk]))
        self.assertEqual(Mindestlohnsatz.objects.get(pk=s.pk).status, "FREIGEGEBEN")
