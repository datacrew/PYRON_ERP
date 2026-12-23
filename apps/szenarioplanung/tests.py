"""Tests Szenarioplanung (P6 D5): Wirkung je Annahmeart (Maschinenausfall, Zusatzschicht, Materialverspätung),
nur lesend gegenüber produktiven Daten (nur SELECT, Planfelder und Belegungen unverändert), Kennzeichnung als
Simulation, Statusmodell und Prüfungen, Datenbank-Trigger, Rechte, Oberfläche, Abfragebudget und Registrierung."""
from datetime import time, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import resolve, reverse
from django.utils import timezone

from apps.core.models import Modul, Nummernkreis
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import hat_recht
from apps.core.profile import PROFILE
from apps.einkauf import services as einkauf
from apps.einkauf.models import BestellPosition, Bestellung
from apps.lager.models import Lagerort
from apps.produktion.models import Ausfallzeit, Belegung, FAArbeitsgang, FAMaterial, Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz, Artikel, Einheit, Geschaeftspartner, Schichtmodell, Steuersatz

from . import services, simulation
from .models import Annahme, Lauf, Protokoll, Szenario, SzenarioFehler

User = get_user_model()
A = Annahme.Art
S = Szenario.Status


def montag_in_zwei_wochen():
    heute = timezone.localdate()
    return heute + timedelta(days=(7 - heute.weekday()) + 14)


class Basis(TestCase):
    """Eigene Testdaten (Präfix SZTX) auf eigenen Arbeitsplätzen – Demo-Aufträge laufen in der Simulation mit, die
    Prüfungen betrachten aber nur die SZTX-Aufträge.

    * SZTX-KAP: 16 h Arbeit an SZTX-AP1 (8 h je Werktag) ab ``START`` → Basis-Ende am zweiten Werktag
    * SZTX-MAT: 1 h Arbeit an SZTX-AP2, Material M-SZTX-1 ohne Bestand, Bestellung mit Liefertermin START + 1
    """

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        for name in ("admin", "leitung", "meister", "produktion", "gast", "terminal", "betriebsrat", "einkauf"):
            setattr(cls, name, User.objects.get(username=name))
        cls.START = montag_in_zwei_wochen()
        stk, ust = Einheit.objects.get(code="Stk"), Steuersatz.objects.get(code="UST19")
        cls.erz = Artikel.objects.create(artikelnummer="E-SZTX-1", bezeichnung="Szenario-Baugruppe",
                                         art=Artikel.Art.FERTIGARTIKEL, einheit=stk, steuersatz=ust)
        cls.m1 = Artikel.objects.create(artikelnummer="M-SZTX-1", bezeichnung="Szenario-Blech",
                                        art=Artikel.Art.ROHSTOFF, einheit=stk, steuersatz=ust)
        sm = Schichtmodell.objects.create(code="SZTX", bezeichnung="Szenario 1 Schicht", mo=8, di=8, mi=8, do=8, fr=8,
                                          beginn=time(6, 0))
        cls.ap1 = Arbeitsplatz.objects.create(code="SZTX-AP1", bezeichnung="Szenarioplatz 1", schichtmodell=sm)
        cls.ap2 = Arbeitsplatz.objects.create(code="SZTX-AP2", bezeichnung="Szenarioplatz 2", schichtmodell=sm)

        cls.fa_kap = Fertigungsauftrag.objects.create(nummer="SZTX-KAP", artikel=cls.erz, menge=Decimal(10),
                                                      status=Fertigungsauftrag.Status.FREIGEGEBEN,
                                                      starttermin=cls.START, termin=cls.START + timedelta(days=3))
        cls.ag_kap = FAArbeitsgang.objects.create(auftrag=cls.fa_kap, position=10, bezeichnung="Fräsen",
                                                  arbeitsplatz=cls.ap1, stueckzeit_min=Decimal(96))
        cls.fa_mat = Fertigungsauftrag.objects.create(nummer="SZTX-MAT", artikel=cls.erz, menge=Decimal(1),
                                                      status=Fertigungsauftrag.Status.FREIGEGEBEN,
                                                      starttermin=cls.START, termin=cls.START + timedelta(days=5))
        FAArbeitsgang.objects.create(auftrag=cls.fa_mat, position=10, bezeichnung="Montage", arbeitsplatz=cls.ap2,
                                     stueckzeit_min=Decimal(60))
        FAMaterial.objects.create(auftrag=cls.fa_mat, position=10, artikel=cls.m1, soll_menge=Decimal(10))
        lieferant = Geschaeftspartner.objects.get(name="Stahlhandel Schmidt GmbH")
        b = Bestellung.objects.create(typ=Bestellung.Typ.BESTELLUNG, lieferant=lieferant,
                                      zahlungsbedingung=lieferant.zahlungsbedingung,
                                      lieferort=Lagerort.objects.get(code="RL"))
        einkauf.position_vorbelegen(BestellPosition(bestellung=b, position=10, artikel=cls.m1, menge=Decimal(10),
                                                    einzelpreis=Decimal(1), steuersatz=None,
                                                    liefertermin=cls.START + timedelta(days=1))).save()
        b.berechne_summen()
        b.save()
        cls.bestellung = einkauf.freigeben(b)

    # Hilfen
    def szenario(self, **kw):
        return services.anlegen(kw.pop("bezeichnung", "SZTX Test"), kw.pop("von", self.START),
                                kw.pop("bis", self.START + timedelta(days=13)), benutzer=self.leitung)

    def annahme(self, sz, art, **felder):
        return services.annahme_speichern(Annahme(szenario=sz, art=art, **felder), self.leitung)

    def zeile(self, lauf, nummer):
        return next(z for z in lauf.ergebnis["auftraege"] if z["nummer"] == nummer)

    def tag(self, wert):
        return timezone.datetime.fromisoformat(wert).date()


