"""Tests Projektplanung (P3 Feature 3): Modelle/GoBD, Status-Workflow, Phasen/Meilensteine, Zuordnungen und
Buchungen, Budget vs. Ist, Gantt, Oberfläche/Rechte, REST-API, Dashboard-Widget, Bericht und Query-Budget."""
from datetime import date, timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE

from . import auswertung, gantt, services
from .models import Kostenart, Meilenstein, Projekt, Projektbuchung, ProjektFehler, Projektprotokoll, Projektzuordnung

HEUTE = timezone.localdate()
START = HEUTE - timedelta(days=30)
ENDE = HEUTE + timedelta(days=60)


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        from apps.stammdaten.models import Einheit, Geschaeftspartner, Steuersatz

        U = get_user_model()
        cls.admin = U.objects.create_superuser("prj_admin", "a@example.invalid", "geheim12345")

        def benutzer(name, rolle):
            u = U.objects.create_user(name, f"{name}@example.invalid", "geheim12345")
            Rolle.objects.get(name=rolle).benutzer.add(u)
            return u

        cls.leitung = benutzer("prj_leitung", "Leitung")
        cls.vertrieb = benutzer("prj_vertrieb", "Vertrieb")
        cls.buchhaltung = benutzer("prj_buchhaltung", "Buchhaltung")
        cls.gast = benutzer("prj_gast", "Nur Lesen")
        cls.kunde = Geschaeftspartner.objects.create(name="Projektkunde AG", ist_kunde=True)
        cls.lieferant = Geschaeftspartner.objects.create(name="Montage Meier", ist_lieferant=True)
        cls.einheit, cls.steuer = Einheit.objects.first(), Steuersatz.objects.first()

    def projekt(self, **kw):
        kw.setdefault("titel", "Sondermaschine")
        kw.setdefault("start", START)
        kw.setdefault("ende", ENDE)
        kw.setdefault("budget_material", D("10000"))
        kw.setdefault("budget_fremdleistung", D("5000"))
        kw.setdefault("budget_personal", D("4000"))
        kw.setdefault("budget_sonstiges", D("1000"))
        return services.projekt_anlegen(self.vertrieb, **kw)

    def bestellung(self, summe="3000", status="BESTELLT", typ="BESTELLUNG"):
        from apps.einkauf.models import Bestellung

        b = Bestellung.objects.create(typ=typ, lieferant=self.lieferant)
        Bestellung.objects.filter(pk=b.pk).update(summe_netto=D(summe), status=status)
        b.refresh_from_db()
        return b

    def rechnung(self, summe, bestellung=None, nummer=None):
        from apps.fibu.models import Eingangsrechnung

        n = Eingangsrechnung.objects.count() + 1
        return Eingangsrechnung.objects.create(nummer=nummer or f"ER-PRJ-{n}", lieferant=self.lieferant,
                                               rechnungsnummer=f"R{n}", rechnungsdatum=HEUTE, eingangsdatum=HEUTE,
                                               summe_netto=D(summe), bestellung=bestellung)

    def fa_mit_zeit(self, nummer="FA-PRJ-1", stunden=2, lohn="20", platz="30"):
        """Fertigungsauftrag mit einer abgeschlossenen Stempelung (Lohn + Arbeitsplatzkosten je Stunde)."""
        from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag, Stempelung
        from apps.stammdaten.models import Arbeitsplatz, Artikel, Mitarbeiter

        art, _ = Artikel.objects.get_or_create(artikelnummer="PRJ-ERZ", defaults={
            "bezeichnung": "Baugruppe", "einheit": self.einheit, "steuersatz": self.steuer})
        fa = Fertigungsauftrag.objects.create(nummer=nummer, artikel=art, menge=1, status="IN_ARBEIT")
        ap, _ = Arbeitsplatz.objects.get_or_create(code="PRJ-AP", defaults={"bezeichnung": "Montage",
                                                                             "stundensatz": D(platz)})
        ag = FAArbeitsgang.objects.create(auftrag=fa, position=10, bezeichnung="Montage", arbeitsplatz=ap,
                                          lohnart="ZEIT")
        ma, _ = Mitarbeiter.objects.get_or_create(personalnummer="PRJ-1", defaults={
            "vorname": "Pia", "nachname": "Projekt", "stundenlohn": D(lohn)})
        beginn = timezone.now() - timedelta(days=1)
        Stempelung.objects.create(mitarbeiter=ma, arbeitsgang=ag, beginn=beginn,
                                  ende=beginn + timedelta(hours=stunden))
        return fa


# ---------------------------------------------------------------- Projekt / Workflow

