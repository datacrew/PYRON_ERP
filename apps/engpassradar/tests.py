"""Tests Produktions-Engpassradar (P6 A4): je Ursachenart ein nachvollziehbarer Befund mit Quelle und Verweis,
Kennzeichnung unvollständiger/veralteter Daten (fehlende Daten nie als 0), Filter, nur lesend, Rechte und Verweise,
keine Personendaten, konstantes Abfragebudget, Cache und Registrierung (Modul/Profile)."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.aenderungswesen.models import Aenderungsantrag
from apps.core.models import Modul
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import hat_recht
from apps.core.profile import PROFILE
from apps.core.rechte import modulrechte_setzen
from apps.einkauf import services as einkauf
from apps.einkauf.models import BestellPosition, Bestellung
from apps.hallenmonitor.models import Produktionslinie
from apps.instandhaltung.models import Stoermeldung
from apps.lager import services as lager
from apps.lager.models import Bestandsart, Lagerort
from apps.produktion.models import Ausfallzeit, Belegung, FAArbeitsgang, FAMaterial, Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz, Artikel, Einheit, Geschaeftspartner, Schichtmodell, Steuersatz, \
    Stueckliste
from apps.vertrieb.models import Auftrag, AuftragPosition

from . import services
from .forms import FilterForm

User = get_user_model()
S = Fertigungsauftrag.Status
MONTAG = date(2027, 3, 1)          # „heute“ der Auswertung – Montag ohne Feiertag in der Nähe
SUCHE = "ERTX"                     # alle Testaufträge heißen ERTX-…, so bleiben die Demo-Aufträge außen vor


def lokal(tag, hh=0, mm=0):
    return timezone.make_aware(datetime.combine(tag, time(hh, mm)), timezone.get_current_timezone())


JETZT = lokal(MONTAG, 6)


def tag(n):
    return MONTAG + timedelta(days=n)


class Basis(TestCase):
    """Eigene Testaufträge (Nummern ERTX-…) auf eigenem Arbeitsplatz/eigenen Artikeln:

    * ERTX-MAT  Material: M-ERTX-1 teilweise gedeckt, Bestellung kommt zu spät; M-ERTX-2 ohne Bestand/Bestellung
    * ERTX-KAP  Kapazität: Überlast 125 % (Di), Ausfallzeit ganztägig (Mi), Stillstand-Störmeldung, Kundentermin
    * ERTX-TER  Termin: Endtermin überschritten
    * ERTX-PLN  geplantes Ende nach Endtermin, Terminierung veraltet, Arbeitsgang ohne Arbeitsplatz
    * ERTX-ENT  Entwurf mit Start morgen + offener Änderungsantrag (Priorität Sofort)
    * ERTX-OHN  ohne Endtermin
    * ERTX-OK   ohne Befund
    """

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.stk = Einheit.objects.get(code="Stk")
        cls.ust = Steuersatz.objects.get(code="UST19")
        cls.erika = User.objects.create_user("erika", password="x", first_name="Erika", last_name="Musterfrau")
        cls.otto = User.objects.create_user("otto", password="x", first_name="Otto", last_name="Normalverbraucher")
        cls.erz = cls._artikel("E-ERTX-1", "Radar-Baugruppe", Artikel.Art.FERTIGARTIKEL)
        cls.erz2 = cls._artikel("E-ERTX-2", "Radar-Gehäuse", Artikel.Art.FERTIGARTIKEL)
        cls.m1 = cls._artikel("M-ERTX-1", "Radar-Blech")
        cls.m2 = cls._artikel("M-ERTX-2", "Radar-Schraube")
        sm = Schichtmodell.objects.create(code="ERTX", bezeichnung="Radar 1 Schicht", mo=8, di=8, mi=8, do=8, fr=8,
                                          beginn=time(6, 0))
        cls.ap = Arbeitsplatz.objects.create(code="ERTX-AP1", bezeichnung="Radarplatz 1", schichtmodell=sm)
        cls.ap2 = Arbeitsplatz.objects.create(code="ERTX-AP2", bezeichnung="Radarplatz 2", schichtmodell=sm)
        cls.linie = Produktionslinie.objects.create(code="LERTX", bezeichnung="Radarlinie")
        cls.linie.arbeitsplaetze.set([cls.ap])
        cls.linie2 = Produktionslinie.objects.create(code="LERTX2", bezeichnung="Radarlinie 2")
        cls.linie2.arbeitsplaetze.set([cls.ap2])

        # Material
        cls.fa_mat = cls._fa("ERTX-MAT", starttermin=tag(2), termin=tag(10))
        FAMaterial.objects.create(auftrag=cls.fa_mat, position=10, artikel=cls.m1, soll_menge=25)
        FAMaterial.objects.create(auftrag=cls.fa_mat, position=20, artikel=cls.m2, soll_menge=8)
        lager.buchen("ZUGANG", cls.m1, Decimal(20), nach=(Lagerort.objects.get(code="RL"), None, Bestandsart.FREI))
        lieferant = Geschaeftspartner.objects.get(name="Stahlhandel Schmidt GmbH")
        b = Bestellung.objects.create(typ=Bestellung.Typ.BESTELLUNG, lieferant=lieferant,
                                      zahlungsbedingung=lieferant.zahlungsbedingung,
                                      lieferort=Lagerort.objects.get(code="RL"))
        einkauf.position_vorbelegen(BestellPosition(bestellung=b, position=10, artikel=cls.m1, menge=Decimal(10),
                                                    einzelpreis=Decimal(1), steuersatz=None,
                                                    liefertermin=tag(5))).save()
        b.berechne_summen()
        b.save()
        cls.bestellung = einkauf.freigeben(b)

        # Kapazität
        cls.fa_kap = cls._fa("ERTX-KAP", termin=tag(10), plan_start=lokal(tag(1), 6), plan_ende=lokal(tag(2), 14),
                             terminiert_am=JETZT - timedelta(days=1), erstellt_von=cls.erika)
        ag = FAArbeitsgang.objects.create(auftrag=cls.fa_kap, position=10, bezeichnung="Radar fräsen",
                                          arbeitsplatz=cls.ap, plan_start=lokal(tag(1), 6),
                                          plan_ende=lokal(tag(2), 14))
        Belegung.objects.create(arbeitsgang=ag, arbeitsplatz=cls.ap, datum=tag(1), minuten=600)
        Belegung.objects.create(arbeitsgang=ag, arbeitsplatz=cls.ap, datum=tag(2), minuten=60)
        Ausfallzeit.objects.create(arbeitsplatz=cls.ap, von=tag(2), bis=tag(2), bemerkung="Spindeltausch")
        cls.stoerung = Stoermeldung.objects.create(nummer="SM-ERTX-1", beschreibung="Spindel blockiert\nDetails",
                                                   arbeitsplatz=cls.ap, stillstand=True, gemeldet_von=cls.otto)
        kunde = Geschaeftspartner.objects.create(name="Radarkunde GmbH", ist_kunde=True)
        cls.kauftrag = Auftrag.objects.create(partner=kunde, nummer="AU-ERTX-1", status="ERFASST",
                                              zustaendig=cls.otto)
        AuftragPosition.objects.create(auftrag=cls.kauftrag, artikel=cls.erz, menge=Decimal(1),
                                       einzelpreis=Decimal(1), steuersatz=Decimal(19), fertigungsauftrag=cls.fa_kap,
                                       liefertermin=tag(1))

        # Termin, Planung, Freigabe, Unvollständig, ohne Befund
        cls.fa_ter = cls._fa("ERTX-TER", termin=tag(-2))
        cls.fa_pln = cls._fa("ERTX-PLN", termin=tag(3), plan_start=lokal(tag(1), 6), plan_ende=lokal(tag(5), 14),
                             terminiert_am=JETZT - timedelta(days=10))
        FAArbeitsgang.objects.create(auftrag=cls.fa_pln, position=10, bezeichnung="Handarbeit", arbeitsplatz=None)
        cls.fa_ent = cls._fa("ERTX-ENT", artikel=cls.erz2, status=S.ENTWURF, starttermin=tag(1), termin=tag(6))
        cls.eco = Aenderungsantrag.objects.create(nummer="ECO-ERTX-1", titel="Radar-Gehäuse verstärkt",
                                                  artikel=cls.erz2, prioritaet="SOFORT",
                                                  stueckliste_neu=Stueckliste.objects.create(
                                                      artikel=cls.erz2, version=2, bezeichnung="Verstärkt"))
        cls.fa_ohn = cls._fa("ERTX-OHN", starttermin=tag(1), termin=None)
        cls.fa_ok = cls._fa("ERTX-OK", starttermin=tag(1), termin=tag(12))

    @classmethod
    def _artikel(cls, nummer, bezeichnung, art=Artikel.Art.ROHSTOFF):
        return Artikel.objects.create(artikelnummer=nummer, bezeichnung=bezeichnung, art=art, einheit=cls.stk,
                                      steuersatz=cls.ust)

    @classmethod
    def _fa(cls, nummer, artikel=None, status=S.FREIGEGEBEN, **felder):
        return Fertigungsauftrag.objects.create(nummer=nummer, artikel=artikel or cls.erz, menge=Decimal(10),
                                                status=status, **felder)

    def setUp(self):
        cache.clear()

    def auswerten(self, **kw):
        f = services.RadarFilter(von=kw.pop("von", MONTAG), bis=kw.pop("bis", tag(14)),
                                 auftrag=kw.pop("auftrag", SUCHE), **kw)
        return services.auswerten(f, heute=MONTAG, jetzt=JETZT)

    def zeilen(self, **kw):
        return {z["nummer"]: z for z in self.auswerten(**kw)["zeilen"]}

    def befunde(self, zeile, art):
        return [b for b in zeile["befunde"] if b["art"] == art]

    def _benutzer(self, name, rechte):
        u = User.objects.create_user(name, password="x")
        modulrechte_setzen(u, rechte)
        return u


class RegelTests(Basis):
    def test_auswahl_und_sortierung(self):
        erg = self.auswerten()
        nummern = [z["nummer"] for z in erg["zeilen"]]
        self.assertEqual(sorted(nummern), sorted(["ERTX-MAT", "ERTX-KAP", "ERTX-TER", "ERTX-PLN", "ERTX-ENT",
                                                  "ERTX-OHN", "ERTX-OK"]))
        self.assertEqual(erg["geprueft"], 7)
        self.assertFalse(erg["abgeschnitten"])
        schweren = [z["schwere"] for z in erg["zeilen"]]
        self.assertEqual(schweren, sorted(schweren, key=lambda s: -services._RANG[s]))
        self.assertEqual(self.zeilen()["ERTX-OK"]["befunde"], [])

    def test_material_fehlmenge_mit_spaeter_bestellung(self):
        z = self.zeilen()["ERTX-MAT"]
        m1 = [b for b in self.befunde(z, services.MATERIAL) if "M-ERTX-1" in b["text"]]
        self.assertEqual(len(m1), 1)
        b = m1[0]
        self.assertEqual(b["schwere"], services.WARNUNG)
        self.assertIn("Fehlmenge 5 Stk", b["text"])
        self.assertIn("frei 20 Stk", b["text"])
        self.assertIn(self.bestellung.nummer, b["text"])
        self.assertIn("erst nach dem Bedarfstermin 03.03.2027", b["text"])
        self.assertEqual(b["quelle"], "Lagerbestand (frei) und offene Bestellungen")
        self.assertEqual([l["url_name"] for l in b["links"]], ["lager:artikel", "einkauf:detail"])
        self.assertIsNotNone(b["datenstand"])

    def test_material_ohne_bestand_ist_nicht_null_sondern_gekennzeichnet(self):
        z = self.zeilen()["ERTX-MAT"]
        b = [b for b in self.befunde(z, services.MATERIAL) if "M-ERTX-2" in b["text"]][0]
        self.assertEqual(b["schwere"], services.KRITISCH)
        self.assertIn("kein freier Lagerbestand gebucht", b["text"])
        self.assertNotIn("frei 0", b["text"])
        self.assertIn("keine offene Bestellung", b["text"])
        self.assertIsNone(b["datenstand"])
        self.assertEqual(z["schwere"], services.KRITISCH)

    def test_material_rechtzeitig_gedeckt_ohne_befund(self):
        BestellPosition.objects.filter(bestellung=self.bestellung).update(liefertermin=tag(1))
        z = self.zeilen()["ERTX-MAT"]
        self.assertFalse([b for b in self.befunde(z, services.MATERIAL) if "M-ERTX-1" in b["text"]])

    def test_material_ueberfaellige_bestellung_ist_veraltet(self):
        BestellPosition.objects.filter(bestellung=self.bestellung).update(liefertermin=tag(-3))
        z = self.zeilen()["ERTX-MAT"]
        b = [b for b in self.befunde(z, services.MATERIAL) if "M-ERTX-1" in b["text"]][0]
        self.assertTrue(b["veraltet"])
        self.assertIn("überfällige Bestellung", b["text"])

    def test_kapazitaet_ueberlast_und_ausfallzeit_als_ursache(self):
        z = self.zeilen()["ERTX-KAP"]
        kap = [b for b in self.befunde(z, services.KAPAZITAET) if b["text"].startswith("Kapazitätskonflikt")]
        self.assertEqual(len(kap), 1)
        b = kap[0]
        self.assertEqual(b["schwere"], services.KRITISCH)
        self.assertIn("02.03. 125 %", b["text"])
        self.assertIn("03.03. keine Kapazität", b["text"])
        self.assertIn("Ursache: Ausfallzeit Wartung / Instandhaltung 03.03.–03.03. (Spindeltausch)", b["text"])
        self.assertIn("ERTX-AP1", b["text"])
        self.assertEqual([l["url_name"] for l in b["links"]], ["produktion:kapazitaet", "produktion:ausfallzeit_liste"])
        self.assertIn("Kapazitätsplanung", b["quelle"])

    def test_kapazitaet_stoermeldung(self):
        z = self.zeilen()["ERTX-KAP"]
        sm = [b for b in self.befunde(z, services.KAPAZITAET) if "SM-ERTX-1" in b["text"]]
        self.assertEqual(len(sm), 1)
        self.assertEqual(sm[0]["schwere"], services.KRITISCH)
        self.assertIn("Maschine steht", sm[0]["text"])
        self.assertIn("„Spindel blockiert“", sm[0]["text"])
        self.assertEqual(sm[0]["quelle"], "Störmeldung SM-ERTX-1 (Instandhaltung)")
        Stoermeldung.objects.filter(pk=self.stoerung.pk).update(stillstand=False)
        sm = [b for b in self.befunde(self.zeilen()["ERTX-KAP"], services.KAPAZITAET) if "SM-ERTX-1" in b["text"]]
        self.assertEqual(sm[0]["schwere"], services.WARNUNG)

    def test_kundentermin_vor_geplantem_ende(self):
        z = self.zeilen()["ERTX-KAP"]
        b = [b for b in self.befunde(z, services.TERMIN) if "AU-ERTX-1" in b["text"]][0]
        self.assertEqual(b["schwere"], services.KRITISCH)
        self.assertIn("Liefertermin 02.03.2027 von Kundenauftrag AU-ERTX-1 Pos.", b["text"])
        self.assertIn("1 Tag vor dem geplanten Ende 03.03.2027", b["text"])
        self.assertEqual(b["links"][0]["url_name"], "vertrieb:auftrag")

    def test_termin_ueberschritten_und_plan_nach_termin(self):
        z = self.zeilen()
        b = self.befunde(z["ERTX-TER"], services.TERMIN)[0]
        self.assertEqual(b["schwere"], services.KRITISCH)
        self.assertIn("seit 2 Tage überschritten", b["text"])
        self.assertEqual(b["links"][0]["url_name"], "produktion:detail")
        b = self.befunde(z["ERTX-PLN"], services.TERMIN)[0]
        self.assertIn("Geplantes Ende 06.03.2027 liegt 2 Tage nach dem Endtermin 04.03.2027", b["text"])
        self.assertEqual(b["quelle"], "Fertigungsauftrag ERTX-PLN / Kapazitätsplanung")

    def test_puffer_warnung(self):
        Fertigungsauftrag.objects.filter(pk=self.fa_pln.pk).update(termin=tag(6))
        b = self.befunde(self.zeilen()["ERTX-PLN"], services.TERMIN)[0]
        self.assertEqual(b["schwere"], services.WARNUNG)
        self.assertIn("Nur 1 Tag Puffer", b["text"])

    def test_planrueckstand(self):
        FAArbeitsgang.objects.filter(auftrag=self.fa_kap).update(plan_ende=JETZT - timedelta(hours=2))
        b = [b for b in self.befunde(self.zeilen()["ERTX-KAP"], services.TERMIN) if "Planrückstand" in b["text"]]
        self.assertEqual(len(b), 1)
        self.assertTrue(b[0]["veraltet"])

    def test_freigabe_entwurf_und_aenderungsantrag(self):
        z = self.zeilen()["ERTX-ENT"]
        fr = self.befunde(z, services.FREIGABE)
        self.assertEqual(len(fr), 2)
        self.assertTrue(all(b["schwere"] == services.KRITISCH for b in fr))
        self.assertIn("noch nicht freigegeben (Entwurf) – Starttermin 02.03.2027", fr[0]["text"] + fr[1]["text"])
        eco = [b for b in fr if "ECO-ERTX-1" in b["text"]][0]
        self.assertIn("Priorität Sofort", eco["text"])
        self.assertEqual(eco["links"][0]["url_name"], "aenderungswesen:detail")
        self.assertTrue(any(h["art"] == services.UNVOLLSTAENDIG for h in z["hinweise"]))
        # Entwurf mit Start in ferner Zukunft: nur Warnung
        Fertigungsauftrag.objects.filter(pk=self.fa_ent.pk).update(starttermin=tag(10), termin=tag(12))
        Aenderungsantrag.objects.filter(pk=self.eco.pk).update(prioritaet="NORMAL")
        fr = self.befunde(self.zeilen()["ERTX-ENT"], services.FREIGABE)
        self.assertTrue(all(b["schwere"] == services.WARNUNG for b in fr))

    def test_unvollstaendig_und_veraltet_gekennzeichnet(self):
        z = self.zeilen()
        hinweise = {h["text"] for h in z["ERTX-OHN"]["hinweise"]}
        self.assertIn("Kein Endtermin hinterlegt – Terminprüfung nicht möglich.", hinweise)
        self.assertEqual(z["ERTX-OHN"]["befunde"], [])
        pln = z["ERTX-PLN"]["hinweise"]
        self.assertTrue(any(h["art"] == services.VERALTET and "Terminierung vom 19.02.2027" in h["text"] for h in pln))
        self.assertTrue(any(h["art"] == services.UNVOLLSTAENDIG and "ohne Arbeitsplatz" in h["text"] for h in pln))
        # nicht terminierter Auftrag mit Arbeitsgang
        FAArbeitsgang.objects.create(auftrag=self.fa_ok, position=10, bezeichnung="Prüfen", arbeitsplatz=self.ap2)
        ok = self.zeilen()["ERTX-OK"]
        self.assertTrue(any("nicht terminiert" in h["text"] for h in ok["hinweise"]))
        summe = services.zusammenfassung(list(self.zeilen().values()))
        self.assertGreaterEqual(summe["unvollstaendig"], 3)
        self.assertGreaterEqual(summe["veraltet"], 1)

    def test_befunde_je_art_begrenzt(self):
        with self.settings(ERP_ENGPASSRADAR_MAX_BEFUNDE_JE_ART=1):
            z = self.zeilen()["ERTX-MAT"]
        self.assertEqual(len(self.befunde(z, services.MATERIAL)), 1)
        self.assertEqual(z["weitere"], {"Material": 1})


class FilterTests(Basis):
    def test_zeitraum(self):
        nummern = set(self.zeilen(bis=MONTAG))
        self.assertIn("ERTX-TER", nummern)          # überfällig – immer dabei
        self.assertNotIn("ERTX-OK", nummern)        # beginnt erst morgen
        self.assertNotIn("ERTX-MAT", nummern)
        f = services.RadarFilter(von=tag(5), bis=MONTAG).begrenzt()
        self.assertEqual((f.von, f.bis), (MONTAG, tag(5)))
        f = services.RadarFilter(von=MONTAG, bis=tag(400)).begrenzt()
        self.assertEqual(f.bis, tag(90))

    def test_linie(self):
        self.assertEqual(set(self.zeilen(linie_id=self.linie.pk)), {"ERTX-KAP"})
        self.assertEqual(set(self.zeilen(linie_id=self.linie2.pk)), set())

    def test_auftragssuche(self):
        self.assertEqual(set(self.zeilen(auftrag="ERTX-TER")), {"ERTX-TER"})
        self.assertEqual(set(self.zeilen(auftrag="Radar-Gehäuse")), {"ERTX-ENT"})

    def test_ursache_schwere_meine_und_alle(self):
        erg = self.auswerten()
        standard = {z["nummer"] for z in services.filtern(erg)}
        self.assertNotIn("ERTX-OK", standard)
        self.assertIn("ERTX-OHN", standard)                 # nur Datenhinweis – trotzdem sichtbar
        self.assertIn("ERTX-OK", {z["nummer"] for z in services.filtern(erg, alle=True)})
        self.assertEqual({z["nummer"] for z in services.filtern(erg, ursache=services.MATERIAL)}, {"ERTX-MAT"})
        self.assertEqual({z["nummer"] for z in services.filtern(erg, ursache=services.FREIGABE)}, {"ERTX-ENT"})
        kritisch = {z["nummer"] for z in services.filtern(erg, schwere=services.KRITISCH)}
        self.assertTrue({"ERTX-MAT", "ERTX-KAP", "ERTX-TER", "ERTX-PLN", "ERTX-ENT"} <= kritisch)
        self.assertNotIn("ERTX-OHN", kritisch)
        # „nur meine“: Ersteller (erika) bzw. Zuständiger des Kundenauftrags (otto)
        self.assertEqual({z["nummer"] for z in services.filtern(erg, user=self.erika, nur_meine=True)}, {"ERTX-KAP"})
        self.assertEqual({z["nummer"] for z in services.filtern(erg, user=self.otto, nur_meine=True)}, {"ERTX-KAP"})

    def test_formular(self):
        form = FilterForm({"von": "2027-03-10", "bis": "2027-03-01"})
        self.assertFalse(form.is_valid())
        self.assertIn("„Bis“ darf nicht vor „Von“ liegen.", form.errors["bis"])
        f = form.radar_filter(MONTAG)
        self.assertEqual((f.von, f.bis), (MONTAG, tag(14)))   # ungültig → Standardzeitraum
        form = FilterForm({"von": "2027-03-01", "bis": "2027-12-31"})
        self.assertFalse(form.is_valid())
        form = FilterForm({"von": "2027-03-01", "bis": "2027-03-05", "linie": self.linie.pk, "auftrag": " ERTX "})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.radar_filter(MONTAG), services.RadarFilter(MONTAG, tag(4), self.linie.pk, "ERTX"))


class NurLesendTests(Basis):
    def test_auswertung_schreibt_nichts(self):
        vorher = list(Fertigungsauftrag.objects.filter(nummer__startswith=SUCHE)
                      .values_list("nummer", "status", "plan_start", "plan_ende", "terminiert_am"))
        belegungen = list(Belegung.objects.values_list("pk", "datum", "minuten"))
        with CaptureQueriesContext(connection) as ctx:
            self.auswerten()
            self.auswerten(linie_id=self.linie.pk)
        schreibend = [q["sql"] for q in ctx.captured_queries
                      if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
        self.assertEqual(schreibend, [])
        self.assertEqual(vorher, list(Fertigungsauftrag.objects.filter(nummer__startswith=SUCHE)
                                      .values_list("nummer", "status", "plan_start", "plan_ende", "terminiert_am")))
        self.assertEqual(belegungen, list(Belegung.objects.values_list("pk", "datum", "minuten")))

    @override_settings(ERP_ENGPASSRADAR_CACHE_SEKUNDEN=0)
    def test_ansicht_schreibt_keine_fachdaten_und_hat_keine_post_aktion(self):
        self.client.force_login(User.objects.get(username="meister"))
        self.client.get("/engpassradar/")
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(f"/engpassradar/?von=2027-03-01&bis=2027-03-15&auftrag={SUCHE}")
        self.assertEqual(r.status_code, 200)
        schreibend = [q["sql"] for q in ctx.captured_queries
                      if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
                      and "django_session" not in q["sql"]]
        self.assertEqual(schreibend, [])
        inhalt = r.content.decode().split("<main", 1)[1].split("</main>", 1)[0]
        self.assertNotIn('method="post"', inhalt)       # Kopfzeile (Abmelden) ausgenommen


class AnsichtTests(Basis):
    URL = f"/engpassradar/?von=2027-03-01&bis=2027-03-15&auftrag={SUCHE}"

    def test_anonym_und_ohne_recht(self):
        r = self.client.get("/engpassradar/")
        self.assertEqual(r.status_code, 302)
        self.client.force_login(self._benutzer("fremd", {"stammdaten": ["lesen"]}))
        self.assertEqual(self.client.get("/engpassradar/").status_code, 403)

    def test_uebersicht_mit_ursache_quelle_und_hinweisen(self):
        self.client.force_login(User.objects.get(username="meister"))
        r = self.client.get(self.URL)
        self.assertEqual(r.status_code, 200)
        for text in ("ERTX-MAT", "ERTX-KAP", "kein freier Lagerbestand gebucht", "Kapazitätskonflikt",
                     "Störmeldung SM-ERTX-1 (Instandhaltung)", "Kein Endtermin hinterlegt", "unvollständig"):
            self.assertContains(r, text)
        self.assertNotContains(r, "ERTX-OK")
        self.assertContains(self.client.get(self.URL + "&alle=on"), "ERTX-OK")
        r = self.client.get(self.URL + "&ursache=FREIGABE")
        self.assertContains(r, "ERTX-ENT")
        self.assertNotContains(r, "ERTX-MAT")
        r = self.client.get("/engpassradar/?von=2027-03-10&bis=2027-03-01")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "darf nicht vor")

    def test_verweise_nur_mit_recht_im_zielmodul(self):
        nur_radar = self._benutzer("radar", {"engpassradar": ["lesen"]})
        self.client.force_login(nur_radar)
        r = self.client.get(self.URL)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "ERTX-MAT")
        self.assertNotContains(r, f'href="/produktion/{self.fa_mat.pk}/"')
        self.assertNotContains(r, "/lager/")
        cache.clear()
        mit_lager = self._benutzer("radarlager", {"engpassradar": ["lesen"], "lager": ["lesen"]})
        self.client.force_login(mit_lager)
        self.assertContains(self.client.get(self.URL), "/lager/")

    def test_keine_personendaten(self):
        self.client.force_login(User.objects.get(username="meister"))
        r = self.client.get(self.URL + "&alle=on")
        for name in ("Erika", "Musterfrau", "Otto", "Normalverbraucher"):
            self.assertNotContains(r, name)
        self.client.force_login(self.erika)
        modulrechte_setzen(self.erika, {"engpassradar": ["lesen"]})
        r = self.client.get(self.URL + "&meine=on")
        self.assertContains(r, "ERTX-KAP")
        self.assertNotContains(r, "ERTX-MAT")

    def test_cache_und_neu_berechnen(self):
        self.client.force_login(User.objects.get(username="meister"))
        self.assertNotContains(self.client.get(self.URL + "&alle=on"), "ERTX-NEU")
        self._fa("ERTX-NEU", starttermin=date(2027, 3, 2), termin=date(2027, 3, 12))
        self.assertNotContains(self.client.get(self.URL + "&alle=on"), "ERTX-NEU")       # aus dem Cache
        self.assertContains(self.client.get(self.URL + "&alle=on&neu=1"), "ERTX-NEU")


class BudgetTests(Basis):
    def _anzahl(self):
        with CaptureQueriesContext(connection) as ctx:
            self.auswerten()
        return len(ctx.captured_queries)

    def test_abfragen_konstant_bei_mehr_auftraegen(self):
        vorher = self._anzahl()
        for i in range(4):
            fa = self._fa(f"ERTX-X{i}", termin=tag(9), plan_start=lokal(tag(1), 6), plan_ende=lokal(tag(2), 14),
                          terminiert_am=JETZT)
            ag = FAArbeitsgang.objects.create(auftrag=fa, position=10, bezeichnung="Mehr", arbeitsplatz=self.ap)
            Belegung.objects.create(arbeitsgang=ag, arbeitsplatz=self.ap, datum=tag(1), minuten=30)
            FAMaterial.objects.create(auftrag=fa, position=10, artikel=self.m2, soll_menge=1)
        self.assertEqual(self._anzahl(), vorher)
        self.assertLessEqual(vorher, BUDGET_QUERIES_LISTE)

    @override_settings(ERP_ENGPASSRADAR_CACHE_SEKUNDEN=0)
    def test_ansicht_im_budget(self):
        self.client.force_login(User.objects.get(username="meister"))
        self.client.get("/engpassradar/")
        for url in (AnsichtTests.URL, AnsichtTests.URL + "&alle=on", "/engpassradar/?alle=on"):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE, url)

    def test_max_auftraege(self):
        with self.settings(ERP_ENGPASSRADAR_MAX_AUFTRAEGE=3):
            erg = self.auswerten()
        self.assertEqual(erg["geprueft"], 3)
        self.assertTrue(erg["abgeschnitten"])


class RegistrierungTests(Basis):
    def test_modul_und_profile(self):
        m = Modul.objects.get(code="engpassradar")
        self.assertEqual((m.name, m.url_name), ("Engpassradar", "engpassradar:index"))
        for profil in ("Produktion", "Fertigungsleitung", "Vertrieb"):
            self.assertEqual(list(PROFILE[profil][1]["engpassradar"]), ["lesen"], profil)
        self.assertNotIn("engpassradar", PROFILE["Terminal"][1])
        self.assertTrue(hat_recht(User.objects.get(username="meister"), "engpassradar"))
        self.assertFalse(hat_recht(User.objects.get(username="meister"), "engpassradar", "anlegen"))