class SimulationTests(Basis):
    def test_maschinenausfall_verschiebt_und_gefaehrdet(self):
        sz = self.szenario()
        self.annahme(sz, A.AUSFALL, arbeitsplatz=self.ap1, von=self.START, bis=self.START + timedelta(days=2))
        lauf = services.rechnen(sz, self.leitung)
        z = self.zeile(lauf, "SZTX-KAP")
        self.assertGreater(self.tag(z["szenario_tag"]), self.START + timedelta(days=2))
        self.assertGreaterEqual(z["verschiebung_tage"], 3)
        self.assertFalse(z["basis_gefaehrdet"])
        self.assertTrue(z["szenario_gefaehrdet"])
        self.assertIn("Kapazitätsannahme an SZTX-AP1", z["grund"])
        self.assertGreaterEqual(lauf.verschoben, 1)
        self.assertGreaterEqual(lauf.neu_gefaehrdet, 1)
        # SZTX-MAT liegt auf einem anderen Platz und bleibt unberührt
        self.assertFalse(self.zeile(lauf, "SZTX-MAT")["geaendert"])
        platz = next(p for p in lauf.ergebnis["arbeitsplaetze"] if p["code"] == "SZTX-AP1")
        self.assertTrue(platz["geaendert"])
        self.assertLess(Decimal(platz["szenario_kap_h"]), Decimal(platz["basis_kap_h"]))

    def test_teilausfall_stunden(self):
        sz = self.szenario()
        self.annahme(sz, A.AUSFALL, arbeitsplatz=self.ap1, von=self.START, bis=self.START + timedelta(days=4),
                     stunden_je_tag=Decimal(4))
        z = self.zeile(services.rechnen(sz, self.leitung), "SZTX-KAP")
        self.assertGreater(z["verschiebung_tage"], 0)

    def test_zusatzschicht_wird_frueher_fertig(self):
        sz = self.szenario()
        self.annahme(sz, A.ZUSATZSCHICHT, arbeitsplatz=self.ap1, von=self.START,
                     bis=self.START + timedelta(days=10), stunden_je_tag=Decimal(8))
        lauf = services.rechnen(sz, self.leitung)
        z = self.zeile(lauf, "SZTX-KAP")
        self.assertLess(z["verschiebung_tage"], 0)
        self.assertGreaterEqual(lauf.frueher, 1)
        platz = next(p for p in lauf.ergebnis["arbeitsplaetze"] if p["code"] == "SZTX-AP1")
        self.assertGreater(Decimal(platz["szenario_kap_h"]), Decimal(platz["basis_kap_h"]))

    def test_materialverspaetung_verschiebt_start(self):
        sz = self.szenario()
        self.annahme(sz, A.MATERIAL, artikel=self.m1, verzug_tage=10)
        lauf = services.rechnen(sz, self.leitung)
        z = self.zeile(lauf, "SZTX-MAT")
        self.assertGreaterEqual(self.tag(z["basis_tag"]), self.START + timedelta(days=1))
        self.assertGreaterEqual(self.tag(z["szenario_tag"]), self.START + timedelta(days=11))
        self.assertGreaterEqual(z["verschiebung_tage"], 7)
        self.assertIn("Material M-SZTX-1", z["grund"])
        self.assertTrue(z["szenario_gefaehrdet"])
        self.assertFalse(self.zeile(lauf, "SZTX-KAP")["geaendert"])

    def test_material_nur_andere_bestellung_ohne_wirkung(self):
        andere = Bestellung.objects.filter(typ=Bestellung.Typ.BESTELLUNG).exclude(pk=self.bestellung.pk).first()
        ann = Annahme(szenario=self.szenario(), art=A.MATERIAL, artikel=self.m1, verzug_tage=5, bestellung=andere)
        with self.assertRaisesMessage(SzenarioFehler, "enthält dieses Material nicht"):
            services.annahme_speichern(ann, self.leitung)
        abbild = [{"id": 1, "art": A.MATERIAL, "text": "x", "artikel_id": self.m1.pk, "bestellung_id": andere.pk,
                   "verzug_tage": 5, "arbeitsplatz_id": None, "von": None, "bis": None, "stunden_je_tag": None}]
        r = simulation.simulieren(self.START, self.START + timedelta(days=6), abbild)
        z = next(z for z in r["ergebnis"]["auftraege"] if z["nummer"] == "SZTX-MAT")
        self.assertFalse(z["geaendert"])
        self.assertTrue(any("ohne Wirkung" in h for h in r["hinweise"]))

    def test_ohne_annahmen_basis_gleich_szenario(self):
        lauf = services.rechnen(self.szenario(), self.leitung)
        self.assertEqual((lauf.verschoben, lauf.frueher, lauf.neu_gefaehrdet, lauf.entlastet), (0, 0, 0, 0))
        self.assertGreaterEqual(lauf.auftraege, 2)

    def test_bestehende_ausfallzeit_gilt_in_basis_und_szenario(self):
        Ausfallzeit.objects.create(arbeitsplatz=self.ap1, von=self.START, bis=self.START, bemerkung="Wartung")
        sz = self.szenario()
        self.annahme(sz, A.ZUSATZSCHICHT, arbeitsplatz=self.ap1, von=self.START, bis=self.START,
                     stunden_je_tag=Decimal(4))
        z = self.zeile(services.rechnen(sz, self.leitung), "SZTX-KAP")
        # Zusatzschicht zuerst, dann der (bestehende) ganztägige Ausfall → am Starttag weiterhin 0 h
        self.assertEqual(z["verschiebung_tage"], 0)

    @override_settings(ERP_SZENARIO_MAX_AUFTRAEGE=1)
    def test_obergrenze_auftraege(self):
        with self.assertRaisesMessage(SzenarioFehler, "ERP_SZENARIO_MAX_AUFTRAEGE"):
            services.rechnen(self.szenario(), self.leitung)
        self.assertFalse(Lauf.objects.exists())