class ProjektTests(Basis):
    def test_anlegen_nummer_protokoll(self):
        p = self.projekt()
        self.assertTrue(p.nummer.startswith("PRJ-"))
        self.assertEqual((p.status, p.budget), (Projekt.Status.GEPLANT, D("20000")))
        self.assertEqual(p.protokoll.get().aktion, Projektprotokoll.Aktion.ANGELEGT)
        with self.assertRaises(ValidationError) as ctx:
            self.projekt(start=ENDE, ende=START)
        self.assertIn("ende", ctx.exception.message_dict)
        with self.assertRaises(ValidationError):
            self.projekt(budget_material=D("-1"))

    def test_auftrag_kunde_und_eindeutig(self):
        from apps.vertrieb.models import Auftrag

        a = Auftrag.objects.create(partner=self.kunde)
        p = self.projekt(auftrag=a)
        self.assertEqual(p.kunde, self.kunde)
        with self.assertRaises(ValidationError) as ctx:
            self.projekt(auftrag=a)
        self.assertIn(p.nummer, str(ctx.exception))

    def test_budget_nach_start_nur_mit_freigabe(self):
        p = self.projekt()
        services.projekt_bearbeiten(p, {"budget_material": D("12000")}, self.vertrieb)  # geplant: aendern reicht
        services.projekt_status(p, "starten", self.vertrieb)
        with self.assertRaises(ProjektFehler):
            services.projekt_bearbeiten(p, {"budget_material": D("15000")}, self.vertrieb)
        services.projekt_bearbeiten(p, {"titel": "Neu"}, self.vertrieb)                 # sonst frei
        services.projekt_bearbeiten(p, {"budget_material": D("15000")}, self.leitung)
        p.refresh_from_db()
        self.assertEqual((p.titel, p.budget_material), ("Neu", D("15000")))
        budget = p.protokoll.filter(aktion=Projektprotokoll.Aktion.BUDGET)
        self.assertEqual(budget.count(), 2)
        self.assertIn("22.000,00", budget.first().text)

    def test_status_workflow_und_abschluss(self):
        p = self.projekt()
        with self.assertRaises(ProjektFehler):
            services.projekt_status(p, "abschliessen", self.leitung)            # aus GEPLANT nicht möglich
        services.projekt_status(p, "starten", self.vertrieb)
        with self.assertRaises(ProjektFehler):
            services.projekt_status(p, "pausieren", self.vertrieb)              # Grund fehlt
        services.projekt_status(p, "pausieren", self.vertrieb, grund="Material fehlt")
        services.projekt_status(p, "fortsetzen", self.vertrieb)
        ms = services.meilenstein_speichern(p, {"name": "Abnahme", "termin": HEUTE}, self.vertrieb)
        with self.assertRaises(ProjektFehler) as ctx:
            services.projekt_status(p, "abschliessen", self.leitung)
        self.assertIn("Abnahme", str(ctx.exception))
        services.meilenstein_erreicht(ms, self.vertrieb)
        services.buchen(p, self.vertrieb, kostenart=Kostenart.SONSTIGES, text="Reise", betrag=D("250"))
        p = services.projekt_status(p, "abschliessen", self.leitung)
        self.assertEqual(p.status, Projekt.Status.ABGESCHLOSSEN)
        self.assertIsNotNone(p.abgeschlossen_am)
        eintrag = p.protokoll.get(aktion=Projektprotokoll.Aktion.ABSCHLUSS)
        self.assertEqual(eintrag.daten["kennzahlen"]["ist"], "250.00")
        with self.assertRaises(ProjektFehler):
            services.buchen(p, self.vertrieb, kostenart=Kostenart.SONSTIGES, text="Zu spät", betrag=D("1"))
        with self.assertRaises(ProjektFehler):
            services.projekt_status(p, "wiederaufnehmen", self.leitung)        # Grund Pflicht
        p = services.projekt_status(p, "wiederaufnehmen", self.leitung, grund="Nacharbeit")
        self.assertEqual((p.status, p.abgeschlossen_am), (Projekt.Status.AKTIV, None))
        services.projekt_status(p, "abbrechen", self.leitung, grund="Kunde storniert")
        p.refresh_from_db()
        self.assertEqual(p.status, Projekt.Status.ABGEBROCHEN)

    def test_verschieben(self):
        p = self.projekt()
        ph = services.phase_speichern(p, {"name": "Konstruktion", "start": START, "ende": START + timedelta(10)})
        offen = services.meilenstein_speichern(p, {"name": "Freigabe", "termin": START + timedelta(10)})
        erreicht = services.meilenstein_speichern(p, {"name": "Kickoff", "termin": START})
        services.meilenstein_erreicht(erreicht)
        services.projekt_verschieben(p, 7, self.vertrieb)
        p.refresh_from_db()
        ph.refresh_from_db()
        offen.refresh_from_db()
        erreicht.refresh_from_db()
        self.assertEqual((p.start, p.ende, ph.start), (START + timedelta(7), ENDE + timedelta(7), START + timedelta(7)))
        self.assertEqual(offen.termin, START + timedelta(17))
        self.assertEqual(erreicht.termin, START)                               # erreichte bleiben
        self.assertIn("7 Tage verschoben", p.protokoll.first().text)


