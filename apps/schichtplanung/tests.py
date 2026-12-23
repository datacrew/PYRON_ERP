"""Tests Schicht- und Personalplanung (P6 C3): Grunddaten, Erzeugung aus Schichtmodellen, Prüfwarnungen
(Mindestbesetzung, ArbZG, Abwesenheit, Qualifikation, Doppeleinsatz), Ablauf erstellen → prüfen → freigeben,
Unveränderlichkeit (Service und Datenbank-Trigger), neue Version, Schichttausch, Abwesenheiten mit eigenem Recht,
Soll/Ist ohne Einzelwerte, Hash-Kette und ``erp_pruefen``, Rechte, Profile, „Mein Dienstplan" und Oberfläche."""
from datetime import date, time, timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase
from django.urls import reverse

from apps.core.profile import AUSGENOMMEN, standardrechte
from apps.core.rechte import modulrechte_setzen
from apps.hallenmonitor.models import Produktionslinie
from apps.schichtbuch.models import Schicht
from apps.stammdaten.models import Arbeitsplatz, Mitarbeiter

from . import services
from .models import (Abwesenheit, Bedarf, Einsatz, Modellzuordnung, Plan, SchichtplanFehler, Schichtmodell,
                     Schichtplanprotokoll, Tausch)

User = get_user_model()
ALLE = ["lesen", "anlegen", "aendern", "freigeben", "loeschen"]
MONTAG = date(2030, 3, 4)  # Woche ohne gesetzliche Feiertage (BY)
PG = connection.vendor == "postgresql"


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0, stdout=StringIO())
        cls.planer = User.objects.create_user("planer", password="x")
        modulrechte_setzen(cls.planer, {"schichtplanung": ALLE})
        cls.pv = User.objects.create_user("pv", password="x")
        modulrechte_setzen(cls.pv, {"schichtplanung": ALLE, "schichtplanung_abwesenheit": ALLE})
        cls.leser = User.objects.create_user("leser", password="x")
        modulrechte_setzen(cls.leser, {"schichtplanung": ["lesen"]})
        cls.fremd = User.objects.create_user("fremd", password="x")
        modulrechte_setzen(cls.fremd, {"stammdaten": ["lesen"]})
        cls.mau = User.objects.create_user("mau", password="x")
        cls.ma1 = Mitarbeiter.objects.create(personalnummer="S100", vorname="Anna", nachname="Alpha", benutzer=cls.mau)
        cls.ma2 = Mitarbeiter.objects.create(personalnummer="S200", vorname="Bernd", nachname="Beta")
        cls.ma3 = Mitarbeiter.objects.create(personalnummer="S300", vorname="Clara", nachname="Gamma")
        cls.linie = Produktionslinie.objects.create(code="L1", bezeichnung="Linie 1")
        cls.linie2 = Produktionslinie.objects.create(code="L2", bezeichnung="Linie 2")
        cls.ap = Arbeitsplatz.objects.create(code="AP-1", bezeichnung="Presse")
        cls.linie.arbeitsplaetze.add(cls.ap)
        cls.F = Schicht.objects.get(code="F")
        cls.S = Schicht.objects.get(code="S")
        cls.N = Schicht.objects.get(code="N")

    def _plan(self, von=MONTAG, tage=5, linie=None):
        return services.plan_speichern(Plan(linie=linie or self.linie, von=von, bis=von + timedelta(days=tage - 1)),
                                       self.planer)

    def _tage(self, von=MONTAG, n=5):
        return [von + timedelta(days=i) for i in range(n)]

    def _freigeben(self, plan, bestaetigt=True):
        services.plan_pruefen(plan, self.planer)
        return services.freigeben(plan, self.planer, bestaetigt=bestaetigt)

    @staticmethod
    def _regeln(warnungen):
        return [w["regel"] for w in warnungen]


