"""Tests Lieferantenqualität (Feature 9): Bewertung/Klassen/Toleranzen, Abweichungs-Workflow, GoBD-Schutz,
automatische Abweichung bei QS-Sperre, verschärfte Prüfung, Bestellsperre, Festschreiben, Rechte, Oberfläche, API,
Query-Budget, Widget, PDF und Berichte."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import InternalError
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.einkauf import services as ek
from apps.einkauf.models import Bestellung, EinkaufFehler
from apps.einkauf.tests import bestellung_anlegen
from apps.lager.models import Lagerort
from apps.stammdaten.models import Geschaeftspartner
from apps.wareneingang import services as we_services
from apps.wareneingang.models import WEPosition

from . import bewertung, services
from .models import Abweichung, Lieferantenbewertung, Lieferantenstatus, QualitaetFehler, Qualitaetsprotokoll

S = Abweichung.Status
# Testzeitraum: Vormonat im laufenden Jahr (Nummernkreise erlauben keine Rückdatierung in Vorjahre).
# Er endet vor heute, damit die heute erkannte Auto-Abweichung aus der QS-Sperre nicht mitzählt.
HEUTE = timezone.localdate()
JANUAR = HEUTE.month == 1
VON = date(HEUTE.year, max(HEUTE.month - 1, 1), 1)
BIS = (VON + timedelta(days=32)).replace(day=1) - timedelta(days=1)
VORMONAT = (VON - timedelta(days=1)).replace(day=1)


def T(tag):
    """Tag im Testzeitraum."""
    return VON.replace(day=tag)


def iso(d):
    return d.isoformat()


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        U = get_user_model()
        cls.admin = U.objects.get(username="admin")
        cls.einkauf = U.objects.get(username="einkauf")
        cls.lager = U.objects.get(username="lager")
        cls.vertrieb = U.objects.get(username="vertrieb")
        cls.leitung = U.objects.get(username="leitung")
        cls.schmidt = Geschaeftspartner.objects.get(name="Stahlhandel Schmidt GmbH")
        cls.we_ort = Lagerort.objects.get(code="WE")

    def bestellung(self, *positionen, liefertermin=None, typ=Bestellung.Typ.BESTELLUNG, lieferant=None):
        b = bestellung_anlegen(lieferant or self.schmidt, list(positionen), typ=typ)
        if liefertermin:
            b.positionen.update(liefertermin=liefertermin)
        return ek.freigeben(b, self.einkauf)

    def wareneingang(self, b, *zeilen, datum=None, ls="LS-Q"):
        positionen = [dict(bestellposition=bp, **z) for bp, z in zip(b.positionen.order_by("position"), zeilen)]
        return we_services.buchen(b, positionen, lieferschein_nr=ls, lagerort=self.we_ort, datum=datum,
                                  benutzer=self.lager)

    def abweichung(self, **kw):
        kw.setdefault("lieferant", self.schmidt)
        kw.setdefault("titel", "Testabweichung")
        return services.abweichung_anlegen(benutzer=self.einkauf, **kw)

    def szenario_maerz(self):
        """Zwei Lieferpositionen im Testzeitraum: eine einwandfrei, eine verspätet/zu wenig/zu teuer/gesperrt."""
        if JANUAR:
            self.skipTest("Im Januar gibt es keinen Vormonat im laufenden Jahr (Nummernkreis-Rückdatierung).")
        b1 = self.bestellung(("R-1010", "100", "5.00"), liefertermin=T(10))
        self.wareneingang(b1, {"menge": "100", "chargennummer": "Q-1"}, datum=T(11), ls="LS-Q1")
        b2 = self.bestellung(("R-1020", "1000", "0.05"), liefertermin=T(1))
        we2 = self.wareneingang(b2, {"menge": "900", "lieferpreis": "0.07", "qs_pruefen": True},
                                datum=T(10), ls="LS-Q2")
        pos = we2.positionen.get()
        with self.captureOnCommitCallbacks(execute=True):
            we_services.qs_entscheiden(pos, WEPosition.QS.GESPERRT, bemerkung="Risse", benutzer=self.lager)
        return we2, pos


# ---------------------------------------------------------------- Bewertung

class BewertungTests(Basis):
    def test_kennzahlen_punkte_klasse_ppm(self):
        self.szenario_maerz()
        k = bewertung.berechnen(VON, BIS, [self.schmidt.pk])[self.schmidt.pk]
        self.assertEqual(k.lieferungen, 2)
        self.assertEqual((k.termintreue, k.mengentreue, k.qualitaet, k.preistreue),
                         (Decimal("50.0"),) * 4)
        self.assertEqual(k.ppm, 900_000)                      # 900 gesperrt / 1.000 geliefert
        self.assertEqual(k.verspaetet_tage, 9)
        self.assertEqual(k.abweichungen, 0)                   # Auto-Abweichung heute erkannt, außerhalb des Zeitraums
        self.assertEqual((k.punkte, k.klasse), (Decimal("50.0"), "C"))

    def test_abzug_fuer_abweichungen_im_zeitraum(self):
        self.szenario_maerz()
        self.abweichung(art=Abweichung.Art.TERMIN, schwere=Abweichung.Schwere.KRITISCH, erkannt_am=T(15))
        self.abweichung(art=Abweichung.Art.SONSTIGE, schwere=Abweichung.Schwere.GERING, erkannt_am=T(16))
        k = bewertung.berechnen(VON, BIS, [self.schmidt.pk])[self.schmidt.pk]
        self.assertEqual((k.abweichungen, k.abzug, k.punkte), (2, Decimal("5.0"), Decimal("45.0")))
        for i in range(5):  # Deckel: höchstens 20 Punkte Abzug
            self.abweichung(schwere=Abweichung.Schwere.KRITISCH, erkannt_am=T(20), titel=f"K{i}")
        k = bewertung.berechnen(VON, BIS, [self.schmidt.pk])[self.schmidt.pk]
        self.assertEqual(k.abzug, Decimal("20.0"))

    def test_stornierte_abweichung_zaehlt_nicht(self):
        self.szenario_maerz()
        a = self.abweichung(schwere=Abweichung.Schwere.KRITISCH, erkannt_am=T(15))
        services.stornieren(a, self.einkauf, grund="Fehlerfassung")
        self.assertEqual(bewertung.berechnen(VON, BIS, [self.schmidt.pk])[self.schmidt.pk].abzug, Decimal("0.0"))

    @override_settings(ERP_LQ_GEWICHTE={"termin": 0, "menge": 0, "qualitaet": 100, "preis": 0},
                       ERP_LQ_TERMIN_SPAET_TAGE=10, ERP_LQ_MENGE_TOLERANZ_PROZENT=10)
    def test_gewichte_und_toleranzen_einstellbar(self):
        self.szenario_maerz()
        k = bewertung.berechnen(VON, BIS, [self.schmidt.pk])[self.schmidt.pk]
        self.assertEqual((k.termintreue, k.mengentreue), (Decimal("100.0"), Decimal("100.0")))
        self.assertEqual(k.punkte, Decimal("50.0"))           # nur die Qualitätsquote zählt

    def test_klassengrenzen(self):
        self.assertEqual(bewertung.klasse_fuer(Decimal("90"), 1), "A")
        self.assertEqual(bewertung.klasse_fuer(Decimal("89.9"), 1), "B")
        self.assertEqual(bewertung.klasse_fuer(Decimal("75"), 1), "B")
        self.assertEqual(bewertung.klasse_fuer(Decimal("74.9"), 1), "C")
        self.assertEqual(bewertung.klasse_fuer(None, 0), "-")
        with override_settings(ERP_LQ_KLASSE_A=95):
            self.assertEqual(bewertung.klasse_fuer(Decimal("94"), 1), "B")

    def test_zeitraum_und_verlauf(self):
        self.szenario_maerz()
        with self.assertRaises(QualitaetFehler):
            bewertung.berechnen(BIS, VON)
        verlauf = bewertung.verlauf(self.schmidt, bis=BIS, monate=2)
        self.assertEqual([m for m, _ in verlauf], [VORMONAT, VON])
        self.assertIsNone(verlauf[0][1])
        self.assertEqual(verlauf[1][1].lieferungen, 2)
        self.assertEqual(bewertung.standard_zeitraum(date(2026, 12, 2)), (date(2025, 12, 3), date(2026, 12, 2)))
        self.assertEqual(bewertung.standard_zeitraum(date(2028, 2, 29))[0], date(2027, 3, 1))

    def test_scorecard_klassenfilter_und_inaktive(self):
        self.szenario_maerz()
        self.assertEqual([z.lieferant_id for z in bewertung.scorecard(VON, BIS, klasse="C")], [self.schmidt.pk])
        self.assertEqual(bewertung.scorecard(VON, BIS, klasse="A"), [])
        alle = bewertung.scorecard(VON, BIS, nur_aktive=False)
        self.assertEqual(len(alle), Geschaeftspartner.objects.filter(ist_lieferant=True).count())
        self.assertIsNone(alle[-1].punkte)                    # Unbewertete stehen am Ende

    def test_berechnung_mit_konstanter_abfragezahl(self):
        with CaptureQueriesContext(connection) as q:
            bewertung.scorecard(VON, BIS)
        self.assertLessEqual(len(q), 4)


# ---------------------------------------------------------------- Festschreiben

class FestschreibenTests(Basis):
    def test_festschreiben_snapshot_c_lieferant_bedingt(self):
        self.szenario_maerz()
        angelegt, uebersprungen = bewertung.festschreiben(VON, BIS, benutzer=self.leitung, bemerkung="Q1-Gespräch")
        self.assertEqual((len(angelegt), uebersprungen), (1, []))
        b = angelegt[0]
        self.assertEqual((b.lieferant_id, b.klasse, b.punkte), (self.schmidt.pk, "C", Decimal("50.0")))
        self.assertEqual(b.details["gewichte"]["qualitaet"], 40.0)
        self.assertEqual(b.details["termin_basis"], 2)
        ls = Lieferantenstatus.objects.get(lieferant=self.schmidt)
        self.assertEqual((ls.status, ls.verschaerfte_pruefung), (Lieferantenstatus.Status.BEDINGT, True))
        self.assertTrue(Qualitaetsprotokoll.objects.filter(lieferant=self.schmidt,
                                                           aktion=Qualitaetsprotokoll.Aktion.BEWERTUNG).exists())
        angelegt, uebersprungen = bewertung.festschreiben(VON, BIS)
        self.assertEqual((angelegt, len(uebersprungen)), ([], 1))   # je Lieferant und Zeitraum nur einmal

    @override_settings(ERP_LQ_C_VERSCHAERFT=False)
    def test_c_ohne_automatik(self):
        self.szenario_maerz()
        bewertung.festschreiben(VON, BIS)
        self.assertFalse(Lieferantenstatus.objects.filter(lieferant=self.schmidt).exists())

    def test_gesperrt_bleibt_gesperrt_und_zukunft_verboten(self):
        self.szenario_maerz()
        services.lieferantenstatus_setzen(self.schmidt, Lieferantenstatus.Status.GESPERRT, grund="Audit")
        bewertung.festschreiben(VON, BIS)
        self.assertEqual(Lieferantenstatus.objects.get(lieferant=self.schmidt).status, Lieferantenstatus.Status.GESPERRT)
        with self.assertRaises(QualitaetFehler):
            bewertung.festschreiben(VON, timezone.localdate() + timedelta(days=1))


# ---------------------------------------------------------------- GoBD

class GoBDTests(Basis):
    def test_snapshot_und_protokoll_unveraenderlich(self):
        self.szenario_maerz()
        b = bewertung.festschreiben(VON, BIS)[0][0]
        with self.assertRaises(QualitaetFehler):
            b.save()
        with self.assertRaises(QualitaetFehler):
            b.delete()
        for tabelle, pk in (("qualitaet_lieferantenbewertung", b.pk),
                            ("qualitaet_qualitaetsprotokoll", Qualitaetsprotokoll.objects.first().pk)):
            for sql in (f"UPDATE {tabelle} SET id = id WHERE id = %s", f"DELETE FROM {tabelle} WHERE id = %s"):
                with self.subTest(sql=sql), self.assertRaises(InternalError), transaction.atomic():
                    with connection.cursor() as cur:
                        cur.execute(sql, [pk])

    def test_abweichung_nicht_loeschbar_abgeschlossen_schreibgeschuetzt(self):
        a = self.abweichung(schwere=Abweichung.Schwere.GERING)
        with self.assertRaises(QualitaetFehler):
            a.delete()
        services.abschliessen(a, self.einkauf)
        a.refresh_from_db()
        a.titel = "geändert"
        with self.assertRaises(QualitaetFehler):
            a.save()
        with self.assertRaises(QualitaetFehler):
            services.abweichung_bearbeiten(a, {"titel": "x"}, self.einkauf)


# ---------------------------------------------------------------- Workflow

class WorkflowTests(Basis):
    def test_8d_ablauf_mit_pflichtfeldern(self):
        a = self.abweichung(schwere=Abweichung.Schwere.KRITISCH)
        self.assertTrue(a.nummer.startswith("QA-"))
        self.assertEqual(services.abschluss_fehlend(a),
                         ["Ursache (D4)", "Korrekturmaßnahme (D5/D6)", "Wirksamkeitsprüfung (D8)"])
        services.melden(a, self.einkauf)
        a.refresh_from_db()
        self.assertEqual((a.status, a.frist_antwort), (S.GEMELDET, timezone.localdate() + timedelta(days=14)))
        with self.assertRaises(QualitaetFehler):
            services.melden(a, self.einkauf)
        with self.assertRaisesMessage(QualitaetFehler, "Ursache (D4)"):
            services.massnahmen(a, self.einkauf)
        services.abweichung_bearbeiten(a, {"ursache": "Werkzeugverschleiß", "korrekturmassnahme": "Werkzeug getauscht"},
                                       self.einkauf)
        services.massnahmen(a, self.einkauf)
        with self.assertRaisesMessage(QualitaetFehler, "Wirksamkeitsprüfung (D8)"):
            services.abschliessen(a, self.einkauf)
        services.abweichung_bearbeiten(a, {"wirksamkeit": "3 Lieferungen ohne Befund"}, self.einkauf)
        services.abschliessen(a, self.leitung)
        a.refresh_from_db()
        self.assertEqual((a.status, a.abgeschlossen_von), (S.ABGESCHLOSSEN, self.leitung))
        with self.assertRaises(QualitaetFehler):
            services.wiedereroeffnen(a, self.leitung)
        services.wiedereroeffnen(a, self.leitung, grund="Fehler erneut aufgetreten")
        a.refresh_from_db()
        self.assertEqual((a.status, a.abgeschlossen_am), (S.MASSNAHMEN, None))
        services.stornieren(a, self.leitung, grund="Doppelt erfasst")
        a.refresh_from_db()
        self.assertEqual(a.status, S.STORNIERT)
        with self.assertRaises(QualitaetFehler):
            services.abschliessen(a, self.leitung)
        aktionen = list(a.protokoll.values_list("aktion", flat=True))
        self.assertEqual(aktionen.count(Qualitaetsprotokoll.Aktion.STATUS), 5)
        geaendert = a.protokoll.filter(aktion=Qualitaetsprotokoll.Aktion.GEAENDERT).order_by("pk").first()
        self.assertEqual(geaendert.vorher, {"ursache": "", "korrekturmassnahme": ""})
        self.assertEqual(geaendert.nachher["ursache"], "Werkzeugverschleiß")

    def test_gering_ohne_pflichtfelder_und_storno_braucht_grund(self):
        a = self.abweichung(schwere=Abweichung.Schwere.GERING)
        self.assertEqual(services.abschluss_fehlend(a), [])
        with self.assertRaises(QualitaetFehler):
            services.stornieren(a, self.einkauf)
        services.abschliessen(a, self.einkauf)

    def test_ableitung_aus_wareneingang_und_plausibilitaet(self):
        we, pos = self.szenario_maerz()
        a = self.abweichung(lieferant=None, we_position=pos, art=Abweichung.Art.VERPACKUNG)
        self.assertEqual((a.lieferant, a.wareneingang, a.bestellung, a.artikel),
                         (self.schmidt, we, we.bestellung, pos.artikel))
        anderer = Geschaeftspartner.objects.filter(ist_lieferant=True).exclude(pk=self.schmidt.pk).first()
        with self.assertRaisesMessage(QualitaetFehler, "passt nicht"):
            self.abweichung(lieferant=anderer, wareneingang=we)
        kunde = Geschaeftspartner.objects.filter(ist_lieferant=False).first()
        with self.assertRaises(QualitaetFehler):
            self.abweichung(lieferant=kunde)
        with self.assertRaises(QualitaetFehler):
            services.abweichung_bearbeiten(a, {"nummer": "X"}, self.einkauf)

    def test_lieferantenstatus_begruendung_und_protokoll(self):
        with self.assertRaises(QualitaetFehler):
            services.lieferantenstatus_setzen(self.schmidt, Lieferantenstatus.Status.GESPERRT)
        services.lieferantenstatus_setzen(self.schmidt, Lieferantenstatus.Status.GESPERRT, grund="Audit", benutzer=self.leitung)
        self.assertTrue(services.ist_gesperrt(self.schmidt.pk))
        p = Qualitaetsprotokoll.objects.filter(aktion=Qualitaetsprotokoll.Aktion.LIEFERANTENSTATUS).latest("pk")
        self.assertEqual((p.vorher["status"], p.nachher["status"]), ("FREIGEGEBEN", "GESPERRT"))


# ---------------------------------------------------------------- Integration Wareneingang / Einkauf

class IntegrationTests(Basis):
    def test_qs_sperre_legt_abweichung_an_einmalig(self):
        we, pos = self.szenario_maerz()
        a = Abweichung.objects.get(we_position=pos)
        self.assertTrue(a.automatisch)
        self.assertEqual((a.art, a.schwere, a.menge_betroffen, a.lieferant), (
            Abweichung.Art.QUALITAET, Abweichung.Schwere.MITTEL, Decimal("900.000"), self.schmidt))
        self.assertIn("Risse", a.titel)
        b = self.bestellung(("R-1020", "10", None))
        p2 = self.wareneingang(b, {"menge": "10", "qs_pruefen": True}).positionen.get()
        self.abweichung(lieferant=None, we_position=p2)     # bereits manuell erfasst → keine zweite
        with self.captureOnCommitCallbacks(execute=True):
            we_services.qs_entscheiden(p2, WEPosition.QS.GESPERRT, bemerkung="Maß", benutzer=self.lager)
        self.assertEqual(Abweichung.objects.filter(we_position=p2).count(), 1)

    @override_settings(ERP_LQ_AUTO_ABWEICHUNG=False)
    def test_qs_sperre_ohne_automatik(self):
        we, pos = self.szenario_maerz()
        self.assertFalse(Abweichung.objects.filter(we_position=pos).exists())

    def test_verschaerfte_pruefung_im_wareneingang(self):
        b = self.bestellung(("R-1020", "10", None))
        self.assertEqual(self.wareneingang(b, {"menge": "5"}).positionen.get().qs_status, WEPosition.QS.FREIGEGEBEN)
        services.lieferantenstatus_setzen(self.schmidt, Lieferantenstatus.Status.BEDINGT, verschaerfte_pruefung=True,
                                          grund="Beobachtung")
        pos = self.wareneingang(b, {"menge": "5"}, ls="LS-2").positionen.get()
        self.assertEqual((pos.qs_erforderlich, pos.qs_status), (True, WEPosition.QS.OFFEN))

    def test_bestellsperre_nur_fuer_bestellungen(self):
        services.lieferantenstatus_setzen(self.schmidt, Lieferantenstatus.Status.GESPERRT, grund="Audit")
        with self.assertRaisesMessage(EinkaufFehler, "gesperrt"):
            self.bestellung(("R-1020", "10", None))
        anfrage = self.bestellung(("R-1020", "10", None), typ=Bestellung.Typ.ANFRAGE)
        self.assertEqual(anfrage.status, Bestellung.Status.ANGEFRAGT)
        services.lieferantenstatus_setzen(self.schmidt, Lieferantenstatus.Status.BEDINGT, grund="Beobachtung")
        self.assertEqual(self.bestellung(("R-1020", "10", None)).status, Bestellung.Status.BESTELLT)


# ---------------------------------------------------------------- Oberfläche und Rechte

class OberflaecheTests(Basis):
    def test_seiten_einkauf(self):
        we, pos = self.szenario_maerz()
        a = Abweichung.objects.get(we_position=pos)
        bewertung.festschreiben(VON, BIS)
        self.client.force_login(self.einkauf)
        for url in [reverse("qualitaet:index"), reverse("qualitaet:index") + f"?von={VON}&bis={BIS}&klasse=C",
                    reverse("qualitaet:lieferant", args=[self.schmidt.pk]), reverse("qualitaet:abweichungen"),
                    reverse("qualitaet:abweichungen") + "?status=OFFEN&ueberfaellig=1&q=QA",
                    reverse("qualitaet:abweichung", args=[a.pk]), reverse("qualitaet:abweichung_bearbeiten", args=[a.pk]),
                    reverse("qualitaet:abweichung_neu") + f"?position={pos.pk}", reverse("qualitaet:bewertungen"),
                    reverse("wareneingang:detail", args=[we.pk]), reverse("einkauf:detail", args=[we.bestellung_id])]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.get(reverse("qualitaet:index") + f"?von={VON}&bis={BIS}")
        self.assertContains(r, "Stahlhandel Schmidt")
        self.assertContains(self.client.get(reverse("wareneingang:detail", args=[we.pk])), a.nummer)
        r = self.client.get(reverse("qualitaet:abweichung_pdf", args=[a.pk]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_erfassen_und_workflow_per_formular(self):
        we, pos = self.szenario_maerz()
        self.client.force_login(self.lager)                   # Lager darf erfassen, aber nicht abschließen
        r = self.client.post(reverse("qualitaet:abweichung_neu") + f"?wareneingang={we.pk}", {
            "wareneingang": we.pk, "art": "DOKUMENTE", "schwere": "GERING", "titel": "Zeugnis fehlt",
            "forderung": "KEINE", "erkannt_am": iso(T(12)), "kosten": "0", "gutschrift": "0"})
        a = Abweichung.objects.get(titel="Zeugnis fehlt")
        self.assertRedirects(r, reverse("qualitaet:abweichung", args=[a.pk]))
        self.assertEqual((a.lieferant, a.wareneingang), (self.schmidt, we))
        self.client.post(reverse("qualitaet:abweichung_aktion", args=[a.pk, "abschliessen"]))
        a.refresh_from_db()
        self.assertEqual(a.status, S.OFFEN)
        self.assertEqual(self.client.get(reverse("qualitaet:abweichung_bearbeiten", args=[a.pk])).status_code, 403)
        self.client.force_login(self.einkauf)
        for aktion in ("melden", "abschliessen"):
            self.client.post(reverse("qualitaet:abweichung_aktion", args=[a.pk, aktion]))
        a.refresh_from_db()
        self.assertEqual(a.status, S.ABGESCHLOSSEN)
        self.assertEqual(self.client.get(reverse("qualitaet:abweichung_aktion", args=[a.pk, "melden"])).status_code, 405)

    def test_statuspflege_und_festschreiben_per_formular(self):
        self.szenario_maerz()
        self.client.force_login(self.einkauf)
        self.client.post(reverse("qualitaet:lieferant_status", args=[self.schmidt.pk]),
                         {"status": "GESPERRT", "grund": "Audit nicht bestanden"})
        self.assertTrue(services.ist_gesperrt(self.schmidt.pk))
        r = self.client.post(reverse("qualitaet:festschreiben"), {"von": iso(VON), "bis": iso(BIS)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Lieferantenbewertung.objects.filter(lieferant=self.schmidt, von=VON).count(), 1)
        self.client.force_login(self.lager)
        self.assertEqual(self.client.post(reverse("qualitaet:festschreiben"),
                                          {"von": iso(VON), "bis": iso(BIS)}).status_code, 403)

    def test_rechte_navigation(self):
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.get(reverse("qualitaet:index")).status_code, 403)
        self.client.force_login(self.lager)
        r = self.client.get(reverse("qualitaet:index"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, reverse("qualitaet:festschreiben"))

    def test_freigaben_suche_widget_berichte(self):
        a = self.abweichung(schwere=Abweichung.Schwere.GERING, ursache="x")
        services.massnahmen(a, self.einkauf)
        self.client.force_login(self.einkauf)
        self.assertContains(self.client.get(reverse("core:freigaben")), a.nummer)
        self.assertContains(self.client.get(reverse("core:suche") + f"?q={a.nummer}"), a.nummer)
        r = self.client.get(reverse("core:dashboard_widget", args=["lieferantenqualitaet"]))
        self.assertContains(r, a.nummer)
        self.client.force_login(self.vertrieb)
        self.assertNotContains(self.client.get(reverse("core:suche") + f"?q={a.nummer}"), "Abweichungen (Lieferantenqualität)")

    def test_berichte(self):
        from apps.reporting import registry
        from apps.reporting.filter import bereinigen

        self.szenario_maerz()
        self.abweichung(schwere=Abweichung.Schwere.KRITISCH, erkannt_am=T(15), kosten=Decimal("120"))
        for code in ("qualitaet.scorecard", "qualitaet.abweichungen"):
            b = registry.holen(code)
            werte, fehler = bereinigen(b, {"von": iso(VON), "bis": iso(BIS)})
            self.assertIsNone(fehler)
            zeilen = b.ausfuehren(werte)["zeilen"]
            self.assertTrue(zeilen, code)
        self.assertEqual(zeilen[0]["kosten"], Decimal("120.00"))


# ---------------------------------------------------------------- REST-API

class ApiTests(Basis):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.einkauf)

    def test_abweichung_anlegen_workflow_und_fehler(self):
        we, pos = self.szenario_maerz()
        r = self.api.post("/api/v1/qualitaet/abweichungen/", {"we_position": pos.pk, "titel": "API", "schwere": "MITTEL",
                                                               "art": "VERPACKUNG"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        self.assertEqual(r.json()["lieferant"], self.schmidt.pk)
        self.assertEqual(self.api.post(f"/api/v1/qualitaet/abweichungen/{pk}/abschliessen/").status_code, 409)
        r = self.api.patch(f"/api/v1/qualitaet/abweichungen/{pk}/", {"ursache": "U", "korrekturmassnahme": "K"},
                           format="json")
        self.assertEqual(r.json()["abschluss_fehlend"], [])
        self.assertEqual(self.api.post(f"/api/v1/qualitaet/abweichungen/{pk}/melden/", {"frist_antwort": "2026-01-15"},
                                       format="json").json()["frist_antwort"], "2026-01-15")
        self.assertEqual(self.api.post(f"/api/v1/qualitaet/abweichungen/{pk}/abschliessen/").json()["status"],
                         "ABGESCHLOSSEN")
        self.assertEqual(self.api.post(f"/api/v1/qualitaet/abweichungen/{pk}/wiedereroeffnen/", {},
                                       format="json").status_code, 400)
        self.assertEqual(self.api.delete(f"/api/v1/qualitaet/abweichungen/{pk}/").status_code, 405)
        self.assertEqual(self.api.post("/api/v1/qualitaet/abweichungen/", {"titel": "ohne Lieferant"},
                                       format="json").status_code, 409)

    def test_listen_filter_und_400(self):
        self.szenario_maerz()
        d = self.api.get("/api/v1/qualitaet/abweichungen/", {"offen": "ja", "lieferant": self.schmidt.pk}).json()
        self.assertEqual(d["count"], 1)
        for url, params in [("abweichungen", {"status": "KAPUTT"}), ("abweichungen", {"erkannt_von": "gestern"}),
                            ("abweichungen", {"sortierung": "titel"}), ("lieferantenbewertungen", {"klasse": "Z"}),
                            ("lieferantenkennzahlen", {"von": "2025-02-30"}), ("lieferantenkennzahlen", {"klasse": "D"}),
                            ("lieferantenkennzahlen", {"von": "2025-04-01", "bis": "2025-03-01"}),
                            ("lieferantenkennzahlen", {"sortierung": "name"}), ("lieferantenstatus", {"status": "X"})]:
            with self.subTest(url=url, params=params):
                self.assertEqual(self.api.get(f"/api/v1/qualitaet/{url}/", params).status_code, 400)
        d = self.api.get("/api/v1/qualitaet/lieferantenkennzahlen/",
                         {"von": iso(VON), "bis": iso(BIS), "sortierung": "-punkte"}).json()
        self.assertEqual(d["count"], 1)
        z = d["results"][0]
        self.assertEqual((z["lieferant_id"], z["klasse"], z["punkte"], z["ppm"]), (self.schmidt.pk, "C", "50.0", 900000))

    def test_festschreiben_status_und_rechte(self):
        self.szenario_maerz()
        r = self.api.post("/api/v1/qualitaet/lieferantenbewertungen/festschreiben/",
                          {"von": iso(VON), "bis": iso(BIS)}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(r.json()["angelegt"]), 1)
        self.assertEqual(self.api.get("/api/v1/qualitaet/lieferantenbewertungen/", {"klasse": "C"}).json()["count"], 1)
        r = self.api.post("/api/v1/qualitaet/lieferantenstatus/", {"lieferant": self.schmidt.pk, "status": "GESPERRT"},
                          format="json")
        self.assertEqual(r.status_code, 409)                   # Begründung fehlt
        r = self.api.post("/api/v1/qualitaet/lieferantenstatus/", {"lieferant": self.schmidt.pk, "status": "GESPERRT",
                                                                   "grund": "Audit"}, format="json")
        self.assertEqual((r.status_code, r.json()["status"]), (201, "GESPERRT"))
        lager = APIClient()
        lager.force_authenticate(self.lager)
        self.assertEqual(lager.post("/api/v1/qualitaet/abweichungen/", {"lieferant": self.schmidt.pk, "titel": "L"},
                                    format="json").status_code, 201)
        self.assertEqual(lager.post("/api/v1/qualitaet/lieferantenbewertungen/festschreiben/",
                                    {"von": iso(VON), "bis": iso(BIS)}, format="json").status_code, 403)
        vertrieb = APIClient()
        vertrieb.force_authenticate(self.vertrieb)
        self.assertEqual(vertrieb.get("/api/v1/qualitaet/abweichungen/").status_code, 403)


# ---------------------------------------------------------------- Query-Budget

class QueryBudgetTests(Basis):
    URLS = ["/qualitaet/", "/qualitaet/abweichungen/", "/qualitaet/bewertungen/", "/api/v1/qualitaet/abweichungen/",
            "/api/v1/qualitaet/lieferantenkennzahlen/", "/api/v1/qualitaet/lieferantenbewertungen/",
            "/api/v1/qualitaet/lieferantenstatus/"]

    def _messen(self):
        self.client.force_login(self.einkauf)
        self.client.get("/qualitaet/")  # Sitzung/Cache aufwärmen
        ergebnis = {}
        for url in self.URLS:
            with CaptureQueriesContext(connection) as q:
                r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            ergebnis[url] = len(q)
        return ergebnis

    def test_konstant_bei_zwei_datenmengen(self):
        lieferanten = list(Geschaeftspartner.objects.filter(ist_lieferant=True))
        heute = timezone.localdate()
        for l in lieferanten[:2]:
            self.abweichung(lieferant=l, erkannt_am=heute - timedelta(days=3))
            services.lieferantenstatus_setzen(l, Lieferantenstatus.Status.BEDINGT, grund="B")
        bewertung.festschreiben(heute - timedelta(days=30), heute)
        klein = self._messen()
        for i in range(30):
            l = lieferanten[i % len(lieferanten)]
            self.abweichung(lieferant=l, erkannt_am=heute - timedelta(days=i % 20), titel=f"Last {i}",
                            schwere=[Abweichung.Schwere.GERING, Abweichung.Schwere.MITTEL][i % 2])
            services.lieferantenstatus_setzen(l, Lieferantenstatus.Status.BEDINGT, grund=f"B{i}")
        bewertung.festschreiben(heute - timedelta(days=60), heute)
        gross = self._messen()
        self.assertEqual(klein, gross)
        for url, n in gross.items():
            self.assertLessEqual(n, BUDGET_QUERIES_LISTE, url)