class NurLesendTest(Basis):
    """Die Simulation ändert keine produktiven Daten: nur SELECT, Planfelder und Belegungen unverändert."""

    def test_simulation_nur_select(self):
        annahmen = [
            {"id": 1, "art": A.AUSFALL, "text": "a", "artikel_id": None, "bestellung_id": None, "verzug_tage": None,
             "arbeitsplatz_id": self.ap1.pk, "von": self.START.isoformat(),
             "bis": (self.START + timedelta(days=2)).isoformat(), "stunden_je_tag": None},
            {"id": 2, "art": A.ZUSATZSCHICHT, "text": "z", "artikel_id": None, "bestellung_id": None,
             "verzug_tage": None, "arbeitsplatz_id": None, "von": self.START.isoformat(),
             "bis": (self.START + timedelta(days=4)).isoformat(), "stunden_je_tag": "2"},
            {"id": 3, "art": A.MATERIAL, "text": "m", "artikel_id": self.m1.pk, "bestellung_id": None,
             "verzug_tage": 4, "arbeitsplatz_id": None, "von": None, "bis": None, "stunden_je_tag": None}]
        with CaptureQueriesContext(connection) as ctx:
            simulation.simulieren(self.START, self.START + timedelta(days=13), annahmen)
        schreibend = [q["sql"] for q in ctx.captured_queries if not q["sql"].lstrip().upper().startswith("SELECT")]
        self.assertEqual(schreibend, [])
        self.assertLessEqual(len(ctx.captured_queries), 20)

    def test_rechnen_aendert_keine_fachdaten(self):
        def stand():
            return (list(FAArbeitsgang.objects.order_by("pk").values_list("pk", "plan_start", "plan_ende",
                                                                         "plan_minuten", "plan_fixiert")),
                    list(Fertigungsauftrag.objects.order_by("pk").values_list("pk", "plan_start", "plan_ende",
                                                                             "terminiert_am", "starttermin",
                                                                             "termin")),
                    list(Belegung.objects.order_by("pk").values_list("pk", "datum", "minuten")),
                    list(BestellPosition.objects.order_by("pk").values_list("pk", "liefertermin")),
                    Ausfallzeit.objects.count())

        vorher = stand()
        sz = self.szenario()
        self.annahme(sz, A.AUSFALL, arbeitsplatz=self.ap1, von=self.START, bis=self.START + timedelta(days=2))
        self.annahme(sz, A.MATERIAL, artikel=self.m1, verzug_tage=10)
        with CaptureQueriesContext(connection) as ctx:
            services.rechnen(sz, self.leitung)
        self.assertEqual(stand(), vorher)
        fremd = [q["sql"] for q in ctx.captured_queries
                 if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
                 and "szenarioplanung_" not in q["sql"].split("(")[0].split(" SET ")[0]]
        self.assertEqual(fremd, [], "Schreibzugriffe außerhalb der Szenarioplanung")