class GrunddatenTests(Basis):
    def test_nummernkreis_und_beispielmodelle(self):
        from apps.core.models import Nummernkreis

        self.assertTrue(Nummernkreis.objects.filter(code="SCHICHTPLAN", praefix="SP-").exists())
        self.assertEqual(set(Schichtmodell.objects.values_list("code", flat=True)), {"F5", "WS2", "3S"})
        self.assertEqual(Schichtmodell.objects.get(code="WS2").codes,
                         ["F", "F", "F", "F", "F", "-", "-", "S", "S", "S", "S", "S", "-", "-"])

    def test_schichtmodell_prueft_codes(self):
        m = Schichtmodell(code="X", bezeichnung="Test", folge="f, s ,-,Q")
        with self.assertRaises(Exception):
            m.full_clean()
        m = Schichtmodell(code="Y", bezeichnung="Test", folge="f, s ,-")
        m.full_clean()
        self.assertEqual(m.folge, "F,S,-")

    def test_planummer_aus_nummernkreis(self):
        p = self._plan()
        self.assertTrue(p.nummer.startswith("SP-"))
        self.assertEqual(p.status, Plan.Status.ENTWURF)

    def test_zeitraum_begrenzt(self):
        with self.assertRaises(SchichtplanFehler):
            self._plan(tage=63)


class ErzeugungTests(Basis):
    def test_erzeugen_aus_wechselschicht(self):
        Modellzuordnung.objects.create(mitarbeiter=self.ma1, modell=Schichtmodell.objects.get(code="WS2"),
                                       linie=self.linie, arbeitsplatz=self.ap, gueltig_ab=MONTAG)
        p = self._plan(tage=14)
        z = services.erzeugen(p, self.planer)
        self.assertEqual(z["angelegt"], 10)
        codes = dict(p.einsaetze.values_list("datum", "schicht__code"))
        self.assertEqual(codes[MONTAG], "F")
        self.assertEqual(codes[MONTAG + timedelta(days=7)], "S")
        self.assertNotIn(MONTAG + timedelta(days=5), codes)  # Samstag frei
        # zweiter Lauf legt nichts doppelt an
        self.assertEqual(services.erzeugen(p, self.planer)["angelegt"], 0)

    def test_erzeugen_ueberspringt_abwesenheit(self):
        Modellzuordnung.objects.create(mitarbeiter=self.ma1, modell=Schichtmodell.objects.get(code="F5"),
                                       linie=self.linie, gueltig_ab=MONTAG)
        services.abwesenheit_speichern(Abwesenheit(mitarbeiter=self.ma1, von=MONTAG, bis=MONTAG + timedelta(days=1)),
                                       self.pv, genehmigen=True)
        z = services.erzeugen(self._plan(), self.planer)
        self.assertEqual((z["angelegt"], z["abwesend"]), (3, 2))