class PhasenMeilensteinTests(Basis):
    def test_phase_pruefungen(self):
        p = self.projekt()
        a = services.phase_speichern(p, {"name": "A", "start": START, "ende": START + timedelta(9)})
        self.assertEqual(a.reihenfolge, 10)
        with self.assertRaises(ValidationError) as ctx:
            services.phase_speichern(p, {"name": "zu früh", "start": START - timedelta(1), "ende": START})
        self.assertIn("start", ctx.exception.message_dict)
        with self.assertRaises(ValidationError) as ctx:
            services.phase_speichern(p, {"name": "B", "start": START + timedelta(5), "ende": START + timedelta(20),
                                         "vorgaenger": a})
        self.assertIn("Ende-Anfang", str(ctx.exception))
        b = services.phase_speichern(p, {"name": "B", "start": START + timedelta(9), "ende": START + timedelta(20),
                                         "vorgaenger": a, "fortschritt": 50})
        self.assertEqual(b.reihenfolge, 20)
        with self.assertRaises(ValidationError) as ctx:
            services.phase_speichern(p, {"vorgaenger": b}, phase=a)
        self.assertIn("Zirkulär", str(ctx.exception))
        with self.assertRaises(ValidationError):
            services.phase_speichern(p, {"ende": START + timedelta(12)}, phase=a)  # Nachfolger beginnt früher
        with self.assertRaises(ValidationError):
            services.phase_speichern(p, {"fortschritt": 120}, phase=a)
        with self.assertRaises(ValidationError) as ctx:
            services.projekt_bearbeiten(p, {"ende": START + timedelta(15)})
        self.assertIn("B", str(ctx.exception))
        services.phase_entfernen(b)
        self.assertEqual(p.phasen.count(), 1)

    def test_phase_mit_buchung_nicht_entfernbar(self):
        p = self.projekt()
        ph = services.phase_speichern(p, {"name": "A", "start": START, "ende": ENDE})
        services.buchen(p, kostenart=Kostenart.SONSTIGES, text="x", betrag=D("1"), phase=ph)
        with self.assertRaises(ProjektFehler):
            services.phase_entfernen(ph)

    def test_meilensteine(self):
        p = self.projekt()
        with self.assertRaises(ValidationError):
            services.meilenstein_speichern(p, {"name": "außerhalb", "termin": ENDE + timedelta(1)})
        alt = services.meilenstein_speichern(p, {"name": "Konzept", "termin": START + timedelta(5)})
        neu = services.meilenstein_speichern(p, {"name": "Abnahme", "termin": ENDE})
        self.assertEqual((alt.zustand, neu.zustand), ("ueberfaellig", "offen"))
        with self.assertRaises(ProjektFehler):
            services.meilenstein_erreicht(alt, datum=HEUTE + timedelta(1))
        services.meilenstein_erreicht(alt)
        alt.refresh_from_db()
        self.assertEqual(alt.zustand, "erreicht")
        self.assertIn("Tage Verzug", p.protokoll.first().text)
        with self.assertRaises(ProjektFehler):
            services.meilenstein_erreicht(alt)
        with self.assertRaises(ProjektFehler):
            services.meilenstein_zuruecksetzen(alt, grund="")
        services.meilenstein_zuruecksetzen(alt, grund="Nachbesserung")
        alt.refresh_from_db()
        self.assertIsNone(alt.erreicht_am)
        services.meilenstein_entfernen(neu)
        self.assertEqual(list(p.meilensteine.values_list("name", flat=True)), ["Konzept"])


# ---------------------------------------------------------------- Zuordnungen, Buchungen, Kennzahlen