class ServiceTests(Basis):
    def test_nummer_und_protokoll(self):
        sz = self.szenario()
        self.assertTrue(sz.nummer.startswith(f"SZ-{timezone.localdate().year}-"), sz.nummer)
        self.assertTrue(Nummernkreis.objects.filter(code="SZENARIO").exists())
        self.assertEqual(sz.protokoll.get().aktion, Protokoll.Aktion.ANGELEGT)

    def test_pruefungen_je_art(self):
        sz = self.szenario()
        faelle = [
            (dict(art=A.MATERIAL, verzug_tage=3), "Material angeben"),
            (dict(art=A.MATERIAL, artikel=self.m1, verzug_tage=0), "zwischen 1 und 365"),
            (dict(art=A.MATERIAL, artikel=self.m1, verzug_tage=400), "zwischen 1 und 365"),
            (dict(art=A.ZUSATZSCHICHT, von=self.START, bis=self.START), "Stunden je Tag angeben"),
            (dict(art=A.ZUSATZSCHICHT, von=self.START, bis=self.START, stunden_je_tag=Decimal(25)), "höchstens 24"),
            (dict(art=A.AUSFALL, von=self.START, bis=self.START), "Arbeitsplatz angeben"),
            (dict(art=A.AUSFALL, arbeitsplatz=self.ap1), "Zeitraum angeben"),
            (dict(art=A.AUSFALL, arbeitsplatz=self.ap1, von=self.START, bis=self.START + timedelta(days=400)),
             "begrenzt"),
        ]
        for felder, meldung in faelle:
            with self.subTest(felder=felder), self.assertRaisesMessage(SzenarioFehler, meldung):
                services.annahme_speichern(Annahme(szenario=sz, **felder), self.leitung)
        self.assertFalse(sz.annahmen.exists())
        # Nicht benötigte Felder werden geleert
        a = self.annahme(sz, A.MATERIAL, artikel=self.m1, verzug_tage=2, arbeitsplatz=self.ap1, von=self.START)
        self.assertEqual((a.arbeitsplatz_id, a.von), (None, None))
        self.assertIn("kommt 2 Tage später", a.text())

    def test_zeitraum_szenario(self):
        with self.assertRaisesMessage(SzenarioFehler, "vor dem Beginn"):
            services.anlegen("x", self.START, self.START - timedelta(days=1))
        with self.assertRaisesMessage(SzenarioFehler, "ERP_SZENARIO_MAX_TAGE"):
            services.anlegen("x", self.START, self.START + timedelta(days=400))
        with self.assertRaisesMessage(SzenarioFehler, "Bezeichnung"):
            services.anlegen(" ", self.START, self.START)

    @override_settings(ERP_SZENARIO_MAX_ANNAHMEN=1)
    def test_obergrenze_annahmen(self):
        sz = self.szenario()
        self.annahme(sz, A.MATERIAL, artikel=self.m1, verzug_tage=2)
        with self.assertRaisesMessage(SzenarioFehler, "höchstens 1 Annahmen"):
            self.annahme(sz, A.MATERIAL, artikel=self.m1, verzug_tage=3)

    def test_statusmodell(self):
        sz = self.szenario()
        with self.assertRaisesMessage(SzenarioFehler, "zuerst"):
            services.abschliessen(sz, self.leitung, "Zusatzschicht fahren")
        services.rechnen(sz, self.leitung)
        a = self.annahme(sz, A.MATERIAL, artikel=self.m1, verzug_tage=2)
        sz.refresh_from_db()
        self.assertFalse(services.lauf_aktuell(sz, sz.laeufe.first()))
        with self.assertRaisesMessage(SzenarioFehler, "zuerst"):
            services.abschliessen(sz, self.leitung, "x")
        lauf = services.rechnen(sz, self.leitung)
        with self.assertRaisesMessage(SzenarioFehler, "Entscheidung"):
            services.abschliessen(sz, self.leitung, " ")
        sz = services.abschliessen(sz, self.leitung, "Lieferant eskalieren")
        self.assertEqual((sz.status, sz.entscheidungslauf, sz.abgeschlossen_von), (S.ABGESCHLOSSEN, lauf, self.leitung))
        for aufruf in (lambda: services.rechnen(sz, self.leitung),
                       lambda: services.annahme_entfernen(a, self.leitung),
                       lambda: services.verwerfen(sz, self.leitung),
                       lambda: services.wieder_oeffnen(sz, self.leitung)):
            with self.assertRaises(SzenarioFehler):
                aufruf()
        kopie = services.kopieren(sz, self.leitung)
        self.assertEqual((kopie.status, kopie.kopiert_von, kopie.annahmen.count()), (S.ENTWURF, sz, 1))
        self.assertNotEqual(kopie.nummer, sz.nummer)
        services.verwerfen(kopie, self.leitung, "nicht weiter verfolgt")
        kopie.refresh_from_db()
        self.assertEqual((kopie.status, kopie.entscheidung), (S.VERWORFEN, "nicht weiter verfolgt"))
        services.wieder_oeffnen(kopie, self.leitung)
        kopie.refresh_from_db()
        self.assertEqual(kopie.status, S.ENTWURF)
        self.assertEqual(list(sz.protokoll.order_by("pk").values_list("aktion", flat=True)),
                         ["ANGELEGT", "GERECHNET", "ANNAHME_NEU", "GERECHNET", "ABGESCHL"])

    def test_zeitraum_aendern_macht_lauf_veraltet(self):
        sz = self.szenario()
        services.rechnen(sz, self.leitung)
        sz = services.aendern(sz, self.leitung, bezeichnung="Neu", von=self.START, bis=self.START + timedelta(days=6))
        self.assertFalse(services.lauf_aktuell(sz, sz.laeufe.first()))
        sz = services.aendern(sz, self.leitung, bezeichnung="Neu", von=self.START, bis=self.START + timedelta(days=6))
        self.assertEqual(sz.protokoll.filter(aktion=Protokoll.Aktion.GEAENDERT).count(), 1)

    def test_ereignis(self):
        sz = self.szenario()
        with mock.patch.object(services, "veroeffentlichen") as ev:
            lauf = services.rechnen(sz, self.leitung)
        ev.assert_called_once_with("szenarioplanung.gerechnet", szenario=sz, lauf=lauf, benutzer=self.leitung)