class PruefTests(Basis):
    def test_mindestbesetzung(self):
        Bedarf.objects.create(linie=self.linie, schicht=self.F, mindestbesetzung=2)
        p = self._plan()
        services.einsaetze_anlegen(p, self._tage(), self.F, [self.ma1], self.planer)
        w = [x for x in services.pruefen(p) if x["regel"] == "Mindestbesetzung"]
        self.assertEqual(len(w), 5)
        self.assertEqual(w[0]["stufe"], services.WARNING)
        services.einsaetze_anlegen(p, self._tage(), self.F, [self.ma2], self.planer)
        self.assertNotIn("Mindestbesetzung", self._regeln(services.pruefen(p)))

    def test_ruhezeit_spaet_vor_frueh(self):
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.S, [self.ma1], self.planer)
        services.einsaetze_anlegen(p, [MONTAG + timedelta(days=1)], self.F, [self.ma1], self.planer)
        w = [x for x in services.pruefen(p) if x["regel"] == "§ 5 ArbZG"]
        self.assertEqual(len(w), 1)
        self.assertIn("8,0", w[0]["text"].replace(".", ","))
        self.assertEqual(w[0]["stufe"], services.DANGER)

    def test_tageshoechstarbeitszeit_und_pausenhinweis(self):
        lang = Schicht.objects.create(code="L", bezeichnung="Lang", beginn=time(6), ende=time(18), reihenfolge=9)
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], lang, [self.ma1], self.planer)
        regeln = self._regeln(services.pruefen(p))
        self.assertIn("§ 3 ArbZG", regeln)
        self.assertIn("§ 4 ArbZG", regeln)

    def test_sonntag_und_feiertag(self):
        p = self._plan(von=date(2030, 4, 15), tage=14)  # Ostermontag 22.04.2030, Sonntag 21.04.2030
        services.einsaetze_anlegen(p, [date(2030, 4, 21), date(2030, 4, 22)], self.F, [self.ma1], self.planer)
        w = services.pruefen(p)
        self.assertEqual(self._regeln(w).count("§ 9 ArbZG"), 2)  # Sonntag + Ostermontag (Ostersonntag in BY kein Feiertag)
        self.assertTrue(all("ersetzen" not in x["text"] for x in w))

    def test_nachtschicht_in_den_sonntag(self):
        p = self._plan(tage=7)
        services.einsaetze_anlegen(p, [MONTAG + timedelta(days=5)], self.N, [self.ma1], self.planer)  # Sa 22–06
        self.assertIn("§ 9 ArbZG", self._regeln(services.pruefen(p)))

    def test_abwesenheit_ohne_art(self):
        services.abwesenheit_speichern(Abwesenheit(mitarbeiter=self.ma1, art=Abwesenheit.Art.KRANK, von=MONTAG,
                                                   bis=MONTAG, grund="vertraulich"), self.pv, genehmigen=True)
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma1], self.planer)
        w = [x for x in services.pruefen(p) if x["regel"] == "Abwesenheit"]
        self.assertEqual(len(w), 1)
        self.assertNotIn("Arbeitsunfähig", w[0]["text"])
        self.assertNotIn("vertraulich", w[0]["text"])

    def test_doppeleinsatz_ueber_plaene(self):
        p1 = self._plan()
        services.einsaetze_anlegen(p1, [MONTAG], self.F, [self.ma1], self.planer)
        self._freigeben(p1)
        p2 = self._plan(linie=self.linie2)
        services.einsaetze_anlegen(p2, [MONTAG], self.S, [self.ma1], self.planer)
        regeln = self._regeln(services.pruefen(p2))
        self.assertIn("Doppeleinsatz", regeln)
        self.assertNotIn("Überschneidung", regeln)  # F 06–14 und S 14–22 grenzen nur aneinander

    def test_qualifikation_nur_warnung(self):
        from django.apps import apps as django_apps

        if not django_apps.is_installed("apps.qualifikationen"):
            self.skipTest("Qualifikationsmatrix (C2) nicht installiert")
        from apps.qualifikationen.models import Anforderung, Qualifikation

        Anforderung.objects.create(arbeitsplatz=self.ap, qualifikation=Qualifikation.objects.get(code="STAPLER"),
                                   mindestanzahl=1)
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma1], self.planer, arbeitsplatz=self.ap)
        self.assertIn("Pflichtqualifikation", self._regeln(services.pruefen(p)))
        self.assertEqual(self._freigeben(p).status, Plan.Status.FREIGEGEBEN)  # keine harte Sperre

    def test_arbeitsplatz_muss_zur_linie_gehoeren(self):
        fremd = Arbeitsplatz.objects.create(code="AP-X", bezeichnung="Fremd")
        with self.assertRaises(SchichtplanFehler):
            services.einsaetze_anlegen(self._plan(), [MONTAG], self.F, [self.ma1], self.planer, arbeitsplatz=fremd)