class KostenTests(Basis):
    def test_bestellung_obligo_und_rechnung(self):
        p = self.projekt()
        b = self.bestellung("3000")
        services.zuordnen(p, "BESTELLUNG", b, self.vertrieb)
        k = auswertung.kennzahlen([p])[p.pk]
        self.assertEqual((k.ist_summe, k.obligo_summe, k.prognose), (D("0"), D("3000"), D("3000")))
        self.rechnung("1000", bestellung=b)
        k = auswertung.kennzahlen([p])[p.pk]
        self.assertEqual((k.ist[Kostenart.MATERIAL], k.obligo[Kostenart.MATERIAL]), (D("1000"), D("2000")))
        self.assertEqual((k.verbrauch, k.rest, k.ampel), (15, D("17000"), "gruen"))
        # Rechnung zur bereits zugeordneten Bestellung ist nicht direkt zuordenbar (keine Doppelzählung)
        er2 = self.rechnung("500", bestellung=b)
        with self.assertRaises(ProjektFehler):
            services.zuordnen(p, "EINGANGSRECHNUNG", er2)
        with self.assertRaises(ProjektFehler):
            services.zuordnen(self.projekt(), "BESTELLUNG", b)                    # schon zugeordnet
        with self.assertRaises(ProjektFehler):
            services.zuordnen(p, "BESTELLUNG", self.bestellung(typ="ANFRAGE"))
        with self.assertRaises(ProjektFehler):
            services.zuordnen(p, "BESTELLUNG", self.bestellung(status="STORNIERT"))

    def test_rechnung_direkt_fa_und_buchungen(self):
        p = self.projekt(stundensatz=D("80"))
        er = self.rechnung("4800")
        services.zuordnen(p, "EINGANGSRECHNUNG", er, kostenart=Kostenart.FREMDLEISTUNG)
        fa = self.fa_mit_zeit()
        services.zuordnen(p, "FERTIGUNGSAUFTRAG", fa)
        b = services.buchen(p, self.vertrieb, text="Inbetriebnahme", stunden=D("2.5"))
        self.assertEqual((b.betrag, b.kostenart), (D("200.00"), Kostenart.PERSONAL))
        services.buchen(p, self.vertrieb, kostenart=Kostenart.SONSTIGES, text="Reise", betrag=D("300"))
        k, quellen = auswertung.kennzahlen([p], details=True)
        k = k[p.pk]
        # FA: 2 h × (20 € Lohn + 30 € Platz) = 100 € Personal; + 200 € Projektstunden
        self.assertEqual(k.ist[Kostenart.PERSONAL], D("300.00"))
        self.assertEqual(k.ist[Kostenart.FREMDLEISTUNG], D("4800"))
        self.assertEqual(k.ist[Kostenart.SONSTIGES], D("300"))
        self.assertEqual(k.stunden, D("4.50"))
        self.assertEqual(k.ampel, "gruen")
        self.assertEqual({q["art"] for q in quellen[p.pk]}, {"Eingangsrechnung", "Fertigungsauftrag"})
        g = services.buchung_stornieren(b, self.leitung, "falscher Satz")
        self.assertEqual((g.betrag, g.stunden), (D("-200.00"), D("-2.50")))
        with self.assertRaises(ProjektFehler):
            services.buchung_stornieren(b, self.leitung, "doppelt")
        with self.assertRaises(ProjektFehler):
            services.buchung_stornieren(g, self.leitung, "Storno vom Storno")
        self.assertEqual(auswertung.kennzahlen([p])[p.pk].ist[Kostenart.PERSONAL], D("100.00"))
        z = Projektzuordnung.objects.get(eingangsrechnung=er)
        services.zuordnung_loesen(z, self.leitung, "falsches Projekt")
        self.assertEqual(auswertung.kennzahlen([p])[p.pk].ist[Kostenart.FREMDLEISTUNG], D("0"))

    def test_buchung_pruefungen(self):
        p = self.projekt()
        for daten, feld in [({"text": "x"}, "betrag"), ({"text": "", "betrag": D("1"), "kostenart": "SONSTIGES"},
                                                        "text"),
                            ({"text": "x", "betrag": D("1")}, "kostenart"),
                            ({"text": "x", "betrag": D("1"), "kostenart": "SONSTIGES",
                              "datum": HEUTE + timedelta(1)}, "datum")]:
            with self.subTest(feld=feld), self.assertRaises(ValidationError) as ctx:
                services.buchen(p, **daten)
            self.assertIn(feld, ctx.exception.message_dict)

    def test_fa_aus_kundenauftrag_und_auftragswert(self):
        from apps.vertrieb.models import Auftrag, AuftragPosition

        fa = self.fa_mit_zeit()
        a = Auftrag.objects.create(partner=self.kunde)
        AuftragPosition.objects.create(auftrag=a, artikel=fa.artikel, menge=D(2), einzelpreis=D("5000"),
                                       steuersatz=D(19), fertigungsauftrag=fa)
        p = self.projekt(auftrag=a)
        k, quellen = auswertung.kennzahlen([p], details=True)
        self.assertEqual((k[p.pk].auftragswert, k[p.pk].ist_summe), (D("10000"), D("100.00")))
        self.assertEqual(k[p.pk].deckungsbeitrag, D("9900.00"))
        self.assertTrue(quellen[p.pk][0]["aus_auftrag"])
        # explizite Zuordnung zu einem anderen Projekt hat Vorrang
        anderes = self.projekt()
        services.zuordnen(anderes, "FERTIGUNGSAUFTRAG", fa)
        k = auswertung.kennzahlen([p, anderes])
        self.assertEqual((k[p.pk].ist_summe, k[anderes.pk].ist_summe), (D("0"), D("100.00")))

    @override_settings(ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT=50)
    def test_ampel(self):
        p = self.projekt(budget_material=D("1000"), budget_fremdleistung=0, budget_personal=0, budget_sonstiges=0)
        services.buchen(p, kostenart="MATERIAL", text="a", betrag=D("400"))
        self.assertEqual(auswertung.kennzahlen([p])[p.pk].ampel, "gruen")
        services.buchen(p, kostenart="MATERIAL", text="b", betrag=D("200"))
        self.assertEqual(auswertung.kennzahlen([p])[p.pk].ampel, "gelb")
        services.buchen(p, kostenart="MATERIAL", text="c", betrag=D("400"))
        self.assertEqual(auswertung.kennzahlen([p])[p.pk].ampel, "rot")
        ohne = self.projekt(budget_material=0, budget_fremdleistung=0, budget_personal=0, budget_sonstiges=0)
        self.assertEqual(auswertung.kennzahlen([ohne])[ohne.pk].ampel, "")

    def test_kennzahlen_konstante_queries(self):
        projekte = [self.projekt() for _ in range(2)]
        for p in projekte:
            services.zuordnen(p, "BESTELLUNG", self.bestellung())
            services.buchen(p, kostenart="SONSTIGES", text="x", betrag=D("1"))
        with CaptureQueriesContext(connection) as klein:
            auswertung.kennzahlen(Projekt.objects.all(), details=True)
        for i in range(6):
            p = self.projekt()
            services.zuordnen(p, "BESTELLUNG", self.bestellung())
            services.zuordnen(p, "FERTIGUNGSAUFTRAG", self.fa_mit_zeit(nummer=f"FA-Q{i}"))
            services.zuordnen(p, "EINGANGSRECHNUNG", self.rechnung("10"))
        with CaptureQueriesContext(connection) as gross:
            auswertung.kennzahlen(Projekt.objects.all(), details=True)
        self.assertLessEqual(len(gross), len(klein) + 2)   # + Entnahmen/Stempelungen erstmals vorhanden
        self.assertLessEqual(len(gross), 8)

    def test_termine(self):
        p = self.projekt()
        services.projekt_status(p, "starten")
        services.phase_speichern(p, {"name": "A", "start": START, "ende": ENDE, "fortschritt": 0})
        q = auswertung.mit_terminen(Projekt.objects.filter(pk=p.pk)).get()
        self.assertEqual((q.fortschritt_ist, q.ms_offen), (0, 0))
        self.assertEqual(auswertung.termin_ampel(q, q.fortschritt_ist, q.ms_ueberfaellig), "gelb")  # 33 % Plan
        services.meilenstein_speichern(p, {"name": "M", "termin": HEUTE - timedelta(1)})
        q = auswertung.mit_terminen(Projekt.objects.filter(pk=p.pk)).get()
        self.assertEqual((q.ms_offen, q.ms_ueberfaellig, q.ms_naechster), (1, 1, HEUTE - timedelta(1)))
        self.assertEqual(auswertung.termin_ampel(q, q.fortschritt_ist, q.ms_ueberfaellig), "rot")
        self.assertEqual(auswertung.plan_fortschritt(p, START - timedelta(1)), 0)
        self.assertEqual(auswertung.plan_fortschritt(p, ENDE), 100)


# ---------------------------------------------------------------- GoBD