class TriggerTests(Basis):
    def test_trigger_vorhanden(self):
        with connection.cursor() as c:
            c.execute("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'sz\\_%%' AND NOT tgisinternal")
            namen = {r[0] for r in c.fetchall()}
        self.assertEqual(namen, {"sz_protokoll_unveraenderlich", "sz_lauf_unveraenderlich", "sz_szenario_schutz",
                                 "sz_annahme_schutz"})

    def test_lauf_und_protokoll_unveraenderlich(self):
        sz = self.szenario()
        lauf = services.rechnen(sz, self.leitung)
        p = sz.protokoll.first()
        for obj in (lauf, p):
            with self.assertRaises(SzenarioFehler):
                obj.save()
            with self.assertRaises(SzenarioFehler):
                obj.delete()
        for modell, pk, feld in ((Lauf, lauf.pk, {"verschoben": 99}), (Protokoll, p.pk, {"text": "x"})):
            with self.assertRaises(DatabaseError), transaction.atomic():
                modell.objects.filter(pk=pk).update(**feld)
            with self.assertRaises(DatabaseError), transaction.atomic():
                modell.objects.filter(pk=pk).delete()

    def test_szenario_und_annahmen_geschuetzt(self):
        sz = self.szenario()
        a = self.annahme(sz, A.MATERIAL, artikel=self.m1, verzug_tage=2)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Szenario.objects.filter(pk=sz.pk).update(nummer="SZ-X")
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as c:
            c.execute("DELETE FROM szenarioplanung_szenario WHERE id = %s", [sz.pk])
        andere = self.szenario()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Annahme.objects.filter(pk=a.pk).update(szenario=andere)
        services.rechnen(sz, self.leitung)
        services.abschliessen(sz, self.leitung, "ok")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Szenario.objects.filter(pk=sz.pk).update(bezeichnung="geschönt")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Annahme.objects.filter(pk=a.pk).update(verzug_tage=1)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Annahme.objects.create(szenario=sz, art=A.MATERIAL, artikel=self.m1, verzug_tage=1)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Annahme.objects.filter(pk=a.pk).delete()
        # im Entwurf frei änderbar
        Annahme.objects.create(szenario=andere, art=A.MATERIAL, artikel=self.m1, verzug_tage=1)
        Szenario.objects.filter(pk=andere.pk).update(bezeichnung="geändert")


