"""Tests Materialbereitstellung (P6 A5): Listen aus dem Auftragsmaterial, Kommissionierung über Lager-Umbuchungen
(Lagerjournal), Chargenrückverfolgung über die Materialentnahme, gesperrte/abgelaufene Chargen, Fehlmengen und
Abweichungen, Quittierung mit Prüfsumme, GoBD-Trigger, Nummernkreis, Rechte, Oberfläche, Abfragebudget und
Registrierung (Modul/Profile)."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, InternalError, connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.core.models import Modul
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import hat_recht
from apps.core.profile import PROFILE
from apps.lager import services as lager
from apps.lager.models import Bestand, Bestandsart, Charge, Lagerbewegung, Lagerort, Lagerplatz
from apps.produktion.models import FAArbeitsgang, FAMaterial, Fertigungsauftrag, Materialentnahme
from apps.stammdaten.models import Arbeitsplatz, Artikel, Einheit, Schichtmodell, Steuersatz

from . import services
from .models import Bereitstellbuchung, Bereitstellliste, Bereitstellort, Bereitstellposition, BereitstellungFehler

User = get_user_model()
S = Bereitstellliste.Status
FS = Fertigungsauftrag.Status


class Basis(TestCase):
    """Eigener Testauftrag MBTX-1 (10 Stk) mit Material:

    * M-MBTX-1 Blech, 20 Stk Bedarf, 50 Stk frei im Rohstofflager (RL)
    * M-MBTX-2 Kleber, chargenpflichtig, 6 kg Bedarf; Charge K1 (4 kg), K2 gesperrt (5 kg), K3 abgelaufen (5 kg)
    * M-MBTX-3 Schraube, 30 Stk Bedarf, nur 10 Stk frei (Fehlbestand)

    Bereitstellort PV-MBTX (Lagerort „PV-MBTX“, Platz „L1“) am Arbeitsplatz MBTX-AP.
    """

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.stk, cls.ust = Einheit.objects.get(code="Stk"), Steuersatz.objects.get(code="UST19")
        cls.lagerist, cls.meister = User.objects.get(username="lager"), User.objects.get(username="meister")
        cls.rl = Lagerort.objects.get(code="RL")
        cls.pv = Lagerort.objects.create(code="PV-MBTX", bezeichnung="Produktionsversorgung Test")
        cls.pv_platz = Lagerplatz.objects.create(lagerort=cls.pv, code="L1")
        sm = Schichtmodell.objects.create(code="MBTX", bezeichnung="1 Schicht", mo=8, di=8, mi=8, do=8, fr=8)
        cls.ap = Arbeitsplatz.objects.create(code="MBTX-AP", bezeichnung="Montageplatz", schichtmodell=sm)
        cls.ort = Bereitstellort.objects.create(code="PV-MBTX", bezeichnung="Linie Test", lagerort=cls.pv,
                                                lagerplatz=cls.pv_platz, arbeitsplatz=cls.ap)
        cls.erz = cls._artikel("E-MBTX", "Baugruppe Test", Artikel.Art.FERTIGARTIKEL)
        cls.m1 = cls._artikel("M-MBTX-1", "Blech")
        cls.m2 = cls._artikel("M-MBTX-2", "Kleber", chargenpflicht=True)
        cls.m3 = cls._artikel("M-MBTX-3", "Schraube")
        frei = (cls.rl, None, Bestandsart.FREI)
        lager.buchen("ZUGANG", cls.m1, 50, nach=frei, preis=2)
        cls.k1 = Charge.objects.create(artikel=cls.m2, chargennummer="K1", mhd=date.today() + timedelta(days=90))
        cls.k2 = Charge.objects.create(artikel=cls.m2, chargennummer="K2")
        cls.k3 = Charge.objects.create(artikel=cls.m2, chargennummer="K3", mhd=date.today() - timedelta(days=1))
        for charge, menge in ((cls.k1, 4), (cls.k2, 5), (cls.k3, 5)):
            lager.buchen("ZUGANG", cls.m2, menge, nach=frei, charge=charge, preis=10)
        Charge.objects.filter(pk=cls.k2.pk).update(gesperrt=True, sperrgrund="Reklamation")
        lager.buchen("ZUGANG", cls.m3, 10, nach=frei, preis=Decimal("0.1"))
        cls.fa = Fertigungsauftrag.objects.create(nummer="MBTX-1", artikel=cls.erz, menge=10, status=FS.FREIGEGEBEN,
                                                  starttermin=date.today() + timedelta(days=2))
        FAArbeitsgang.objects.create(auftrag=cls.fa, position=10, bezeichnung="Montage", arbeitsplatz=cls.ap)
        cls.mat1 = FAMaterial.objects.create(auftrag=cls.fa, position=10, artikel=cls.m1, soll_menge=20)
        cls.mat2 = FAMaterial.objects.create(auftrag=cls.fa, position=20, artikel=cls.m2, soll_menge=6)
        cls.mat3 = FAMaterial.objects.create(auftrag=cls.fa, position=30, artikel=cls.m3, soll_menge=30)

    @classmethod
    def _artikel(cls, nummer, bezeichnung, art=Artikel.Art.ROHSTOFF, **felder):
        return Artikel.objects.create(artikelnummer=nummer, bezeichnung=bezeichnung, art=art, einheit=cls.stk,
                                      steuersatz=cls.ust, **felder)

    def anlegen(self):
        return services.liste_anlegen(self.fa, benutzer=self.lagerist)

    def pos(self, liste, artikel):
        return liste.positionen.get(artikel=artikel)

    def bestand(self, artikel, ort, charge=None):
        return Bestand.objects.get(artikel=artikel, lagerort=ort, charge=charge, bestandsart=Bestandsart.FREI,
                                   lagerplatz=self.pv_platz if ort == self.pv else None)


class ListeTests(Basis):
    def test_anlegen_aus_auftragsmaterial(self):
        liste = self.anlegen()
        self.assertTrue(liste.nummer.startswith(f"BS-{timezone.localdate().year}"))
        self.assertEqual(liste.status, S.OFFEN)
        self.assertEqual(liste.bereitstellort, self.ort)  # Vorschlag über Arbeitsplatz des ersten Arbeitsgangs
        self.assertEqual((liste.ziel_lagerort, liste.ziel_lagerplatz), (self.pv, self.pv_platz))
        self.assertEqual(liste.bedarfstermin, self.fa.starttermin)
        self.assertEqual([(p.position, p.artikel, p.bedarf_menge) for p in liste.positionen.all()],
                         [(10, self.m1, 20), (20, self.m2, 6), (30, self.m3, 30)])

    def test_nummern_fortlaufend(self):
        a = self.anlegen()
        services.stornieren(a, "doppelt")
        b = self.anlegen()
        self.assertEqual(int(b.nummer[-5:]), int(a.nummer[-5:]) + 1)

    def test_keine_doppelte_abdeckung(self):
        self.anlegen()
        with self.assertRaisesMessage(BereitstellungFehler, "kein offenes Material"):
            self.anlegen()

    def test_nur_offene_auftraege(self):
        entwurf = Fertigungsauftrag.objects.create(nummer="MBTX-E", artikel=self.erz, menge=1, status=FS.ENTWURF)
        with self.assertRaisesMessage(BereitstellungFehler, "freigegebene"):
            services.liste_anlegen(entwurf)

    def test_restmenge_nach_entnahme_und_teilabdeckung(self):
        liste = self.anlegen()
        p1 = self.pos(liste, self.m1)
        services.kommissionieren(p1, 20, self.bestand(self.m1, self.rl), self.lagerist)
        services.verbrauchen(p1, 20, None, self.meister)
        # Blech ist vollständig verbraucht, Kleber und Schrauben deckt noch die aktive Liste ab
        with self.assertRaises(BereitstellungFehler):
            self.anlegen()
        self.mat3.soll_menge = 40
        self.mat3.save()
        neu = self.anlegen()
        self.assertEqual([(p.artikel, p.bedarf_menge) for p in neu.positionen.all()], [(self.m3, 10)])


class WorkflowTests(Basis):
    def test_kommissionieren_bucht_umbuchung_im_lagerjournal(self):
        liste = self.anlegen()
        p1 = self.pos(liste, self.m1)
        b = services.kommissionieren(p1, 15, self.bestand(self.m1, self.rl), self.lagerist)
        bew = b.lagerbewegung
        self.assertEqual((bew.art, bew.menge, bew.von_lagerort, bew.nach_lagerort, bew.nach_lagerplatz),
                         (Lagerbewegung.Art.UMBUCHUNG, 15, self.rl, self.pv, self.pv_platz))
        self.assertEqual((bew.quelle, bew.beleg_nummer, bew.wert), ("bereitstellung", liste.nummer, 0))
        self.assertEqual(self.bestand(self.m1, self.pv).menge, 15)
        self.assertEqual(lager.verfuegbar(self.m1), 50)  # bleibt Lagerbestand, nur umgelagert
        liste.refresh_from_db()
        self.assertEqual(liste.status, S.KOMMISSIONIERUNG)
        self.assertEqual(services.mengen(p1)["fehlmenge"], 5)

    def test_vollstaendiger_ablauf_mit_charge_und_abweichung(self):
        liste = self.anlegen()
        p1, p2, p3 = (self.pos(liste, a) for a in (self.m1, self.m2, self.m3))
        services.kommissionieren(p1, 20, self.bestand(self.m1, self.rl), self.lagerist)
        services.kommissionieren(p2, 4, services.bestand_per_charge(p2, "K1"), self.lagerist, gescannt=True)
        services.kommissionieren(p3, 10, self.bestand(self.m3, self.rl), self.lagerist)
        services.bereitstellung_abschliessen(liste, self.lagerist)
        with self.assertRaisesMessage(BereitstellungFehler, "Bemerkung"):
            services.quittieren(liste, {p1.pk: 19}, "", self.meister)
        liste = services.quittieren(liste, {p1.pk: 19}, "1 Blech verbogen", self.meister)
        self.assertEqual(liste.status, S.QUITTIERT)
        self.assertTrue(liste.mit_abweichung)
        self.assertEqual(liste.pruefsumme, Bereitstellliste.pruefsumme_berechnen(liste.inhalt))
        self.assertIn("Chargen K1=4", liste.inhalt)
        self.assertIn("quittiert 19", liste.inhalt)
        # Verbrauch nach Quittierung über die Materialentnahme → Charge am Auftrag rückverfolgbar
        b = services.verbrauchen(p2, 3, self.k1, self.meister)
        entnahme = b.materialentnahme
        self.assertEqual((entnahme.auftrag, entnahme.charge, entnahme.lagerort, entnahme.menge),
                         (self.fa, self.k1, self.pv, 3))
        self.assertEqual(entnahme.bewegung.art, Lagerbewegung.Art.ABGANG)
        self.mat2.refresh_from_db()
        self.assertEqual(self.mat2.entnommen_menge, 3)
        self.fa.refresh_from_db()
        self.assertEqual(self.fa.status, FS.IN_ARBEIT)
        self.assertEqual(list(Materialentnahme.objects.filter(charge=self.k1).values_list("auftrag__nummer",
                                                                                         flat=True)), ["MBTX-1"])
        # Rest zurücklagern
        services.ruecklagern(p2, 1, self.k1, self.rl, None, self.lagerist, "Rest")
        self.assertEqual(services.mengen(p2), {"bereitgestellt": 3, "verbraucht": 3, "an_linie": 0,
                                               "fehlmenge": 3, "mehrmenge": 0})
        self.assertEqual(Bestand.objects.get(artikel=self.m2, lagerort=self.rl, charge=self.k1).menge, 1)
        self.assertEqual(services.integritaet_pruefen()[1], [])

    def test_gesperrte_und_abgelaufene_charge_nicht_bereitstellbar(self):
        liste = self.anlegen()
        p2 = self.pos(liste, self.m2)
        quellen = list(services.quell_bestaende(p2))
        self.assertNotIn(self.k2.pk, [b.charge_id for b in quellen])
        gesperrt = Bestand.objects.get(artikel=self.m2, charge=self.k2)
        with self.assertRaisesMessage(BereitstellungFehler, "gesperrt"):
            services.kommissionieren(p2, 1, gesperrt, self.lagerist)
        with self.assertRaisesMessage(BereitstellungFehler, "abgelaufen"):
            services.kommissionieren(p2, 1, services.bestand_per_charge(p2, "K3"), self.lagerist)
        with self.assertRaisesMessage(BereitstellungFehler, "nicht frei verfügbar"):
            services.bestand_per_charge(p2, "K2")

    def test_mehr_als_an_linie_verbrauchen_oder_ruecklagern_verboten(self):
        liste = self.anlegen()
        p1 = self.pos(liste, self.m1)
        services.kommissionieren(p1, 5, self.bestand(self.m1, self.rl), self.lagerist)
        with self.assertRaisesMessage(BereitstellungFehler, "nur 5"):
            services.verbrauchen(p1, 6, None, self.meister)
        with self.assertRaisesMessage(BereitstellungFehler, "außerhalb der Bereitstellorte"):
            services.ruecklagern(p1, 1, None, self.pv, None, self.lagerist)

    def test_bestand_am_bereitstellort_ist_keine_quelle(self):
        liste = self.anlegen()
        p1 = self.pos(liste, self.m1)
        services.kommissionieren(p1, 5, self.bestand(self.m1, self.rl), self.lagerist)
        self.assertNotIn(self.pv.pk, [b.lagerort_id for b in services.quell_bestaende(p1)])
        with self.assertRaisesMessage(BereitstellungFehler, "Bereitstellorten"):
            services.kommissionieren(p1, 1, self.bestand(self.m1, self.pv), self.lagerist)

    def test_storno_nur_ohne_material_an_der_linie(self):
        liste = self.anlegen()
        p1 = self.pos(liste, self.m1)
        services.kommissionieren(p1, 5, self.bestand(self.m1, self.rl), self.lagerist)
        with self.assertRaisesMessage(BereitstellungFehler, "zurücklagern"):
            services.stornieren(liste, "falscher Auftrag")
        services.ruecklagern(p1, 5, None, self.rl, None, self.lagerist)
        liste = services.stornieren(liste, "falscher Auftrag")
        self.assertEqual(liste.status, S.STORNIERT)
        with self.assertRaises(BereitstellungFehler):
            services.kommissionieren(p1, 1, self.bestand(self.m1, self.rl), self.lagerist)

    def test_quittieren_nur_bereitgestellt(self):
        liste = self.anlegen()
        with self.assertRaisesMessage(BereitstellungFehler, "bereitgestellte"):
            services.quittieren(liste, {}, "", self.meister)

    def test_nachlieferung_nach_bereitgestellt(self):
        liste = self.anlegen()
        services.bereitstellung_abschliessen(liste, self.lagerist)
        services.kommissionieren(self.pos(liste, self.m1), 1, self.bestand(self.m1, self.rl), self.lagerist)
        liste.refresh_from_db()
        self.assertEqual(liste.status, S.KOMMISSIONIERUNG)

    def test_inventursperre_des_lagers_gilt(self):
        from apps.lager.models import Inventur

        liste = self.anlegen()
        Inventur.objects.create(nummer="INV-MBTX", lagerort=self.rl, stichtag=timezone.localdate(), verfahren=Inventur.Verfahren.SPERRE,
                                status=Inventur.Status.OFFEN)
        with self.assertRaisesMessage(BereitstellungFehler, "gesperrt"):
            services.kommissionieren(self.pos(liste, self.m1), 1, self.bestand(self.m1, self.rl), self.lagerist)


class FehlteilTests(Basis):
    def test_fehlteiluebersicht(self):
        liste = self.anlegen()
        services.kommissionieren(self.pos(liste, self.m1), 20, self.bestand(self.m1, self.rl), self.lagerist)
        gruppen = services.fehlteiluebersicht()
        g = next(g for g in gruppen if g["liste"].pk == liste.pk)
        zeilen = {z["position"].artikel: z for z in g["zeilen"]}
        self.assertNotIn(self.m1, zeilen)  # vollständig bereitgestellt
        self.assertEqual((zeilen[self.m2]["fehlmenge"], zeilen[self.m2]["frei"], zeilen[self.m2]["fehlbestand"]),
                         (6, 4, 2))  # nur K1 zählt (K2 gesperrt, K3 abgelaufen)
        self.assertEqual((zeilen[self.m3]["fehlmenge"], zeilen[self.m3]["fehlbestand"]), (30, 20))
        self.assertTrue(g["fehlbestand"])

    def test_auftraege_ohne_bereitstellung(self):
        nummern = [z["auftrag"].nummer for z in services.auftraege_ohne_bereitstellung(500)]
        self.assertIn("MBTX-1", nummern)
        self.anlegen()
        nummern = [z["auftrag"].nummer for z in services.auftraege_ohne_bereitstellung(500)]
        self.assertNotIn("MBTX-1", nummern)

    def test_barcode(self):
        liste = self.anlegen()
        p = self.pos(liste, self.m1)
        self.assertEqual(services.barcode_finden(p.code), (liste, p))
        self.assertEqual(services.barcode_finden(liste.nummer.lower()), (liste, None))
        with self.assertRaises(BereitstellungFehler):
            services.barcode_finden("XYZ")


class GoBDTests(Basis):
    def quittiert(self):
        liste = self.anlegen()
        services.kommissionieren(self.pos(liste, self.m1), 20, self.bestand(self.m1, self.rl), self.lagerist)
        services.bereitstellung_abschliessen(liste, self.lagerist)
        return services.quittieren(liste, {}, "", self.meister)

    def test_quittierte_liste_unveraenderlich(self):
        liste = self.quittiert()
        for aktion in (lambda: Bereitstellliste.objects.filter(pk=liste.pk).update(bemerkung="x"),
                       lambda: Bereitstellposition.objects.filter(liste=liste).update(quittiert_menge=1),
                       lambda: Bereitstellposition.objects.filter(liste=liste).delete(),
                       lambda: Bereitstellliste.objects.filter(pk=liste.pk).delete()):
            with self.assertRaises(DatabaseError), transaction.atomic():
                aktion()

    def test_journal_unveraenderlich(self):
        liste = self.quittiert()
        b = Bereitstellbuchung.objects.filter(position__liste=liste).first()
        with self.assertRaises(BereitstellungFehler):
            b.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Bereitstellbuchung.objects.filter(pk=b.pk).update(menge=1)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Bereitstellbuchung.objects.filter(pk=b.pk).delete()

    def test_pruefsumme_pflicht_bei_quittierung(self):
        liste = self.anlegen()
        with self.assertRaises((InternalError, DatabaseError)), transaction.atomic():
            Bereitstellliste.objects.filter(pk=liste.pk).update(status=S.QUITTIERT, inhalt="x", pruefsumme="falsch")

    def test_liste_mit_buchungen_nicht_loeschbar(self):
        liste = self.anlegen()
        services.kommissionieren(self.pos(liste, self.m1), 1, self.bestand(self.m1, self.rl), self.lagerist)
        with self.assertRaises((DatabaseError, IntegrityError)), transaction.atomic():
            Bereitstellliste.objects.filter(pk=liste.pk).delete()

    def test_pflicht_trigger_vorhanden(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        with connection.cursor() as cur:
            cur.execute("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'mb_%%'")
            vorhanden = {r[0] for r in cur.fetchall()}
        for name in ("mb_liste_gobd", "mb_position_gobd", "mb_buchung_unveraenderlich"):
            self.assertIn(name, PFLICHT_TRIGGER)
            self.assertIn(name, vorhanden)


class AnsichtTests(Basis):
    def test_seiten_und_ablauf_ueber_oberflaeche(self):
        self.client.force_login(self.lagerist)
        antwort = self.client.post("/materialbereitstellung/listen/neu/", {"fertigungsauftrag": self.fa.pk})
        liste = Bereitstellliste.objects.get(fertigungsauftrag=self.fa)
        self.assertRedirects(antwort, f"/materialbereitstellung/listen/{liste.pk}/")
        p2 = self.pos(liste, self.m2)
        for url in ("/materialbereitstellung/", "/materialbereitstellung/fehlteile/",
                    f"/materialbereitstellung/listen/{liste.pk}/", f"/materialbereitstellung/listen/neu/?fa={self.fa.pk}",
                    f"/materialbereitstellung/positionen/{p2.pk}/kommissionieren/",
                    "/materialbereitstellung/bereitstellorte/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        antwort = self.client.post(f"/materialbereitstellung/positionen/{p2.pk}/kommissionieren/",
                                   {"menge": "4", "charge_scan": "K1"})
        self.assertEqual(antwort.status_code, 302)
        self.assertTrue(Bereitstellbuchung.objects.get(position=p2).gescannt)
        self.assertRedirects(self.client.get(f"/materialbereitstellung/scan/?code={p2.code}"),
                             f"/materialbereitstellung/positionen/{p2.pk}/kommissionieren/")
        self.client.post(f"/materialbereitstellung/listen/{liste.pk}/abschliessen/")
        self.client.force_login(self.meister)
        self.assertEqual(self.client.get(f"/materialbereitstellung/listen/{liste.pk}/quittieren/").status_code, 200)
        self.client.post(f"/materialbereitstellung/listen/{liste.pk}/quittieren/", {f"menge_{p2.pk}": "4"})
        liste.refresh_from_db()
        self.assertEqual(liste.status, S.QUITTIERT)
        self.assertEqual(self.client.get(f"/materialbereitstellung/positionen/{p2.pk}/verbrauch/").status_code, 200)
        self.client.post(f"/materialbereitstellung/positionen/{p2.pk}/verbrauch/",
                         {"charge": str(self.k1.pk), "menge": "4"})
        self.assertEqual(services.mengen(p2)["verbraucht"], 4)

    def test_pdf(self):
        liste = self.anlegen()
        self.client.force_login(self.lagerist)
        antwort = self.client.get(f"/materialbereitstellung/listen/{liste.pk}/pdf/")
        self.assertEqual(antwort.status_code, 200)
        self.assertTrue(antwort.content.startswith(b"%PDF"))

    def test_rechte(self):
        liste = self.anlegen()
        terminal = User.objects.get(username="terminal")
        self.client.force_login(terminal)
        self.assertEqual(self.client.get("/materialbereitstellung/").status_code, 403)
        gast = User.objects.get(username="gast")
        self.client.force_login(gast)
        self.assertEqual(self.client.get(f"/materialbereitstellung/listen/{liste.pk}/").status_code, 200)
        self.assertEqual(self.client.get("/materialbereitstellung/listen/neu/").status_code, 403)
        self.client.post(f"/materialbereitstellung/listen/{liste.pk}/stornieren/", {"grund": "x"})
        liste.refresh_from_db()
        self.assertEqual(liste.status, S.OFFEN)
        produktion = User.objects.get(username="produktion")
        self.assertTrue(hat_recht(produktion, "materialbereitstellung", "freigeben"))
        self.assertFalse(hat_recht(produktion, "materialbereitstellung", "loeschen"))

    def test_abfragebudget(self):
        for i in range(3):
            fa = Fertigungsauftrag.objects.create(nummer=f"MBTX-B{i}", artikel=self.erz, menge=1,
                                                  status=FS.FREIGEGEBEN)
            FAMaterial.objects.create(auftrag=fa, position=10, artikel=self.m1, soll_menge=1)
            FAMaterial.objects.create(auftrag=fa, position=20, artikel=self.m3, soll_menge=1)
            services.liste_anlegen(fa, self.ort)
        self.client.force_login(self.lagerist)
        for url in ("/materialbereitstellung/", "/materialbereitstellung/fehlteile/"):
            self.client.get(url)
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE, url)


class RegistrierungTests(TestCase):
    def test_modul_und_profile(self):
        m = Modul.objects.get(code="materialbereitstellung")
        self.assertEqual((m.name, m.url_name), ("Materialbereitstellung", "materialbereitstellung:index"))
        self.assertEqual(len(PROFILE["Lagerist"][1]["materialbereitstellung"]), 5)
        self.assertEqual(list(PROFILE["Produktion"][1]["materialbereitstellung"]),
                         ["lesen", "anlegen", "aendern", "freigeben"])
        for profil in ("Terminal", "Hallenmonitor", "Betriebsrat"):
            self.assertNotIn("materialbereitstellung", PROFILE[profil][1])

    def test_keine_personenauswertung(self):
        """Das Modul bietet keine Auswertung je Person: keine Filter/Gruppierungen nach Benutzer."""
        import inspect

        from . import forms, views

        for modul in (forms, views, services):
            quelltext = inspect.getsource(modul)
            self.assertNotIn("benutzer=request", quelltext)
            self.assertNotIn('values("benutzer', quelltext)