class GoBDTests(Basis):
    def test_buchung_und_protokoll_unveraenderlich(self):
        p = self.projekt()
        b = services.buchen(p, kostenart="SONSTIGES", text="x", betrag=D("5"))
        with self.assertRaises(ProjektFehler):
            b.save()
        with self.assertRaises(ProjektFehler):
            b.delete()
        e = p.protokoll.first()
        with self.assertRaises(Exception):
            e.save()
        if connection.vendor != "postgresql":
            return
        for sql in ["UPDATE projekte_projektbuchung SET betrag = 1 WHERE id = %s",
                    "DELETE FROM projekte_projektbuchung WHERE id = %s"]:
            with self.subTest(sql=sql), self.assertRaises(Exception), transaction.atomic():
                with connection.cursor() as c:
                    c.execute(sql, [b.pk])
        for sql in ["UPDATE projekte_projektprotokoll SET text = 'x' WHERE id = %s",
                    "DELETE FROM projekte_projektprotokoll WHERE id = %s"]:
            with self.subTest(sql=sql), self.assertRaises(Exception), transaction.atomic():
                with connection.cursor() as c:
                    c.execute(sql, [e.pk])


# ---------------------------------------------------------------- Gantt

class GanttTests(SimpleTestCase):
    def test_positionen_und_raster(self):
        von = date(2026, 1, 5)            # Montag
        z = [gantt.Balken("A", von, von + timedelta(6)), gantt.Balken("B", von + timedelta(7), von + timedelta(13),
                                                                      marken=[{"termin": von + timedelta(13)}])]
        g = gantt.erstellen(z, stichtag=von + timedelta(7))
        self.assertEqual((g.von, g.bis, g.raster), (von, von + timedelta(13), "woche"))
        self.assertEqual((z[0].left, z[0].width, z[1].left, z[1].width), (0, 50, 50, 50))
        self.assertEqual(g.heute_left, round(7.5 * 100 / 14, 2))
        self.assertEqual([a["text"] for a in g.achse], ["KW 2", "KW 3"])
        self.assertTrue(all(0 <= m["left"] <= 100 for m in z[1].marken))
        self.assertIsNone(gantt.erstellen([]))

    def test_monate_und_quartale(self):
        achse, raster = gantt.achse(date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual((raster, len(achse), achse[0]["text"]), ("monat", 12, "Jan 26"))
        self.assertAlmostEqual(sum(a["width"] for a in achse), 100, delta=0.1)
        achse, raster = gantt.achse(date(2026, 2, 1), date(2027, 12, 31))
        self.assertEqual((raster, achse[0]["text"], achse[-1]["text"]), ("quartal", "Q1/26", "Q4/27"))
        self.assertTrue(all(a["left"] >= 0 for a in achse))


# ---------------------------------------------------------------- Oberfläche / Rechte

class OberflaecheTests(Basis):
    def _projekt_voll(self):
        p = self.projekt(kunde=self.kunde, kostenstelle="KONSTR")
        ph = services.phase_speichern(p, {"name": "Konstruktion", "start": START, "ende": HEUTE, "fortschritt": 80})
        ms = services.meilenstein_speichern(p, {"name": "Design-Freeze", "termin": HEUTE, "phase": ph})
        services.zuordnen(p, "BESTELLUNG", self.bestellung())
        services.zuordnen(p, "FERTIGUNGSAUFTRAG", self.fa_mit_zeit())
        b = services.buchen(p, kostenart="SONSTIGES", text="Reise Kunde", betrag=D("120"))
        return p, ph, ms, b

    def test_seiten(self):
        p, ph, ms, _b = self._projekt_voll()
        self.client.force_login(self.vertrieb)
        for url in [reverse("projekte:index"), reverse("projekte:index") + f"?status=alle&q=Sonder&kunde={self.kunde.pk}",
                    reverse("projekte:index") + "?status=GEPLANT&verantwortlich=1",
                    reverse("projekte:gantt"), reverse("projekte:gantt") + "?status=alle",
                    reverse("projekte:projekt_neu"), reverse("projekte:projekt", args=[p.pk]),
                    reverse("projekte:projekt_bearbeiten", args=[p.pk]), reverse("projekte:phase_neu", args=[p.pk]),
                    reverse("projekte:phase_bearbeiten", args=[p.pk, ph.pk]),
                    reverse("projekte:meilenstein_neu", args=[p.pk]),
                    reverse("projekte:meilenstein_bearbeiten", args=[p.pk, ms.pk]),
                    reverse("projekte:zuordnung_neu", args=[p.pk]), reverse("projekte:buchung_neu", args=[p.pk])]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.get(reverse("projekte:projekt", args=[p.pk]))
        for text in [p.nummer, "Design-Freeze", "gantt-balken", "Reise Kunde", "FA-PRJ-1", "Budget vs. Ist"]:
            self.assertContains(r, text)
        self.assertNotContains(r, "Abschließen")                                 # Vertrieb: kein Freigaberecht
        r = self.client.get(reverse("projekte:gantt"))
        self.assertContains(r, reverse("projekte:projekt", args=[p.pk]))
        self.assertNotContains(r, "left:12,")                                   # keine Komma-Dezimalen im CSS

    def test_workflow_per_formular(self):
        self.client.force_login(self.vertrieb)
        r = self.client.post(reverse("projekte:projekt_neu"), {
            "titel": "Formularprojekt", "start": START.isoformat(), "ende": ENDE.isoformat(),
            "budget_material": "1000", "budget_fremdleistung": "0", "budget_personal": "0", "budget_sonstiges": "0"})
        p = Projekt.objects.get(titel="Formularprojekt")
        self.assertRedirects(r, reverse("projekte:projekt", args=[p.pk]))
        r = self.client.post(reverse("projekte:projekt_neu"), {"titel": "Fehler", "start": ENDE.isoformat(),
                                                               "ende": START.isoformat()})
        self.assertContains(r, "Das Ende darf nicht vor dem Start liegen.")
        r = self.client.post(reverse("projekte:phase_neu", args=[p.pk]), {
            "name": "Montage", "start": START.isoformat(), "ende": (START + timedelta(5)).isoformat(),
            "fortschritt": "10"})
        self.assertRedirects(r, reverse("projekte:projekt", args=[p.pk]))
        r = self.client.post(reverse("projekte:phase_neu", args=[p.pk]), {
            "name": "Zu spät", "start": START.isoformat(), "ende": (ENDE + timedelta(5)).isoformat(),
            "fortschritt": "0"})
        self.assertContains(r, "Projektzeitraum")
        r = self.client.post(reverse("projekte:meilenstein_neu", args=[p.pk]), {"name": "Abnahme",
                                                                                "termin": HEUTE.isoformat()})
        ms = Meilenstein.objects.get(name="Abnahme")
        self.client.post(reverse("projekte:meilenstein_aktion", args=[p.pk, ms.pk, "erreicht"]))
        ms.refresh_from_db()
        self.assertEqual(ms.erreicht_am, HEUTE)
        b = self.bestellung()
        b.nummer = "BE-PRJ-1"
        b.save(update_fields=["nummer"])
        r = self.client.post(reverse("projekte:zuordnung_neu", args=[p.pk]), {"art": "BESTELLUNG",
                                                                              "nummer": "BE-GIBTSNICHT"})
        self.assertContains(r, "Keine Bestellung mit der Nummer")
        self.client.post(reverse("projekte:zuordnung_neu", args=[p.pk]), {"art": "BESTELLUNG", "nummer": "BE-PRJ-1"})
        self.assertTrue(Projektzuordnung.objects.filter(projekt=p, bestellung=b).exists())
        r = self.client.post(reverse("projekte:buchung_neu", args=[p.pk]), {"datum": HEUTE.isoformat(),
                                                                            "text": "Stunden", "stunden": "2"})
        self.assertEqual(Projektbuchung.objects.get(projekt=p).betrag, D("130.00"))   # 2 × 65 € Standard
        self.client.post(reverse("projekte:projekt_aktion", args=[p.pk, "starten"]))
        self.client.post(reverse("projekte:projekt_verschieben", args=[p.pk]), {"tage": "3"})
        p.refresh_from_db()
        self.assertEqual((p.status, p.start), (Projekt.Status.AKTIV, START + timedelta(3)))
        self.client.post(reverse("projekte:projekt_aktion", args=[p.pk, "abschliessen"]))      # kein Recht
        p.refresh_from_db()
        self.assertEqual(p.status, Projekt.Status.AKTIV)
        r = self.client.get(reverse("projekte:projekt_bearbeiten", args=[p.pk]))
        self.assertContains(r, "Budgetänderungen benötigen das Freigaberecht")
        self.client.force_login(self.leitung)
        self.client.post(reverse("projekte:projekt_aktion", args=[p.pk, "abschliessen"]))
        p.refresh_from_db()
        self.assertEqual(p.status, Projekt.Status.ABGESCHLOSSEN)
        r = self.client.get(reverse("projekte:phase_neu", args=[p.pk]))
        self.assertRedirects(r, reverse("projekte:projekt", args=[p.pk]))
        self.client.post(reverse("projekte:projekt_aktion", args=[p.pk, "gibtsnicht"]))
        self.assertEqual(self.client.get(reverse("projekte:projekt_verschieben", args=[p.pk])).status_code, 405)

    def test_storno_und_loesen_per_formular(self):
        p, _ph, _ms, b = self._projekt_voll()
        z = p.zuordnungen.get(art="BESTELLUNG")
        self.client.force_login(self.vertrieb)                              # ohne Löschrecht: wirkungslos
        self.assertEqual(self.client.post(reverse("projekte:buchung_storno", args=[p.pk, b.pk]),
                                          {"grund": "Irrtum"}).status_code, 403)
        self.client.force_login(self.leitung)
        self.client.post(reverse("projekte:buchung_storno", args=[p.pk, b.pk]), {"grund": "Irrtum"})
        self.assertEqual(Projektbuchung.objects.filter(storno_zu=b).count(), 1)
        self.client.post(reverse("projekte:zuordnung_loesen", args=[p.pk, z.pk]), {"grund": "falsch"})
        self.assertFalse(Projektzuordnung.objects.filter(pk=z.pk).exists())

    def test_rechte_navigation(self):
        p = self.projekt()
        self.client.force_login(self.gast)
        r = self.client.get(reverse("projekte:index"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, reverse("projekte:projekt_neu"))
        self.assertEqual(self.client.get(reverse("projekte:projekt_neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("projekte:projekt_aktion", args=[p.pk, "starten"])).status_code,
                         403)
        r = self.client.get(reverse("projekte:projekt", args=[p.pk]))
        self.assertNotContains(r, reverse("projekte:phase_neu", args=[p.pk]))
        self.client.force_login(self.buchhaltung)                           # nur lesen
        self.assertEqual(self.client.get(reverse("projekte:buchung_neu", args=[p.pk])).status_code, 403)
        U = get_user_model()
        ohne = U.objects.create_user("prj_ohne", "o@example.invalid", "geheim12345")
        self.client.force_login(ohne)
        self.assertEqual(self.client.get(reverse("projekte:index")).status_code, 403)
        self.assertNotContains(self.client.get("/"), reverse("projekte:index"))


# ---------------------------------------------------------------- REST-API

class ApiTests(Basis):
    def _api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_projekte_workflow(self):
        api, leitung = self._api(self.vertrieb), self._api(self.leitung)
        r = api.post("/api/v1/projekte/projekte/", {"titel": "API-Projekt", "kunde": self.kunde.pk,
                                                    "start": START.isoformat(), "ende": ENDE.isoformat(),
                                                    "budget_material": "2000"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        pk = d["id"]
        self.assertEqual((d["status"], d["kennzahlen"]["budget"], d["kunde_name"]), ("GEPLANT", "2000.00",
                                                                                     "Projektkunde AG"))
        self.assertEqual(api.post("/api/v1/projekte/projekte/", {"titel": "x", "start": ENDE.isoformat(),
                                                                 "ende": START.isoformat()},
                                  format="json").status_code, 400)
        self.assertEqual(api.put(f"/api/v1/projekte/projekte/{pk}/", {}, format="json").status_code, 405)
        self.assertEqual(api.patch(f"/api/v1/projekte/projekte/{pk}/", {"kostenstelle": "KONSTR"},
                                   format="json").json()["kostenstelle"], "KONSTR")
        # Phasen / Meilensteine
        r = api.post("/api/v1/projekte/phasen/", {"projekt": pk, "name": "Konstruktion", "start": START.isoformat(),
                                                  "ende": HEUTE.isoformat(), "fortschritt": 50}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        ph = r.json()["id"]
        self.assertEqual(api.post("/api/v1/projekte/phasen/", {"projekt": pk, "name": "Zu spät",
                                                               "start": START.isoformat(),
                                                               "ende": (ENDE + timedelta(9)).isoformat()},
                                  format="json").status_code, 400)
        self.assertEqual(api.patch(f"/api/v1/projekte/phasen/{ph}/", {"fortschritt": 80},
                                   format="json").json()["fortschritt"], 80)
        r = api.post("/api/v1/projekte/meilensteine/", {"projekt": pk, "name": "Freeze", "termin": HEUTE.isoformat(),
                                                        "phase": ph}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        ms = r.json()["id"]
        self.assertEqual(api.post(f"/api/v1/projekte/meilensteine/{ms}/erreicht/", {},
                                  format="json").json()["erreicht_am"], HEUTE.isoformat())
        self.assertEqual(api.post(f"/api/v1/projekte/meilensteine/{ms}/zuruecksetzen/", {}, format="json")
                         .status_code, 400)
        self.assertEqual(api.get("/api/v1/projekte/meilensteine/", {"projekt": pk, "offen": "nein"}).json()["count"], 1)
        # Zuordnung / Buchung
        b = self.bestellung("800")
        self.assertEqual(api.post("/api/v1/projekte/zuordnungen/", {"projekt": pk, "art": "BESTELLUNG",
                                                                    "beleg": 999999}, format="json").status_code, 400)
        r = api.post("/api/v1/projekte/zuordnungen/", {"projekt": pk, "art": "BESTELLUNG", "beleg": b.pk},
                     format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(api.post("/api/v1/projekte/zuordnungen/", {"projekt": pk, "art": "BESTELLUNG",
                                                                    "beleg": b.pk}, format="json").status_code, 409)
        r = api.post("/api/v1/projekte/buchungen/", {"projekt": pk, "text": "Stunden", "stunden": "2"},
                     format="json")
        self.assertEqual((r.status_code, r.json()["betrag"]), (201, "130.00"))
        buchung = r.json()["id"]
        self.assertEqual(api.post(f"/api/v1/projekte/buchungen/{buchung}/stornieren/", {"grund": "x"},
                                  format="json").status_code, 403)                 # Vertrieb: kein Löschrecht
        self.assertEqual(leitung.post(f"/api/v1/projekte/buchungen/{buchung}/stornieren/", {"grund": "Irrtum"},
                                      format="json").json()["betrag"], "-130.00")
        k = api.get(f"/api/v1/projekte/projekte/{pk}/kosten/").json()
        self.assertEqual((k["kennzahlen"]["obligo"], len(k["quellen"])), ("800.00", 1))
        # Status
        self.assertEqual(api.post(f"/api/v1/projekte/projekte/{pk}/status/", {"aktion": "starten"},
                                  format="json").json()["status"], "AKTIV")
        self.assertEqual(api.post(f"/api/v1/projekte/projekte/{pk}/status/", {"aktion": "abschliessen"},
                                  format="json").status_code, 403)
        self.assertEqual(api.post(f"/api/v1/projekte/projekte/{pk}/status/", {"aktion": "pausieren"},
                                  format="json").status_code, 409)               # Grund fehlt
        self.assertEqual(api.post(f"/api/v1/projekte/projekte/{pk}/verschieben/", {"tage": 2},
                                  format="json").json()["start"], (START + timedelta(2)).isoformat())
        self.assertEqual(leitung.post(f"/api/v1/projekte/projekte/{pk}/status/", {"aktion": "abschliessen"},
                                      format="json").json()["status"], "ABGESCHLOSSEN")
        self.assertEqual(api.patch(f"/api/v1/projekte/phasen/{ph}/", {"fortschritt": 90}, format="json")
                         .status_code, 409)
        prot = api.get(f"/api/v1/projekte/projekte/{pk}/protokoll/").json()
        self.assertGreaterEqual(len(prot), 8)
        # Projekte werden nie gelöscht (GoBD) – auch mit vollem Recht nur Abbruch/Archiv
        self.assertEqual(self._api(self.leitung).delete(f"/api/v1/projekte/projekte/{pk}/").status_code, 405)

    def test_liste_filter_rechte(self):
        p1 = self.projekt(titel="Alpha", kunde=self.kunde)
        self.projekt(titel="Beta")
        api = self._api(self.gast)
        d = api.get("/api/v1/projekte/projekte/").json()
        self.assertEqual(d["count"], 2)
        self.assertIn("kennzahlen", d["results"][0])
        self.assertEqual(api.get("/api/v1/projekte/projekte/", {"kunde": self.kunde.pk}).json()["count"], 1)
        self.assertEqual(api.get("/api/v1/projekte/projekte/", {"q": "Beta"}).json()["count"], 1)
        self.assertEqual(api.get("/api/v1/projekte/projekte/", {"status": "KAPUTT"}).status_code, 400)
        self.assertEqual(api.get("/api/v1/projekte/projekte/", {"sortierung": "-gibtsnicht"}).status_code, 400)
        self.assertEqual(api.post("/api/v1/projekte/projekte/", {"titel": "x"}, format="json").status_code, 403)
        ph = services.phase_speichern(p1, {"name": "P", "start": START, "ende": HEUTE})
        self.assertEqual(api.delete(f"/api/v1/projekte/phasen/{ph.pk}/").status_code, 403)
        self.assertEqual(self._api(self.leitung).delete(f"/api/v1/projekte/phasen/{ph.pk}/").status_code, 204)
        ohne = get_user_model().objects.create_user("prj_api_ohne", "x@example.invalid", "geheim12345")
        self.assertEqual(self._api(ohne).get("/api/v1/projekte/projekte/").status_code, 403)


# ---------------------------------------------------------------- Integration: Widget, Bericht, Suche, Demo

class IntegrationTests(Basis):
    def test_widget_bericht_suche(self):
        from apps.reporting import registry
        from apps.reporting.filter import bereinigen

        p = self.projekt(titel="Suchprojekt Biegezelle", kunde=self.kunde, budget_material=D("1000"),
                         budget_fremdleistung=D("0"), budget_personal=D("0"), budget_sonstiges=D("0"))
        services.zuordnen(p, "BESTELLUNG", self.bestellung("1200"))
        self.client.force_login(self.leitung)
        r = self.client.get(reverse("core:dashboard_widget", args=["projekte"]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "1 kritisch")
        self.assertContains(r, p.nummer)
        self.assertContains(self.client.get(reverse("core:suche") + "?q=Biegezelle"), p.nummer)
        b = registry.holen("projekte.budget")
        werte, fehler = bereinigen(b, {"von": START.isoformat(), "bis": ENDE.isoformat()})
        self.assertIsNone(fehler)
        zeile = b.ausfuehren(werte)["zeilen"][0]
        self.assertEqual((zeile["nummer"], zeile["obligo"], zeile["verbrauch"]), (p.nummer, D("1200.00"), 120))
        werte, _ = bereinigen(b, {"von": "2000-01-01", "bis": "2000-12-31"})
        self.assertEqual(b.ausfuehren(werte)["zeilen"], [])
        self.client.force_login(self.get_ohne())
        self.assertNotContains(self.client.get(reverse("core:suche") + "?q=Biegezelle"), p.nummer)

    def get_ohne(self):
        from apps.core.models import Rolle as R

        u = get_user_model().objects.create_user("prj_lager", "l@example.invalid", "geheim12345")
        R.objects.get(name="Lagerist").benutzer.add(u)
        return u

    def test_demodaten(self):
        call_command("erp_demodaten", verbosity=0)
        p = Projekt.objects.get(titel="Sondermaschine Biegezelle BZ-3")
        self.assertEqual((p.status, p.phasen.count(), p.meilensteine.count()), (Projekt.Status.AKTIV, 3, 3))
        self.assertTrue(Projekt.objects.filter(status=Projekt.Status.GEPLANT).exists())
        call_command("erp_demodaten", verbosity=0)                         # idempotent
        self.assertEqual(Projekt.objects.count(), 2)


# ---------------------------------------------------------------- Query-Budget

class QueryBudgetTests(Basis):
    URLS = ["/projekte/", "/projekte/?status=alle", "/projekte/gantt/", "/projekte/gantt/?status=alle",
            "/api/v1/projekte/projekte/", "/api/v1/projekte/phasen/", "/api/v1/projekte/meilensteine/",
            "/api/v1/projekte/zuordnungen/", "/api/v1/projekte/buchungen/"]

    def _messen(self):
        self.client.force_login(self.leitung)
        self.client.get("/projekte/")
        ergebnis = {}
        for url in self.URLS:
            with CaptureQueriesContext(connection) as q:
                r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            ergebnis[url] = len(q)
        return ergebnis

    def _daten(self, n, start):
        for i in range(start, start + n):
            p = self.projekt(titel=f"Projekt {i}", kunde=self.kunde if i % 2 else None)
            ph = services.phase_speichern(p, {"name": f"Phase {i}", "start": START, "ende": HEUTE, "fortschritt": 40})
            services.meilenstein_speichern(p, {"name": f"MS {i}", "termin": HEUTE - timedelta(1), "phase": ph})
            services.zuordnen(p, "BESTELLUNG", self.bestellung("500"))
            services.zuordnen(p, "EINGANGSRECHNUNG", self.rechnung("100"))
            services.zuordnen(p, "FERTIGUNGSAUFTRAG", self.fa_mit_zeit(nummer=f"FA-QB-{i}"))
            services.buchen(p, text="Std", stunden=D("1"))
            if i % 3 == 0:
                services.projekt_status(p, "starten", self.leitung)

    def test_konstant_bei_zwei_datenmengen(self):
        self._daten(2, 0)
        klein = self._messen()
        self._daten(20, 2)
        gross = self._messen()
        self.assertEqual(klein, gross)
        for url, n in gross.items():
            self.assertLessEqual(n, BUDGET_QUERIES_LISTE, url)