class OberflaecheTests(Basis):
    def test_ablauf_ueber_oberflaeche(self):
        self.client.force_login(self.meister)       # Fertigungsleitung: lesen/ändern
        r = self.client.get(reverse("szenarioplanung:neu"))
        self.assertContains(r, "SIMULATION")
        r = self.client.post(reverse("szenarioplanung:neu"), {
            "bezeichnung": "SZTX Fräse fällt aus", "von": self.START.isoformat(),
            "bis": (self.START + timedelta(days=13)).isoformat(), "beschreibung": "Was passiert?"})
        sz = Szenario.objects.get(bezeichnung="SZTX Fräse fällt aus")
        self.assertRedirects(r, reverse("szenarioplanung:detail", args=[sz.pk]))
        url = reverse("szenarioplanung:annahme_neu", args=[sz.pk]) + "?art=AUSFALL"
        r = self.client.get(url)
        self.assertContains(r, "Ausfallstunden je Tag")
        self.assertNotContains(r, 'name="verzug_tage"')
        r = self.client.post(url, {"arbeitsplatz": self.ap1.pk, "von": self.START.isoformat(),
                                   "bis": (self.START + timedelta(days=2)).isoformat(), "stunden_je_tag": ""})
        self.assertRedirects(r, reverse("szenarioplanung:detail", args=[sz.pk]))
        self.assertEqual(sz.annahmen.get().art, A.AUSFALL)
        r = self.client.post(reverse("szenarioplanung:rechnen", args=[sz.pk]))
        lauf = sz.laeufe.get()
        self.assertRedirects(r, reverse("szenarioplanung:lauf", args=[lauf.pk]))
        r = self.client.get(reverse("szenarioplanung:lauf", args=[lauf.pk]))
        self.assertContains(r, "SIMULATION")
        self.assertContains(r, "SZTX-KAP")
        self.assertContains(r, "SZTX-AP1")
        r = self.client.get(reverse("szenarioplanung:lauf", args=[lauf.pk]) + "?alle=1")
        self.assertContains(r, "SZTX-MAT")
        # Abschließen nur mit „freigeben“
        status_url = reverse("szenarioplanung:status", args=[sz.pk])
        self.assertEqual(self.client.post(status_url, {"aktion": "abschliessen", "text": "x"}).status_code, 403)
        self.client.force_login(self.leitung)
        self.client.post(status_url, {"aktion": "abschliessen", "text": "Wartung verschieben"})
        sz.refresh_from_db()
        self.assertEqual((sz.status, sz.entscheidungslauf), (S.ABGESCHLOSSEN, lauf))
        r = self.client.get(reverse("szenarioplanung:detail", args=[sz.pk]))
        self.assertContains(r, "Wartung verschieben")
        r = self.client.get(url, follow=True)
        self.assertContains(r, "nur im Entwurf")
        r = self.client.post(reverse("szenarioplanung:kopieren", args=[sz.pk]))
        kopie = Szenario.objects.get(kopiert_von=sz)
        self.assertRedirects(r, reverse("szenarioplanung:detail", args=[kopie.pk]))

    def test_rechte(self):
        sz = self.szenario()
        lauf = services.rechnen(sz, self.leitung)
        lesend = [reverse("szenarioplanung:index"), reverse("szenarioplanung:index") + "?status=alle&q=SZTX",
                  reverse("szenarioplanung:detail", args=[sz.pk]), reverse("szenarioplanung:lauf", args=[lauf.pk]),
                  reverse("szenarioplanung:protokoll")]
        for u in (self.admin, self.leitung, self.meister, self.gast, self.einkauf):
            self.client.force_login(u)
            for url in lesend:
                with self.subTest(benutzer=u.username, url=url):
                    r = self.client.get(url)
                    self.assertEqual(r.status_code, 200)
                    self.assertContains(r, "SIMULATION")
        for u in (self.produktion, self.terminal, self.betriebsrat):
            self.client.force_login(u)
            for url in lesend:
                with self.subTest(benutzer=u.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
        for u in (self.gast, self.einkauf):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse("szenarioplanung:neu")).status_code, 403)
            self.assertEqual(self.client.post(reverse("szenarioplanung:rechnen", args=[sz.pk])).status_code, 403)
        self.assertTrue(hat_recht(self.leitung, "szenarioplanung", "freigeben"))
        self.assertTrue(hat_recht(self.meister, "szenarioplanung", "aendern"))
        self.assertFalse(hat_recht(self.meister, "szenarioplanung", "freigeben"))

    def test_abfragebudget(self):
        for i in range(12):
            sz = services.anlegen(f"SZTX {i}", self.START, self.START + timedelta(days=6), benutzer=self.leitung)
            self.annahme(sz, A.MATERIAL, artikel=self.m1, verzug_tage=i + 1)
        lauf = services.rechnen(sz, self.leitung)
        self.client.force_login(self.leitung)
        urls = [reverse("szenarioplanung:index"), reverse("szenarioplanung:index") + "?status=alle",
                reverse("szenarioplanung:protokoll"), reverse("szenarioplanung:detail", args=[sz.pk]),
                reverse("szenarioplanung:lauf", args=[lauf.pk]) + "?alle=1"]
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
        from apps.core.signals import AUSGESCHLOSSEN

        self.assertEqual(Modul.objects.get(code="szenarioplanung").name, "Szenarioplanung")
        self.assertEqual(list(PROFILE["Leitung"][1]["szenarioplanung"]), ["lesen", "aendern", "freigeben"])
        for profil in ("Fertigungsleitung", "Arbeitsvorbereitung"):
            self.assertEqual(list(PROFILE[profil][1]["szenarioplanung"]), ["lesen", "aendern"])
        for profil in ("Sachbearbeiter Einkauf", "Vertrieb", "Lagerist", "Buchhaltung"):
            self.assertEqual(list(PROFILE[profil][1]["szenarioplanung"]), ["lesen"])
        for profil in ("Terminal", "Hallenmonitor", "Betriebsrat", "Produktion"):
            self.assertNotIn("szenarioplanung", PROFILE[profil][1])
        self.assertIn("szenarioplanung.gerechnet", EREIGNISSE)
        self.assertEqual(resolve("/szenarioplanung/").view_name, "szenarioplanung:index")
        for m in ("szenario", "annahme", "lauf", "protokoll"):
            self.assertIn(f"szenarioplanung.{m}", AUSGESCHLOSSEN)
        self.assertTrue(Nummernkreis.objects.filter(code="SZENARIO", praefix="SZ-").exists())