class AblaufTests(Basis):
    def test_freigabe_erfordert_pruefung_und_bestaetigung(self):
        Bedarf.objects.create(linie=self.linie, schicht=self.F, mindestbesetzung=2)
        p = self._plan()
        services.einsaetze_anlegen(p, self._tage(), self.F, [self.ma1], self.planer)
        with self.assertRaises(SchichtplanFehler):
            services.freigeben(p, self.planer, bestaetigt=True)  # nicht geprüft
        services.plan_pruefen(p, self.planer)
        p.refresh_from_db()
        self.assertEqual((p.status, p.warnungen), (Plan.Status.GEPRUEFT, 5))
        with self.assertRaises(SchichtplanFehler):
            services.freigeben(p, self.planer)
        p = services.freigeben(p, self.planer, bestaetigt=True, begruendung="Leiharbeit angefragt")
        self.assertEqual(p.status, Plan.Status.FREIGEGEBEN)
        self.assertEqual(p.pruefsumme, services.pruefsumme_plan(p))
        self.assertTrue(Schichtplanprotokoll.objects.filter(aktion="PLAN_FREIGEGEBEN",
                                                            grund="Leiharbeit angefragt").exists())

    def test_aenderung_setzt_pruefung_zurueck(self):
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma1], self.planer)
        services.plan_pruefen(p, self.planer)
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma2], self.planer)
        p.refresh_from_db()
        self.assertEqual(p.status, Plan.Status.ENTWURF)

    def test_freigegeben_unveraenderlich_im_service(self):
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma1], self.planer)
        self._freigeben(p)
        for aufruf in (lambda: services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma2], self.planer),
                       lambda: services.einsatz_loeschen(p.einsaetze.first(), self.planer),
                       lambda: services.plan_loeschen(p, self.planer),
                       lambda: services.plan_speichern(p, self.planer)):
            with self.assertRaises(SchichtplanFehler):
                aufruf()

    def test_ueberschneidende_freigabe_gesperrt(self):
        p1 = self._plan()
        services.einsaetze_anlegen(p1, [MONTAG], self.F, [self.ma1], self.planer)
        self._freigeben(p1)
        p2 = self._plan(von=MONTAG + timedelta(days=2))
        services.einsaetze_anlegen(p2, [MONTAG + timedelta(days=3)], self.F, [self.ma2], self.planer)
        with self.assertRaises(SchichtplanFehler):
            self._freigeben(p2)

    def test_neue_version_ersetzt_vorgaenger(self):
        p = self._plan()
        services.einsaetze_anlegen(p, self._tage(), self.F, [self.ma1], self.planer)
        self._freigeben(p)
        neu = services.neue_version(p, self.planer)
        self.assertEqual((neu.version, neu.vorgaenger_id, neu.einsaetze.count()), (2, p.pk, 5))
        self.assertEqual(services.neue_version(p, self.planer).pk, neu.pk)  # nur ein offener Entwurf
        services.einsatz_loeschen(neu.einsaetze.first(), self.planer)
        self._freigeben(neu)
        p.refresh_from_db()
        self.assertEqual(p.status, Plan.Status.ERSETZT)
        self.assertEqual(p.pruefsumme, services.pruefsumme_plan(p))  # Prüfsumme bleibt gültig
        anzahl, fehler = services.integritaet_pruefen()
        self.assertEqual(fehler, [])

    def test_plan_entwurf_loeschen(self):
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma1], self.planer)
        services.plan_loeschen(p, self.planer)
        self.assertFalse(Plan.objects.exists())
        self.assertFalse(Einsatz.objects.exists())
        self.assertTrue(Schichtplanprotokoll.objects.filter(aktion="PLAN_GELOESCHT").exists())


