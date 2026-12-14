"""Tests Stücklistenrevisionen & Änderungswesen (P5 E7): Revisionsauswahl nach Datum und Charge, Freigabe-Workflow
(Beantragen, Zurückweisen, Ablehnen, Zurückziehen, Vier-Augen-Prinzip), Fertigungsaufträge (Entwürfe werden
umgestellt, laufende nie), Revisionsvergleich, GoBD-Trigger und Revisionsschutz, Rechte-Trennung Beantragen/Freigeben,
REST-API, Oberfläche, PDF, Demodaten und Query-Budget.
Schnelles Setup ohne Demodaten: Grunddaten, ein Erzeugnis mit Stückliste und Arbeitsplan (V1, ohne Änderungswesen)."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.core.permissions import hat_recht
from apps.produktion import services as PS
from apps.produktion.models import Fertigungsauftrag
from apps.stammdaten.models import (
    Arbeitsgang, Arbeitsplan, Artikel, Einheit, Revisionsstatus, Steuersatz, Stueckliste, StuecklistenPosition,
    charge_erreicht, gueltige_revision,
)

from . import pdf
from . import services as S
from .models import Aenderungsantrag, AenderungsProtokoll, ECOFehler

D = Decimal
AS = Aenderungsantrag.Status
RS = Revisionsstatus
Aktion = AenderungsProtokoll.Aktion
B = "/api/v1/aenderungswesen/"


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

        cls.av = benutzer("eco_av", "Arbeitsvorbereitung")
        cls.prod = benutzer("eco_prod", "Produktion")
        cls.fl = benutzer("eco_fl", "Fertigungsleitung")
        cls.leitung = benutzer("eco_leitung", "Leitung")
        cls.leser = benutzer("eco_leser", "Nur Lesen")
        cls.gast = benutzer("eco_gast")
        cls.admin = U.objects.create_superuser("eco_admin", password="x")
        cls.stk = Einheit.objects.get(code="Stk")
        cls.ust = Steuersatz.objects.get(code="UST19")
        cls.erz = cls.artikel("ECO-F1", "Getriebe", Artikel.Art.FERTIGARTIKEL)
        cls.r1 = cls.artikel("ECO-R1", "Schraube M6")
        cls.r2 = cls.artikel("ECO-R2", "Scheibe")
        cls.r3 = cls.artikel("ECO-R3", "Sicherungsring")
        cls.stl1 = Stueckliste.objects.create(artikel=cls.erz, version=1, bezeichnung="Grundausführung")
        StuecklistenPosition.objects.create(stueckliste=cls.stl1, position=10, komponente=cls.r1, menge=D("2"))
        StuecklistenPosition.objects.create(stueckliste=cls.stl1, position=20, komponente=cls.r2, menge=D("1"))
        cls.ap1 = Arbeitsplan.objects.create(artikel=cls.erz, version=1, bezeichnung="Montage")
        Arbeitsgang.objects.create(arbeitsplan=cls.ap1, position=10, bezeichnung="Montieren", ruestzeit_min=D("10"),
                                   stueckzeit_min=D("5"))
        cls.heute = timezone.localdate()

    @classmethod
    def artikel(cls, nummer, bezeichnung, art=Artikel.Art.ROHSTOFF):
        return Artikel.objects.create(artikelnummer=nummer, bezeichnung=bezeichnung, art=art, einheit=cls.stk,
                                      steuersatz=cls.ust)

    def antrag(self, artikel=None, benutzer=None, **kw):
        return S.antrag_anlegen(artikel or self.erz, kw.pop("titel", "Schraube verstärkt"),
                                benutzer=benutzer or self.av, **kw)

    def r1_menge(self, a, menge="3"):
        pos = a.stueckliste_neu.positionen.get(komponente=self.r1)
        return S.position_speichern(a, komponente=self.r1, menge=menge, pos_id=pos.pk, benutzer=self.av)

    def freigegeben(self, menge="3", **kw):
        a = self.antrag(**kw)
        self.r1_menge(a, menge)
        S.beantragen(a, benutzer=self.av)
        a, _ = S.freigeben(a, benutzer=self.fl)
        return a

    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()


class RevisionsauswahlTests(Basis):
    def test_gueltig_ab_datum_und_entwurf_ignoriert(self):
        a = self.antrag(gueltig_ab=self.heute + timedelta(days=10))
        self.r1_menge(a)
        weit = self.heute + timedelta(days=400)
        # Entwurf wird nie verwendet
        self.assertEqual(gueltige_revision(self.erz.stuecklisten.all(), weit), self.stl1)
        S.beantragen(a, benutzer=self.av)
        self.assertEqual(gueltige_revision(self.erz.stuecklisten.all(), weit), self.stl1)
        a, _ = S.freigeben(a, benutzer=self.fl)
        neu = a.stueckliste_neu
        self.assertEqual(gueltige_revision(self.erz.stuecklisten.all()), self.stl1)
        self.assertEqual(gueltige_revision(self.erz.stuecklisten.all(), self.heute + timedelta(days=9)), self.stl1)
        self.assertEqual(gueltige_revision(self.erz.stuecklisten.all(), self.heute + timedelta(days=10)), neu)
        self.assertEqual(PS.gueltige_stueckliste(self.erz, weit), neu)

    def test_gueltig_ab_charge(self):
        v2 = self.freigegeben().stueckliste_neu
        a = self.antrag(titel="Ab Charge", gueltig_ab_charge="CH-10")
        self.r1_menge(a, "4")
        S.beantragen(a, benutzer=self.av)
        v3 = S.freigeben(a, benutzer=self.fl)[0].stueckliste_neu
        qs = self.erz.stuecklisten.all()
        self.assertEqual(gueltige_revision(qs), v2)                       # ohne Charge: keine Chargenbedingung
        self.assertEqual(gueltige_revision(qs, charge="CH-9"), v2)
        self.assertEqual(gueltige_revision(qs, charge="CH-10"), v3)
        self.assertEqual(gueltige_revision(qs, charge="CH-100"), v3)      # natürliche Sortierung
        self.assertTrue(charge_erreicht("CH-2026-00010", "CH-2026-00009"))
        self.assertFalse(charge_erreicht("", "CH-1"))
        self.assertTrue(charge_erreicht("", ""))

    def test_fertigungsauftrag_verwendet_gueltige_revision(self):
        a = self.antrag(arbeitsplan=True, gueltig_ab=self.heute + timedelta(days=10), gueltig_ab_charge="L-5")
        self.r1_menge(a)
        ag = a.arbeitsplan_neu.arbeitsgaenge.get()
        S.arbeitsgang_speichern(a, ag_id=ag.pk, bezeichnung="Montieren", ruestzeit_min=10, stueckzeit_min=4,
                                benutzer=self.av)
        S.beantragen(a, benutzer=self.av)
        a, _ = S.freigeben(a, benutzer=self.fl)
        spaeter = self.heute + timedelta(days=12)
        faelle = ((self.heute, "L-5", self.stl1, self.ap1),                # Datum noch nicht erreicht
                  (spaeter, "L-4", self.stl1, self.ap1),                    # Charge noch nicht erreicht
                  (spaeter, "", self.stl1, self.ap1),                       # ohne Charge
                  (spaeter, "L-5", a.stueckliste_neu, a.arbeitsplan_neu),
                  (spaeter, "L-12", a.stueckliste_neu, a.arbeitsplan_neu))
        for start, charge, stl, ap in faelle:
            with self.subTest(start=start, charge=charge):
                fa = PS.fa_anlegen(self.erz, D("5"), starttermin=start, charge=charge, benutzer=self.prod)
                self.assertEqual((fa.stueckliste, fa.arbeitsplan, fa.charge), (stl, ap, charge))


class WorkflowTests(Basis):
    def test_anlegen_kopiert_und_friert_bestand_ein(self):
        a = self.antrag(arbeitsplan=True)
        self.assertTrue(a.nummer.startswith(f"ECO-{self.heute.year}-"))
        self.assertEqual((a.status, a.stueckliste_alt, a.arbeitsplan_alt), (AS.ENTWURF, self.stl1, self.ap1))
        self.assertEqual((a.stueckliste_neu.version, a.stueckliste_neu.status), (2, RS.ENTWURF))
        self.assertEqual(a.stueckliste_neu.positionen.count(), 2)
        self.assertEqual(a.arbeitsplan_neu.arbeitsgaenge.count(), 1)
        self.stl1.refresh_from_db()
        self.ap1.refresh_from_db()
        self.assertEqual((self.stl1.status, self.ap1.status), (RS.FREIGEGEBEN, RS.FREIGEGEBEN))
        self.assertEqual(set(a.protokoll.values_list("aktion", flat=True)), {Aktion.ANGELEGT, Aktion.EINGEFROREN})
        with self.assertRaisesMessage(ECOFehler, "bereits der Änderungsantrag"):
            self.antrag()
        with self.assertRaisesMessage(ECOFehler, "kein Eigenfertigungsteil"):
            self.antrag(artikel=self.r1)
        with self.assertRaises(ECOFehler):
            self.antrag(artikel=self.artikel("ECO-F2", "Neu", Artikel.Art.FERTIGARTIKEL), stueckliste=False)

    def test_beantragen_braucht_unterschied_und_inhalt(self):
        a = self.antrag()
        with self.assertRaisesMessage(ECOFehler, "unterscheidet sich nicht"):
            S.beantragen(a, benutzer=self.av)
        neu = self.antrag(artikel=self.artikel("ECO-F3", "Ohne Stückliste", Artikel.Art.HALBZEUG))
        self.assertIsNone(neu.stueckliste_alt)
        with self.assertRaisesMessage(ECOFehler, "keine Komponenten"):
            S.beantragen(neu, benutzer=self.av)
        S.position_speichern(neu, komponente=self.r1, menge="1", benutzer=self.av)
        self.assertEqual(S.beantragen(neu, benutzer=self.av).status, AS.BEANTRAGT)
        with self.assertRaisesMessage(ECOFehler, "eigenen Stückliste"):
            S.position_speichern(a, komponente=self.erz, menge="1", benutzer=self.av)
        with self.assertRaises(ECOFehler):
            S.position_speichern(a, komponente=self.r3, menge="0", benutzer=self.av)

    def test_freigabe_mit_vier_augen_und_nachweis(self):
        a = self.antrag(grund="KUNDE", referenz="KA-1")
        self.r1_menge(a)
        a = S.beantragen(a, benutzer=self.av, text="Bitte prüfen")
        self.assertEqual((a.status, a.beantragt_von), (AS.BEANTRAGT, self.av))
        with self.assertRaisesMessage(ECOFehler, "ist beantragt"):
            self.r1_menge(a, "5")                                         # beantragt = gesperrt
        with self.assertRaisesMessage(ECOFehler, "Vier-Augen"):
            S.freigeben(a, benutzer=self.av)
        a, umgestellt = S.freigeben(a, benutzer=self.fl, text="ok")
        self.assertEqual((a.status, a.entschieden_von, a.gueltig_ab, umgestellt), (AS.FREIGEGEBEN, self.fl,
                                                                                    self.heute, []))
        self.assertTrue(a.nachweis_ok)
        self.assertIn("KA-1", a.nachweis)
        self.assertIn("geaendert: Pos. 10 ECO-R1 2 → 3", a.nachweis)
        rev = a.stueckliste_neu
        self.assertEqual((rev.status, rev.gueltig_ab, rev.freigegeben_von), (RS.FREIGEGEBEN, self.heute, self.fl))
        self.assertEqual(S.revisionen(self.erz)["stueckliste_gueltig"], rev)
        aktionen = list(a.protokoll.order_by("pk").values_list("aktion", flat=True))
        self.assertEqual(aktionen, [Aktion.ANGELEGT, Aktion.EINGEFROREN, Aktion.POSITION, Aktion.BEANTRAGT,
                                    Aktion.FREIGEGEBEN])
        with self.assertRaises(ECOFehler):
            S.zurueckziehen(a, benutzer=self.av)
        # Neuer Antrag nach Freigabe möglich, nächste Version
        self.assertEqual(self.antrag(titel="Nächste").stueckliste_neu.version, 3)

    def test_gueltig_ab_in_vergangenheit_wird_freigabedatum(self):
        a = self.freigegeben(gueltig_ab=self.heute - timedelta(days=3))
        self.assertEqual(a.gueltig_ab, self.heute)
        self.assertIn("Vergangenheit", a.protokoll.get(aktion=Aktion.FREIGEGEBEN).text)

    @override_settings(ERP_ECO_VIER_AUGEN=False)
    def test_vier_augen_abschaltbar(self):
        a = self.antrag()
        self.r1_menge(a)
        S.beantragen(a, benutzer=self.av)
        self.assertEqual(S.freigeben(a, benutzer=self.av)[0].status, AS.FREIGEGEBEN)

    def test_zurueckweisen_ablehnen_zurueckziehen(self):
        a = self.antrag()
        self.r1_menge(a)
        S.beantragen(a, benutzer=self.av)
        with self.assertRaisesMessage(ECOFehler, "überarbeitet"):
            S.zurueckweisen(a, benutzer=self.fl)
        a = S.zurueckweisen(a, benutzer=self.fl, grund="Menge begründen")
        self.assertEqual((a.status, a.entscheidung_text), (AS.ENTWURF, "Menge begründen"))
        self.r1_menge(a, "4")                                             # wieder bearbeitbar
        S.beantragen(a, benutzer=self.av)
        with self.assertRaisesMessage(ECOFehler, "Ablehnungsgrund"):
            S.ablehnen(a, benutzer=self.fl)
        a = S.ablehnen(a, benutzer=self.fl, grund="zu teuer")
        self.assertEqual(a.status, AS.ABGELEHNT)
        self.assertEqual((a.stueckliste_neu.status, a.stueckliste_neu.aktiv), (RS.VERWORFEN, False))
        self.assertEqual(gueltige_revision(self.erz.stuecklisten.all()), self.stl1)
        b = self.antrag(titel="Zweiter Versuch")
        self.assertEqual(b.stueckliste_neu.version, 3)
        b = S.zurueckziehen(b, benutzer=self.av, grund="erledigt sich")
        self.assertEqual((b.status, b.stueckliste_neu.status), (AS.ZURUECKGEZOGEN, RS.VERWORFEN))
        self.assertTrue(AenderungsProtokoll.objects.filter(aktion=Aktion.ZURUECKGEWIESEN).exists())

    def test_revision_ergaenzen_entfernen_und_kopf(self):
        a = self.antrag()
        a = S.revision_ergaenzen(a, "arbeitsplan", benutzer=self.av)
        self.assertEqual((a.arbeitsplan_alt, a.arbeitsplan_neu.version), (self.ap1, 2))
        with self.assertRaises(ECOFehler):
            S.revision_ergaenzen(a, "arbeitsplan", benutzer=self.av)
        neu_pk = a.stueckliste_neu_id
        a = S.revision_entfernen(a, "stueckliste", benutzer=self.av)
        self.assertIsNone(a.stueckliste_neu)
        self.assertFalse(Stueckliste.objects.filter(pk=neu_pk).exists())
        with self.assertRaisesMessage(ECOFehler, "Mindestens"):
            S.revision_entfernen(a, "arbeitsplan", benutzer=self.av)
        a = S.antrag_bearbeiten(a, benutzer=self.av, titel="Neuer Titel", prioritaet="HOCH",
                                arbeitsplan_bezeichnung="Montage neu")
        self.assertEqual((a.titel, a.prioritaet, a.arbeitsplan_neu.bezeichnung), ("Neuer Titel", "HOCH",
                                                                                  "Montage neu"))
        with self.assertRaises(ECOFehler):
            S.antrag_bearbeiten(a, benutzer=self.av, unbekannt=1)
        ag = S.arbeitsgang_speichern(a, bezeichnung="Prüfen", stueckzeit_min="1,5", benutzer=self.av)
        self.assertEqual((ag.position, ag.stueckzeit_min), (20, D("1.5")))
        with self.assertRaisesMessage(ECOFehler, "bereits vergeben"):
            S.arbeitsgang_speichern(a, bezeichnung="Doppelt", position=20, benutzer=self.av)
        S.arbeitsgang_entfernen(a, ag.pk, benutzer=self.av)
        self.assertEqual(a.arbeitsplan_neu.arbeitsgaenge.count(), 1)

    def test_vergleich(self):
        a = self.antrag(arbeitsplan=True)
        self.r1_menge(a)
        S.position_entfernen(a, a.stueckliste_neu.positionen.get(komponente=self.r2).pk, benutzer=self.av)
        S.position_speichern(a, komponente=self.r3, menge="2", benutzer=self.av)
        S.antrag_bearbeiten(a, benutzer=self.av, basismenge="2")
        ag = a.arbeitsplan_neu.arbeitsgaenge.get()
        S.arbeitsgang_speichern(a, ag_id=ag.pk, bezeichnung="Montieren", ruestzeit_min=15, stueckzeit_min=5,
                                benutzer=self.av)
        v = S.antrag_vergleiche(Aenderungsantrag.objects.get(pk=a.pk))
        stl = v["stueckliste"]
        self.assertEqual(stl["anzahl"], {"neu": 1, "entfallen": 1, "geaendert": 1, "gleich": 0})
        self.assertEqual([k["feld"] for k in stl["kopf"]], ["basismenge"])
        self.assertEqual(stl["unterschiede"], 4)
        geaendert = next(z for z in stl["zeilen"] if z["status"] == "geaendert")
        self.assertEqual((geaendert["aenderungen"], geaendert["alt"]["menge"], geaendert["neu"]["menge"]),
                         (["Menge"], "2", "3"))
        ap = v["arbeitsplan"]
        self.assertEqual((ap["anzahl"]["geaendert"], ap["zeilen"][0]["aenderungen"]), (1, ["Rüstzeit"]))
        with self.assertRaisesMessage(ECOFehler, "zwei Stücklisten"):
            S.vergleich(self.stl1, self.ap1)
        fremd = Stueckliste.objects.create(artikel=self.artikel("ECO-F9", "Fremd", Artikel.Art.FERTIGARTIKEL))
        with self.assertRaisesMessage(ECOFehler, "unterschiedlichen"):
            S.vergleich(self.stl1, fremd)
        with self.assertRaises(ECOFehler):
            S.vergleich(None, None)
        self.assertEqual(S.vergleich(None, self.stl1)["anzahl"]["neu"], 2)

    def test_kennzahlen_und_ereignisse(self):
        from apps.core.events import EREIGNISSE
        for name in ("aenderungswesen.beantragt", "aenderungswesen.freigegeben", "aenderungswesen.abgelehnt"):
            self.assertIn(name, EREIGNISSE)
        self.freigegeben(gueltig_ab=self.heute + timedelta(days=5))
        self.antrag(titel="Offen")
        k = S.kennzahlen()
        self.assertEqual((k["entwurf"], k["freigegeben_30"], k["gesamt"], k["erzeugnisse"], k["kuenftig_gueltig"]),
                         (1, 1, 2, 1, 1))


class FertigungsauftragTests(Basis):
    def test_entwuerfe_umgestellt_laufende_unveraendert(self):
        entwurf = PS.fa_anlegen(self.erz, D("10"), starttermin=self.heute, benutzer=self.prod)
        spaeter = PS.fa_anlegen(self.erz, D("10"), starttermin=self.heute + timedelta(days=20), benutzer=self.prod)
        frueh = PS.fa_anlegen(self.erz, D("10"), starttermin=self.heute + timedelta(days=2), benutzer=self.prod)
        laufend = PS.fa_anlegen(self.erz, D("10"), starttermin=self.heute + timedelta(days=20), benutzer=self.prod)
        laufend, _ = PS.freigeben(laufend, benutzer=self.prod)
        material_vorher = list(laufend.materialien.values_list("artikel__artikelnummer", "soll_menge"))
        self.assertEqual(material_vorher, [("ECO-R1", D("20")), ("ECO-R2", D("10"))])
        a = self.antrag(gueltig_ab=self.heute + timedelta(days=10))
        self.r1_menge(a)
        S.beantragen(a, benutzer=self.av)
        a, umgestellt = S.freigeben(a, benutzer=self.fl)
        self.assertEqual(umgestellt, [spaeter])
        for fa, stl in ((entwurf, self.stl1), (frueh, self.stl1), (spaeter, a.stueckliste_neu),
                        (laufend, self.stl1)):
            fa.refresh_from_db()
            self.assertEqual(fa.stueckliste, stl, fa.nummer)
        self.assertEqual(list(laufend.materialien.values_list("artikel__artikelnummer", "soll_menge")), material_vorher)
        self.assertEqual(laufend.status, Fertigungsauftrag.Status.FREIGEGEBEN)
        self.assertTrue(a.protokoll.filter(aktion=Aktion.FA_UMGESTELLT, text__startswith=spaeter.nummer).exists())
        # Neuer Auftrag nach der Gültigkeit → neue Revision; Material entsprechend
        neu = PS.fa_anlegen(self.erz, D("10"), starttermin=self.heute + timedelta(days=11), benutzer=self.prod)
        neu, _ = PS.freigeben(neu, benutzer=self.prod)
        self.assertEqual(neu.materialien.get(artikel=self.r1).soll_menge, D("30"))

    def test_umstellen_abschaltbar(self):
        fa = PS.fa_anlegen(self.erz, D("1"), benutzer=self.prod)
        a = self.freigegeben(entwuerfe_umstellen=False)
        fa.refresh_from_db()
        self.assertEqual(fa.stueckliste, self.stl1)
        self.assertFalse(a.protokoll.filter(aktion=Aktion.FA_UMGESTELLT).exists())


class GoBDTests(Basis):
    def test_freigegebene_revisionen_unveraenderbar(self):
        a = self.freigegeben()
        neu = a.stueckliste_neu
        for rev in (self.stl1, neu):                                      # eingefroren bzw. freigegeben
            self.assertDbFehler(lambda: Stueckliste.objects.filter(pk=rev.pk).update(basismenge=5))
            self.assertDbFehler(lambda: Stueckliste.objects.filter(pk=rev.pk).delete())
            pos = rev.positionen.first()
            self.assertDbFehler(lambda: StuecklistenPosition.objects.filter(pk=pos.pk).update(menge=9))
            self.assertDbFehler(lambda: StuecklistenPosition.objects.filter(pk=pos.pk).delete())
            self.assertDbFehler(lambda: StuecklistenPosition.objects.create(stueckliste=rev, komponente=self.r3,
                                                                            menge=1))
        b = self.antrag(titel="AP", stueckliste=False, arbeitsplan=True)
        self.ap1.refresh_from_db()
        self.assertEqual(self.ap1.status, RS.FREIGEGEBEN)
        ag = self.ap1.arbeitsgaenge.get()
        self.assertDbFehler(lambda: Arbeitsplan.objects.filter(pk=self.ap1.pk).update(bezeichnung="x"))
        self.assertDbFehler(lambda: Arbeitsgang.objects.filter(pk=ag.pk).update(stueckzeit_min=1))
        self.assertDbFehler(lambda: Arbeitsgang.objects.filter(pk=ag.pk).delete())
        # Entwürfe bleiben (nur über den Antrag) änderbar; verworfene sind geschützt
        entwurf_ag = b.arbeitsplan_neu.arbeitsgaenge.get()
        Arbeitsgang.objects.filter(pk=entwurf_ag.pk).update(stueckzeit_min=7)
        S.zurueckziehen(b, benutzer=self.av)
        self.assertDbFehler(lambda: Arbeitsgang.objects.filter(pk=entwurf_ag.pk).update(stueckzeit_min=8))
        self.assertDbFehler(lambda: Arbeitsplan.objects.filter(pk=b.arbeitsplan_neu_id).delete())

    def test_antrag_und_protokoll_unveraenderbar(self):
        offen = self.antrag(titel="Offen", artikel=self.artikel("ECO-F5", "Zweites", Artikel.Art.FERTIGARTIKEL))
        self.assertDbFehler(lambda: Aenderungsantrag.objects.filter(pk=offen.pk).delete())
        Aenderungsantrag.objects.filter(pk=offen.pk).update(titel="Entwurf darf")
        S.position_speichern(offen, komponente=self.r1, menge=1, benutzer=self.av)
        S.beantragen(offen, benutzer=self.av)
        # Freigabe am Service vorbei ohne gültigen Nachweis
        self.assertDbFehler(lambda: Aenderungsantrag.objects.filter(pk=offen.pk).update(
            status="FREIGEGEBEN", entschieden_am=timezone.now(), nachweis="x", nachweis_pruefsumme="0" * 64))
        a = self.freigegeben()
        self.assertDbFehler(lambda: Aenderungsantrag.objects.filter(pk=a.pk).update(titel="x"))
        self.assertDbFehler(lambda: Aenderungsantrag.objects.filter(pk=a.pk).update(status="ENTWURF"))
        p = AenderungsProtokoll.objects.first()
        self.assertDbFehler(lambda: AenderungsProtokoll.objects.filter(pk=p.pk).update(text="x"))
        self.assertDbFehler(lambda: AenderungsProtokoll.objects.filter(pk=p.pk).delete())
        # Benutzer-Verweise dürfen geleert werden (Löschen eines Benutzers)
        self.fl.delete()
        a.refresh_from_db()
        self.assertIsNone(a.entschieden_von)

    def test_revisionsschutz_im_code_und_stammdaten_api(self):
        self.freigegeben()
        self.stl1.refresh_from_db()
        self.stl1.bezeichnung = "geändert"
        with self.assertRaisesMessage(ValidationError, "unveränderbar"):
            self.stl1.full_clean()
        with self.assertRaises(ProtectedError):
            self.stl1.delete()
        with self.assertRaisesMessage(ValidationError, "Änderungsantrag"):
            Stueckliste(artikel=self.erz, version=9).full_clean()
        pos = StuecklistenPosition(stueckliste=self.stl1, komponente=self.r3, menge=1)
        with self.assertRaisesMessage(ValidationError, "unveränderbar"):
            pos.full_clean()
        api = APIClient()
        api.force_authenticate(self.admin)
        url = f"/api/v1/stuecklisten/{self.stl1.pk}/"
        self.assertEqual(api.patch(url, {"bezeichnung": "x"}, format="json").status_code, 400)
        self.assertEqual(api.delete(url).status_code, 400)
        r = api.post("/api/v1/stuecklisten/", {"artikel": self.erz.pk, "version": 9}, format="json")
        self.assertEqual(r.status_code, 400)
        # Revisionsfelder sind über die Stammdaten-API schreibgeschützt
        frei = Stueckliste.objects.create(artikel=self.artikel("ECO-F6", "Frei", Artikel.Art.FERTIGARTIKEL))
        r = api.patch(f"/api/v1/stuecklisten/{frei.pk}/", {"status": "FREIGEGEBEN", "bezeichnung": "ok"},
                      format="json")
        self.assertEqual((r.status_code, r.data["status"], r.data["bezeichnung"]), (200, "FREI", "ok"))

    def test_erp_pruefen_kennt_trigger(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER
        with connection.cursor() as c:
            c.execute("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
            vorhanden = {r[0] for r in c.fetchall()}
        eco = [t for t in PFLICHT_TRIGGER if t.startswith("eco_")]
        self.assertEqual(len(eco), 6)
        for name in eco:
            self.assertIn(name, vorhanden)


class RechteTests(Basis):
    def test_profile(self):
        for u, rechte in ((self.av, {"lesen": True, "anlegen": True, "aendern": True, "freigeben": False}),
                          (self.prod, {"lesen": True, "anlegen": True, "freigeben": False}),
                          (self.fl, {"lesen": True, "anlegen": False, "freigeben": True}),
                          (self.leitung, {"lesen": True, "anlegen": False, "freigeben": True}),
                          (self.leser, {"lesen": True, "anlegen": False, "freigeben": False}),
                          (self.gast, {"lesen": False, "anlegen": False, "freigeben": False})):
            for recht, erwartet in rechte.items():
                with self.subTest(u.username, recht=recht):
                    self.assertEqual(hat_recht(u, "aenderungswesen", recht), erwartet)

    def test_beantragen_getrennt_von_freigeben_oberflaeche(self):
        a = self.antrag(benutzer=self.prod)
        detail = reverse("aenderungswesen:detail", args=[a.pk])
        pos = a.stueckliste_neu.positionen.get(komponente=self.r1)
        self.client.force_login(self.prod)
        self.assertEqual(self.client.get(reverse("aenderungswesen:neu")).status_code, 200)
        self.assertEqual(self.client.post(detail, {"aktion": "position", "pos_id": pos.pk, "position": 10,
                                                   "komponente": self.r1.pk, "menge": "3"}).status_code, 302)
        self.assertEqual(self.client.post(detail, {"aktion": "beantragen"}).status_code, 302)
        self.assertEqual(self.client.post(detail, {"aktion": "freigeben"}).status_code, 403)
        self.client.force_login(self.fl)
        self.assertEqual(self.client.get(reverse("aenderungswesen:neu")).status_code, 403)
        self.assertEqual(self.client.post(detail, {"aktion": "zurueckziehen"}).status_code, 403)
        self.assertEqual(self.client.post(detail, {"aktion": "freigeben", "grund": "ok"}).status_code, 302)
        a.refresh_from_db()
        self.assertEqual((a.status, a.beantragt_von, a.entschieden_von), (AS.FREIGEGEBEN, self.prod, self.fl))
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(detail).status_code, 200)
        self.assertEqual(self.client.post(detail, {"aktion": "zurueckziehen"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("aenderungswesen:neu")).status_code, 403)
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("aenderungswesen:index")).status_code, 403)

    def test_api_rechte(self):
        api = APIClient()
        api.force_authenticate(self.prod)
        r = api.post(B + "antraege/", {"artikel": self.erz.pk, "titel": "API"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        aid = r.data["id"]
        a = Aenderungsantrag.objects.get(pk=aid)
        pos = a.stueckliste_neu.positionen.get(komponente=self.r1)
        self.assertEqual(api.post(f"{B}antraege/{aid}/position/", {"pos_id": pos.pk, "komponente": self.r1.pk,
                                                                   "menge": "3"}, format="json").status_code, 200)
        self.assertEqual(api.post(f"{B}antraege/{aid}/beantragen/", {}, format="json").status_code, 200)
        self.assertEqual(api.post(f"{B}antraege/{aid}/freigeben/", {}, format="json").status_code, 403)
        api.force_authenticate(self.fl)
        self.assertEqual(api.post(B + "antraege/", {"artikel": self.erz.pk, "titel": "x"},
                                  format="json").status_code, 403)
        self.assertEqual(api.post(f"{B}antraege/{aid}/zurueckziehen/", {}, format="json").status_code, 403)
        self.assertEqual(api.post(f"{B}antraege/{aid}/freigeben/", {}, format="json").status_code, 200)
        api.force_authenticate(self.leser)
        self.assertEqual(api.get(B + "antraege/").status_code, 200)
        self.assertEqual(api.patch(f"{B}antraege/{aid}/", {"titel": "x"}, format="json").status_code, 403)
        api.force_authenticate(self.gast)
        for url in ("antraege/", "protokoll/", "kennzahlen/", f"revisionen/?artikel={self.erz.pk}",
                    f"vergleich/?stueckliste_a={self.stl1.pk}"):
            with self.subTest(url):
                self.assertEqual(api.get(B + url).status_code, 403)


class ApiTests(Basis):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.av)

    def test_ablauf_ueber_api(self):
        api = self.api
        spaeter = (self.heute + timedelta(days=7)).isoformat()
        r = api.post(B + "antraege/", {"artikel": self.erz.pk, "titel": "API-Änderung", "arbeitsplan": True,
                                       "grund": "QUALITAET", "gueltig_ab": spaeter}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        aid = r.data["id"]
        self.assertEqual((r.data["status"], r.data["stueckliste_neu_version"], r.data["arbeitsplan_alt_version"]),
                         ("ENTWURF", 2, 1))
        self.assertEqual(api.post(B + "antraege/", {"artikel": self.erz.pk, "titel": "Zweiter"},
                                  format="json").status_code, 409)
        r = api.patch(f"{B}antraege/{aid}/", {"referenz": "Z-1", "basismenge": "2"}, format="json")
        self.assertEqual((r.status_code, r.data["referenz"]), (200, "Z-1"))
        r = api.post(f"{B}antraege/{aid}/position/", {"komponente": self.r3.pk, "menge": "1"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        pos = Stueckliste.objects.get(pk=r.data["stueckliste_neu"]).positionen.get(komponente=self.r3)
        self.assertEqual(api.post(f"{B}antraege/{aid}/position-entfernen/", {"id": pos.pk},
                                  format="json").status_code, 200)
        r = api.post(f"{B}antraege/{aid}/arbeitsgang/", {"bezeichnung": "Prüfen", "stueckzeit_min": "1"},
                     format="json")
        self.assertEqual(r.status_code, 200, r.data)
        ag = Arbeitsplan.objects.get(pk=r.data["arbeitsplan_neu"]).arbeitsgaenge.get(bezeichnung="Prüfen")
        self.assertEqual(api.post(f"{B}antraege/{aid}/arbeitsgang-entfernen/", {"id": ag.pk},
                                  format="json").status_code, 200)
        # Arbeitsplan unverändert → beantragen scheitert (409), nach Entfernen klappt es
        r = api.post(f"{B}antraege/{aid}/beantragen/", {}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Arbeitsplan", r.data["fehler"])
        self.assertEqual(api.post(f"{B}antraege/{aid}/revision-entfernen/", {"art": "arbeitsplan"},
                                  format="json").status_code, 200)
        self.assertEqual(api.post(f"{B}antraege/{aid}/beantragen/", {"text": "bitte"}, format="json").status_code,
                         200)
        r = api.get(f"{B}antraege/{aid}/vergleich/")
        self.assertEqual((r.status_code, len(r.data), r.data[0]["kopf"][0]["feld"]), (200, 1, "basismenge"))
        self.assertEqual(api.post(f"{B}antraege/{aid}/zurueckweisen/", {}, format="json").status_code, 403)
        fl = APIClient()
        fl.force_authenticate(self.fl)
        self.assertEqual(fl.post(f"{B}antraege/{aid}/zurueckweisen/", {}, format="json").status_code, 409)
        r = fl.post(f"{B}antraege/{aid}/freigeben/", {"text": "ok"}, format="json")
        self.assertEqual((r.status_code, r.data["antrag"]["status"], r.data["antrag"]["nachweis_ok"],
                          r.data["umgestellte_fertigungsauftraege"]), (200, "FREIGEGEBEN", True, []))
        self.assertEqual(api.patch(f"{B}antraege/{aid}/", {"titel": "x"}, format="json").status_code, 409)
        admin = APIClient()
        admin.force_authenticate(self.admin)
        self.assertEqual(admin.delete(f"{B}antraege/{aid}/").status_code, 405)   # Anträge nie löschbar
        self.assertEqual(api.delete(f"{B}antraege/{aid}/").status_code, 403)
        neu = r.data["antrag"]["stueckliste_neu"]
        # Revisionsauswahl über die API
        r = api.get(f"{B}revisionen/?artikel={self.erz.pk}")
        self.assertEqual((r.status_code, r.data["stueckliste_gueltig"], len(r.data["stuecklisten"])),
                         (200, self.stl1.pk, 2))
        self.assertEqual(api.get(f"{B}revisionen/?artikel={self.erz.pk}&stichtag={spaeter}")
                         .data["stueckliste_gueltig"], neu)
        self.assertEqual(api.get(f"{B}revisionen/").status_code, 400)
        self.assertEqual(api.get(f"{B}revisionen/?artikel={self.erz.pk}&stichtag=morgen").status_code, 400)
        r = api.get(f"{B}vergleich/?stueckliste_a={self.stl1.pk}&stueckliste_b={neu}")
        self.assertEqual((r.status_code, r.data["unterschiede"]), (200, 1))
        self.assertEqual(api.get(f"{B}vergleich/?stueckliste_a={self.stl1.pk}&stueckliste_b=abc").status_code, 400)
        r = api.get(f"{B}vergleich/?arbeitsplan_a={self.ap1.pk}")
        self.assertEqual((r.status_code, r.data["art"], r.data["anzahl"]["entfallen"]), (200, "arbeitsplan", 1))
        r = api.get(f"{B}protokoll/?antrag={aid}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("FREIGEGEBEN", {e["aktion"] for e in r.data["results"]})
        r = api.get(f"{B}kennzahlen/")
        self.assertEqual((r.status_code, r.data["kuenftig_gueltig"]), (200, 1))
        r = api.get(f"{B}antraege/{aid}/pdf/")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "application/pdf"))
        self.assertEqual(api.get(f"{B}antraege/?status=FREIGEGEBEN").data["count"], 1)


class OberflaecheTests(Basis):
    def test_seiten_und_ablauf(self):
        self.client.force_login(self.av)
        antwort = self.client.post(reverse("aenderungswesen:neu"), {
            "artikel": self.erz.pk, "titel": "Über Formular", "grund": "KONSTRUKTION", "prioritaet": "NORMAL",
            "stueckliste": "on", "arbeitsplan": "on", "entwuerfe_umstellen": "on"})
        self.assertEqual(antwort.status_code, 302, antwort.content[:800])
        a = Aenderungsantrag.objects.get(titel="Über Formular")
        detail = reverse("aenderungswesen:detail", args=[a.pk])
        schritte = (
            {"aktion": "kopf", "titel": "Über Formular", "grund": "KUNDE", "prioritaet": "HOCH", "basismenge": "1",
             "referenz": "R-7", "entwuerfe_umstellen": "on"},
            {"aktion": "position", "komponente": self.r3.pk, "menge": "2"},
            {"aktion": "arbeitsgang", "bezeichnung": "Prüfen", "ruestzeit_min": "0", "stueckzeit_min": "2",
             "lohnart": "AKKORD"},
        )
        for daten in schritte:
            with self.subTest(daten["aktion"]):
                self.assertEqual(self.client.post(detail, daten).status_code, 302)
        a.refresh_from_db()
        self.assertEqual((a.grund, a.referenz, a.stueckliste_neu.positionen.count(),
                          a.arbeitsplan_neu.arbeitsgaenge.count()), ("KUNDE", "R-7", 3, 2))
        # Fachfehler werden als Meldung angezeigt
        antwort = self.client.post(detail, {"aktion": "revision_ergaenzen", "art": "arbeitsplan"}, follow=True)
        self.assertContains(antwort, "bereits Teil des Antrags")
        self.assertEqual(self.client.post(detail, {"aktion": "unbekannt"}).status_code, 404)
        ag = a.arbeitsplan_neu.arbeitsgaenge.get(bezeichnung="Prüfen")
        pos = a.stueckliste_neu.positionen.get(komponente=self.r3)
        for name, args, params in (("index", [], ""), ("liste", [], ""), ("liste", [], "?status=ENTWURF&q=ECO"),
                                   ("neu", [], f"?artikel={self.erz.pk}"), ("detail", [a.pk], f"?pos={pos.pk}"),
                                   ("detail", [a.pk], f"?ag={ag.pk}"), ("revisionen", [], "?q=ECO"),
                                   ("artikel_revisionen", [self.erz.pk], ""), ("vergleich", [], ""),
                                   ("vergleich", [], f"?stueckliste_a={self.stl1.pk}&stueckliste_b="
                                                     f"{a.stueckliste_neu_id}"),
                                   ("vergleich", [], f"?arbeitsplan_a={self.ap1.pk}&arbeitsplan_b="
                                                     f"{a.arbeitsplan_neu_id}"),
                                   ("protokoll", [], "?aktion=POSITION")):
            with self.subTest(name, params=params):
                self.assertEqual(self.client.get(reverse(f"aenderungswesen:{name}", args=args) + params).status_code,
                                 200)
        antwort = self.client.get(reverse("aenderungswesen:pdf", args=[a.pk]))
        self.assertEqual((antwort.status_code, antwort["Content-Type"]), (200, "application/pdf"))
        self.assertEqual(self.client.post(detail, {"aktion": "beantragen", "grund": "fertig"}).status_code, 302)
        a.refresh_from_db()
        self.assertEqual(a.status, AS.BEANTRAGT)
        # Revisionsübersicht zeigt den offenen Antrag
        self.assertContains(self.client.get(reverse("aenderungswesen:artikel_revisionen", args=[self.erz.pk])),
                            a.nummer)

    def test_pdf(self):
        a = self.freigegeben()
        inhalt = pdf.antrag_pdf(a)
        self.assertTrue(inhalt.startswith(b"%PDF"))

    def test_hilfe_artikel_zuordnung_und_rechtefilter(self):
        from apps.core import hilfe
        hilfe.neu_laden()
        for seite in ("aenderungswesen:index", "aenderungswesen:liste", "aenderungswesen:protokoll"):
            self.assertEqual(hilfe.fuer_seite(self.prod, seite).slug, "aenderungswesen")
        self.assertIn("aenderungswesen", {x.slug for x in hilfe.sichtbare(self.prod)})
        self.assertNotIn("aenderungswesen", {x.slug for x in hilfe.sichtbare(self.gast)})
        self.client.force_login(self.prod)
        antwort = self.client.get(reverse("core:hilfe_artikel", args=["aenderungswesen"]))
        self.assertContains(antwort, "Revision")

    def test_dashboard_hinweis(self):
        from django.test import RequestFactory
        from apps.aenderungswesen.views import dashboard_hinweise
        a = self.antrag()
        self.r1_menge(a)
        S.beantragen(a, benutzer=self.av)
        anfrage = RequestFactory().get("/")
        anfrage.user = self.fl
        self.assertEqual(len(dashboard_hinweise(anfrage)), 1)
        anfrage.user = self.av
        self.assertEqual(dashboard_hinweise(anfrage), [])

    def test_demodaten_idempotent(self):
        U = get_user_model()
        U.objects.create_user("produktion", password="x")
        U.objects.create_user("meister", password="x")
        r1020 = self.artikel("R-1020", "Schraube M8")
        for nummer, art in (("F-5000", Artikel.Art.FERTIGARTIKEL), ("F-5010", Artikel.Art.FERTIGARTIKEL),
                            ("H-2010", Artikel.Art.HALBZEUG)):
            erz = self.artikel(nummer, nummer, art)
            stl = Stueckliste.objects.create(artikel=erz)
            StuecklistenPosition.objects.create(stueckliste=stl, komponente=r1020, menge=2)
            ap = Arbeitsplan.objects.create(artikel=erz)
            Arbeitsgang.objects.create(arbeitsplan=ap, position=10, bezeichnung="Drehen", stueckzeit_min=3)
        call_command("aenderungswesen_demodaten", verbosity=0, stdout=open("/dev/null", "w"))
        stati = dict(Aenderungsantrag.objects.values_list("artikel__artikelnummer", "status"))
        self.assertEqual(stati, {"F-5010": "FREIGEGEBEN", "F-5000": "BEANTRAGT", "H-2010": "ENTWURF"})
        call_command("aenderungswesen_demodaten", verbosity=0, stdout=open("/dev/null", "w"))
        self.assertEqual(Aenderungsantrag.objects.count(), 3)

    def test_query_budget_listen(self):
        for i in range(6):
            erz = self.artikel(f"ECO-Q{i}", f"Erzeugnis {i}", Artikel.Art.FERTIGARTIKEL)
            stl = Stueckliste.objects.create(artikel=erz)
            StuecklistenPosition.objects.create(stueckliste=stl, komponente=self.r1, menge=1)
            a = self.antrag(artikel=erz, titel=f"Antrag {i}", arbeitsplan=True)
            if i % 2:
                S.position_speichern(a, komponente=self.r2, menge=1, benutzer=self.av)
                S.revision_entfernen(a, "arbeitsplan", benutzer=self.av)
                S.beantragen(a, benutzer=self.av)
                if i % 3 == 0:
                    S.freigeben(a, benutzer=self.fl, text="ok")
        self.client.force_login(self.leitung)
        api = APIClient()
        api.force_authenticate(self.leitung)
        urls = [reverse(f"aenderungswesen:{n}") for n in ("index", "liste", "revisionen", "protokoll")]
        urls += [reverse("aenderungswesen:liste") + "?status=BEANTRAGT",
                 reverse("aenderungswesen:artikel_revisionen", args=[self.erz.pk])]
        api_urls = [f"{B}{n}/" for n in ("antraege", "protokoll", "kennzahlen")]
        api_urls.append(f"{B}revisionen/?artikel={self.erz.pk}")
        for url in urls + api_urls:
            client = api if url.startswith("/api/") else self.client
            client.get(url)                                  # Caches (Rechte/Menü) aufwärmen
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, f"{url}: {len(ctx)} Queries")