class TriggerTests(Basis):
    def setUp(self):
        if not PG:
            self.skipTest("Datenbank-Trigger nur unter PostgreSQL")
        self.p = self._plan()
        services.einsaetze_anlegen(self.p, [MONTAG], self.F, [self.ma1], self.planer)
        self.p = self._freigeben(self.p)

    def _verboten(self, aufruf):
        with self.assertRaises(DatabaseError), transaction.atomic():
            aufruf()

    def test_plan_und_einsaetze_unveraenderlich(self):
        self._verboten(lambda: Plan.objects.filter(pk=self.p.pk).update(bemerkung="manipuliert"))
        self._verboten(lambda: Plan.objects.filter(pk=self.p.pk).update(status="ENTWURF"))
        self._verboten(lambda: Plan.objects.filter(pk=self.p.pk).update(status="ERSETZT", bemerkung="x",
                                                                        ersetzt_am=self.p.freigegeben_am))
        self._verboten(lambda: Plan.objects.filter(pk=self.p.pk).delete())
        self._verboten(lambda: Einsatz.objects.filter(plan=self.p).update(mitarbeiter=self.ma2))
        self._verboten(lambda: Einsatz.objects.filter(plan=self.p).delete())
        self._verboten(lambda: Einsatz.objects.create(plan=self.p, datum=MONTAG, schicht=self.S, mitarbeiter=self.ma2))

    def test_ersetzt_nur_status_und_zeitpunkt(self):
        Plan.objects.filter(pk=self.p.pk).update(status="ERSETZT", ersetzt_am=self.p.freigegeben_am)
        self._verboten(lambda: Plan.objects.filter(pk=self.p.pk).update(status="FREIGEGEBEN"))

    def test_freigabe_ohne_pruefsumme(self):
        p = self._plan(linie=self.linie2)
        self._verboten(lambda: Plan.objects.filter(pk=p.pk).update(status="FREIGEGEBEN",
                                                                   freigegeben_am=self.p.freigegeben_am,
                                                                   pruefsumme="x" * 64, nummer=""))

    def test_protokoll_unveraenderlich(self):
        self._verboten(lambda: Schichtplanprotokoll.objects.update(grund="x"))
        self._verboten(lambda: Schichtplanprotokoll.objects.all().delete())

    def test_erp_pruefen(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        self.assertEqual(len(PFLICHT_TRIGGER), 124)
        out = StringIO()
        call_command("erp_pruefen", "--ohne-pdf", stdout=out, stderr=StringIO())
        self.assertIn("Prüfsummen/Hash-Kette Schichtplanung", out.getvalue())
        self.assertIn("Trigger: 124/124", out.getvalue())


class TauschTests(Basis):
    def setUp(self):
        self.p = self._plan()
        services.einsaetze_anlegen(self.p, [MONTAG], self.F, [self.ma1], self.planer)
        self.p = self._freigeben(self.p)
        self.e = self.p.einsaetze.get()

    def test_tausch_genehmigen_aendert_belegung(self):
        t = services.tausch_beantragen(self.e, self.ma2, self.planer, "Arzttermin")
        with self.assertRaises(SchichtplanFehler):
            services.tausch_beantragen(self.e, self.ma3, self.planer)  # nur ein offener Antrag
        services.tausch_entscheiden(t, True, self.planer)
        b = services.belegungen_plan(self.p)[0]
        self.assertEqual(b.mitarbeiter_id, self.ma2.pk)
        self.assertEqual(self.e.mitarbeiter_id, self.ma1.pk)  # Einsatz selbst unverändert
        self.assertEqual(services.integritaet_pruefen()[1], [])
        mein = services.mein_dienstplan(self.ma2, MONTAG, MONTAG)
        self.assertEqual(len(mein["einsaetze"]), 1)
        self.assertEqual(services.mein_dienstplan(self.ma1, MONTAG, MONTAG)["einsaetze"], [])

    def test_tausch_mit_warnung_braucht_bestaetigung(self):
        p2 = self._plan(von=MONTAG - timedelta(days=7), linie=self.linie2, tage=7)
        services.einsaetze_anlegen(p2, [MONTAG - timedelta(days=1)], self.S, [self.ma2], self.planer)  # So 14–22
        self._freigeben(p2)
        t = services.tausch_beantragen(self.e, self.ma2, self.planer)
        self.assertIn("§ 5 ArbZG", self._regeln(services.tausch_pruefen(t)))
        with self.assertRaises(SchichtplanFehler):
            services.tausch_entscheiden(t, True, self.planer)
        t = services.tausch_entscheiden(t, True, self.planer, bestaetigt=True)
        self.assertTrue(any("§ 5 ArbZG" in w for w in t.warnungen))

    def test_ablehnung_braucht_begruendung(self):
        t = services.tausch_beantragen(self.e, self.ma2, self.planer)
        with self.assertRaises(SchichtplanFehler):
            services.tausch_entscheiden(t, False, self.planer)
        self.assertEqual(services.tausch_entscheiden(t, False, self.planer, "Besetzung").status,
                         Tausch.Status.ABGELEHNT)

    def test_neue_version_zieht_offene_antraege_zurueck_und_uebernimmt_tausch(self):
        t1 = services.tausch_beantragen(self.e, self.ma2, self.planer)
        services.tausch_entscheiden(t1, True, self.planer)
        neu = services.neue_version(self.p, self.planer)
        self.assertEqual(neu.einsaetze.get().mitarbeiter_id, self.ma2.pk)


class AbwesenheitTests(Basis):
    def test_ueberschneidung_und_entscheidung(self):
        a = services.abwesenheit_speichern(Abwesenheit(mitarbeiter=self.ma1, von=MONTAG, bis=MONTAG + timedelta(days=4)),
                                           self.pv)
        self.assertEqual(a.status, Abwesenheit.Status.BEANTRAGT)
        with self.assertRaises(SchichtplanFehler):
            services.abwesenheit_speichern(Abwesenheit(mitarbeiter=self.ma1, von=MONTAG + timedelta(days=2),
                                                       bis=MONTAG + timedelta(days=8)), self.pv)
        with self.assertRaises(SchichtplanFehler):
            services.abwesenheit_entscheiden(a, Abwesenheit.Status.ABGELEHNT, self.pv)
        services.abwesenheit_entscheiden(a, Abwesenheit.Status.GENEHMIGT, self.pv)
        services.abwesenheit_entscheiden(a, Abwesenheit.Status.STORNIERT, self.pv)
        a.refresh_from_db()
        self.assertEqual(a.status, Abwesenheit.Status.STORNIERT)

    def test_protokoll_ohne_art_und_grund(self):
        services.abwesenheit_speichern(Abwesenheit(mitarbeiter=self.ma1, art=Abwesenheit.Art.KRANK, von=MONTAG,
                                                   bis=MONTAG, grund="geheim"), self.pv)
        p = Schichtplanprotokoll.objects.get(aktion="ABWESENHEIT")
        self.assertNotIn("art", p.daten)
        self.assertNotIn("geheim", str(p.daten))


class SollIstTests(Basis):
    def test_soll_ist_zusammengefasst(self):
        von = date(2026, 11, 2)
        p = self._plan(von=von)
        services.einsaetze_anlegen(p, [von], self.F, [self.ma1, self.ma2], self.planer)
        with self.assertRaises(SchichtplanFehler):
            services.soll_ist(p, self.planer)
        p = self._freigeben(p)
        zeilen, summe = services.soll_ist(p, self.planer)
        self.assertEqual(len(zeilen), 1)
        self.assertEqual((zeilen[0]["soll_personen"], zeilen[0]["erschienen"]), (2, 0))
        self.assertEqual(zeilen[0]["soll_std"], 15.0)  # 2 × (8 h − 30 min Pause)
        self.assertNotIn("mitarbeiter", zeilen[0])
        self.assertTrue(Schichtplanprotokoll.objects.filter(aktion="SOLL_IST").exists())


class RechteTests(Basis):
    def test_profile(self):
        alle_module = ["schichtplanung", "schichtplanung_abwesenheit", "stammdaten", "produktion"]
        self.assertIn("schichtplanung", AUSGENOMMEN)
        self.assertIn("schichtplanung_abwesenheit", AUSGENOMMEN)
        self.assertNotIn("schichtplanung", standardrechte("Nur Lesen", alle_module))
        fl = standardrechte("Fertigungsleitung", alle_module)
        self.assertEqual(sorted(fl["schichtplanung"]), sorted(ALLE))
        self.assertNotIn("schichtplanung_abwesenheit", fl)
        self.assertEqual(sorted(standardrechte("Personalverwaltung", alle_module)["schichtplanung_abwesenheit"]),
                         sorted(ALLE))
        self.assertEqual(standardrechte("Leitung", alle_module)["schichtplanung_abwesenheit"], ["lesen"])

    def test_ohne_recht_403(self):
        self.client.force_login(self.fremd)
        for name in ("index", "tausche", "abwesenheiten", "protokoll", "plan_neu", "bedarf_liste"):
            self.assertEqual(self.client.get(reverse(f"schichtplanung:{name}")).status_code, 403, name)
        self.assertEqual(self.client.get(reverse("schichtplanung:mein")).status_code, 200)

    def test_leser(self):
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("schichtplanung:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("schichtplanung:plan_neu")).status_code, 403)
        self.assertEqual(self.client.get(reverse("schichtplanung:protokoll")).status_code, 403)
        self.assertEqual(self.client.get(reverse("schichtplanung:abwesenheiten")).status_code, 403)

    def test_planer_sieht_keine_abwesenheitsart(self):
        a = services.abwesenheit_speichern(Abwesenheit(mitarbeiter=self.ma1, art=Abwesenheit.Art.KRANK, von=MONTAG,
                                                       bis=MONTAG, grund="Geheimgrund"), self.pv, genehmigen=True)
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma1], self.planer)
        self.client.force_login(self.planer)
        inhalt = self.client.get(reverse("schichtplanung:plan", args=[p.pk])).content.decode()
        self.assertIn("abwesend", inhalt)
        self.assertNotIn("Arbeitsunfähigkeit", inhalt)
        self.assertNotIn("Geheimgrund", inhalt)
        self.assertEqual(self.client.get(reverse("schichtplanung:abwesenheit", args=[a.pk])).status_code, 403)
        self.client.force_login(self.pv)
        inhalt = self.client.get(reverse("schichtplanung:abwesenheit", args=[a.pk])).content.decode()
        self.assertIn("Arbeitsunfähigkeit", inhalt)


class OberflaecheTests(Basis):
    def test_ablauf_ueber_views(self):
        self.client.force_login(self.pv)
        r = self.client.post(reverse("schichtplanung:plan_neu"), {"linie": self.linie.pk, "von": "04.03.2030",
                                                                  "bis": "08.03.2030", "bemerkung": ""})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        p = Plan.objects.get()
        r = self.client.post(reverse("schichtplanung:einsatz_neu", args=[p.pk]), {
            "von": "04.03.2030", "bis": "08.03.2030", "schicht": self.F.pk, "mitarbeiter": [self.ma1.pk, self.ma2.pk],
            "wochenende": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(p.einsaetze.count(), 10)
        self.client.post(reverse("schichtplanung:plan_pruefen", args=[p.pk]))
        self.client.post(reverse("schichtplanung:plan_freigeben", args=[p.pk]), {"bestaetigt": "on"})
        p.refresh_from_db()
        self.assertEqual(p.status, Plan.Status.FREIGEGEBEN)
        for url in (reverse("schichtplanung:index"), reverse("schichtplanung:plan", args=[p.pk]),
                    reverse("schichtplanung:plan_druck", args=[p.pk]), reverse("schichtplanung:soll_ist", args=[p.pk]),
                    reverse("schichtplanung:tausche"), reverse("schichtplanung:abwesenheiten"),
                    reverse("schichtplanung:abwesenheit_neu"), reverse("schichtplanung:protokoll"),
                    reverse("schichtplanung:bedarf_liste"), reverse("schichtplanung:modelle_liste"),
                    reverse("schichtplanung:zuordnungen_liste"),
                    reverse("schichtplanung:tausch_neu", args=[p.einsaetze.first().pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        r = self.client.post(reverse("schichtplanung:tausch_neu", args=[p.einsaetze.filter(mitarbeiter=self.ma1)
                                                                        .first().pk]),
                             {"uebernehmer": self.ma3.pk, "begruendung": "Termin"})
        t = Tausch.objects.get()
        self.assertRedirects(r, reverse("schichtplanung:tausch", args=[t.pk]))
        self.assertEqual(self.client.get(reverse("schichtplanung:tausch", args=[t.pk])).status_code, 200)
        self.client.post(reverse("schichtplanung:tausch_genehmigen", args=[t.pk]), {"bestaetigt": "on"})
        t.refresh_from_db()
        self.assertEqual(t.status, Tausch.Status.GENEHMIGT)

    def test_abwesenheit_ueber_views(self):
        self.client.force_login(self.pv)
        r = self.client.post(reverse("schichtplanung:abwesenheit_neu"), {
            "mitarbeiter": self.ma1.pk, "art": "URLAUB", "von": "04.03.2030", "bis": "06.03.2030", "grund": ""})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        a = Abwesenheit.objects.get()
        self.assertEqual(self.client.get(reverse("schichtplanung:abwesenheit", args=[a.pk])).status_code, 200)
        self.client.post(reverse("schichtplanung:abwesenheit_entscheiden", args=[a.pk, "genehmigen"]))
        a.refresh_from_db()
        self.assertEqual(a.status, Abwesenheit.Status.GENEHMIGT)

    def test_mein_dienstplan(self):
        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma1], self.planer)
        services.einsaetze_anlegen(p, [MONTAG], self.S, [self.ma2], self.planer)
        self._freigeben(p)
        services.abwesenheit_speichern(Abwesenheit(mitarbeiter=self.ma1, art=Abwesenheit.Art.URLAUB,
                                                   von=MONTAG + timedelta(days=10), bis=MONTAG + timedelta(days=11)),
                                       self.pv)
        heute = MONTAG - timedelta(days=3)
        mein = services.mein_dienstplan(self.ma1, heute, heute + timedelta(days=30))
        self.assertEqual([b.mitarbeiter_id for b in mein["einsaetze"]], [self.ma1.pk])
        self.assertEqual(len(mein["abwesenheiten"]), 1)
        self.client.force_login(self.mau)
        r = self.client.get(reverse("schichtplanung:mein"))
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Beta", r.content.decode())  # keine fremden Personen
        self.client.force_login(self.fremd)
        self.assertContains(self.client.get(reverse("schichtplanung:mein")), "mit keinem Mitarbeiter verknüpft")

    def test_menue_eintrag(self):
        self.client.force_login(self.mau)
        self.assertContains(self.client.get(reverse("schichtplanung:mein")), "Mein Dienstplan")

    def test_dashboard_hinweise(self):
        from django.test import RequestFactory

        p = self._plan()
        services.einsaetze_anlegen(p, [MONTAG], self.F, [self.ma1], self.planer)
        services.plan_pruefen(p, self.planer)
        req = RequestFactory().get("/")
        req.user = self.pv
        from .views import dashboard_hinweise

        self.assertTrue(any("Freigabe" in h["text"] for h in dashboard_hinweise(req)))
