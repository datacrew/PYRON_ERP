"""Tests Werkzeug- und Vorrichtungsverwaltung (P6 D2): Anlage mit Nummernkreis, Reservierung und Überschneidung
(Geschäftslogik und Datenbank-Trigger), Ausgabe/Umsetzung/Rückgabe mit Protokoll, Prüffristen und Standzeit aus der
Instandhaltung (maßgeblich, nur gelesen), Störmeldung, Sperre und Ausmusterung, Verfügbarkeit, Oberfläche, Rechte,
Abfragebudget und Registrierung (Modul/Profile)."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.core.models import Modul
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import hat_recht
from apps.core.profile import PROFILE
from apps.instandhaltung.models import Stoermeldung, Wartungsplan, Zaehler, Zaehlerstand
from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz, Artikel, Einheit, Steuersatz

from . import services
from .models import Reservierung, Werkzeug, Werkzeugprotokoll, WZFehler

User = get_user_model()
A = Werkzeugprotokoll.Aktion
RS = Reservierung.Status


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.meister = User.objects.get(username="meister")
        stk, ust = Einheit.objects.get(code="Stk"), Steuersatz.objects.get(code="UST19")
        cls.ap1 = Arbeitsplatz.objects.create(code="WT-AP1", bezeichnung="Presse 1")
        cls.ap2 = Arbeitsplatz.objects.create(code="WT-AP2", bezeichnung="Presse 2")
        art = Artikel.objects.create(artikelnummer="WT-A1", bezeichnung="Halter", art=Artikel.Art.FERTIGARTIKEL,
                                     einheit=stk, steuersatz=ust)
        cls.fa = Fertigungsauftrag.objects.create(nummer="WT-FA1", artikel=art, menge=100,
                                                  status=Fertigungsauftrag.Status.FREIGEGEBEN)
        cls.ag = FAArbeitsgang.objects.create(auftrag=cls.fa, position=10, bezeichnung="Stanzen", arbeitsplatz=cls.ap1)
        cls.heute = timezone.localdate()

    def setUp(self):
        self.w = services.werkzeug_anlegen(bezeichnung="Stanzwerkzeug Halter", art=Werkzeug.Art.WERKZEUG,
                                           benutzer=self.meister)

    def reservieren(self, w=None, von=0, bis=2, **kw):
        kw.setdefault("auftrag", self.fa)
        kw.setdefault("arbeitsgang", self.ag)
        r, _ = services.reservieren(w or self.w, von=self.heute + timedelta(days=von),
                                    bis=self.heute + timedelta(days=bis), benutzer=self.meister, **kw)
        return r


class AnlageTest(Basis):
    def test_nummernkreis_und_protokoll(self):
        self.assertTrue(self.w.nummer.startswith("WZ-"))
        self.assertEqual(len(self.w.nummer), 8)
        w2 = services.werkzeug_anlegen(bezeichnung="Bohrvorrichtung", art=Werkzeug.Art.VORRICHTUNG)
        self.assertEqual(int(w2.nummer[3:]), int(self.w.nummer[3:]) + 1)
        self.assertEqual((self.w.ort, self.w.zustand, self.w.status), ("LAGER", "GUT", "AKTIV"))
        self.assertEqual(self.w.protokoll.get().aktion, A.ANGELEGT)

    def test_eigene_nummer_eindeutig(self):
        services.werkzeug_anlegen(bezeichnung="Kundenform", nummer="FORM-1")
        with self.assertRaises(WZFehler):
            services.werkzeug_anlegen(bezeichnung="Doppelt", nummer="FORM-1")

    def test_stammdaten_aendern_protokolliert(self):
        services.werkzeug_aendern(self.w, bezeichnung="Stanzwerkzeug Halter V2", standmenge=Decimal("1000"),
                                  benutzer=self.meister)
        self.w.refresh_from_db()
        self.assertEqual(self.w.bezeichnung, "Stanzwerkzeug Halter V2")
        self.assertTrue(self.w.protokoll.filter(aktion=A.GEAENDERT).exists())


class ReservierungTest(Basis):
    def test_reservierung_und_ueberschneidung(self):
        r = self.reservieren()
        self.assertEqual((r.status, r.arbeitsplatz, r.bezug_text), (RS.RESERVIERT, self.ap1, "WT-FA1 / AG 10"))
        with self.assertRaises(WZFehler):
            self.reservieren(von=1, bis=4)
        anschluss = self.reservieren(von=3, bis=4)
        self.assertEqual(anschluss.status, RS.RESERVIERT)

    def test_trigger_verhindert_ueberschneidung(self):
        self.reservieren()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Reservierung.objects.create(werkzeug=self.w, zweck="direkt", von=self.heute + timedelta(days=1),
                                        bis=self.heute + timedelta(days=5))

    def test_ohne_auftrag_zweck_pflicht(self):
        with self.assertRaises(WZFehler):
            services.reservieren(self.w, von=self.heute, bis=self.heute)
        r, _ = services.reservieren(self.w, von=self.heute, bis=self.heute, zweck="Musterteile")
        self.assertEqual(r.bezug_text, "Musterteile")

    def test_aendern_und_stornieren(self):
        r = self.reservieren()
        services.reservierung_aendern(r, von=self.heute, bis=self.heute + timedelta(days=5), benutzer=self.meister)
        r.refresh_from_db()
        self.assertEqual(r.bis, self.heute + timedelta(days=5))
        with self.assertRaises(WZFehler):
            services.reservierung_stornieren(r, "")
        services.reservierung_stornieren(r, "Auftrag verschoben", benutzer=self.meister)
        self.assertEqual(r.status, RS.STORNIERT)
        self.assertEqual(list(self.w.protokoll.values_list("aktion", flat=True)),
                         [A.RES_STORNIERT, A.RES_GEAENDERT, A.RESERVIERT, A.ANGELEGT])
        # nach Storno ist der Zeitraum wieder frei
        self.reservieren()

    def test_reservierung_trotz_frist_mit_hinweis(self):
        Wartungsplan.objects.create(code="WT-P1", bezeichnung="Prüfung", werkzeug=self.w, intervall_wert=12,
                                    beginn=self.heute - timedelta(days=1))
        r, hinweise = services.reservieren(self.w, von=self.heute, bis=self.heute, zweck="Versuch")
        self.assertEqual(r.status, RS.RESERVIERT)
        self.assertTrue(any("frist überschritten" in h for h in hinweise))

    def test_gesperrtes_werkzeug_nicht_reservierbar(self):
        services.sperren(self.w, "Riss")
        with self.assertRaises(WZFehler):
            self.reservieren()


class EinsatzTest(Basis):
    def test_ausgabe_umsetzung_rueckgabe(self):
        r = self.reservieren()
        w = services.ausgeben(self.w, reservierung=r, benutzer=self.meister)
        r.refresh_from_db()
        self.assertEqual((w.ort, w.ort_arbeitsplatz, w.ort_reservierung), ("ARBEITSPLATZ", self.ap1, r))
        self.assertEqual(r.status, RS.AUSGEGEBEN)
        w = services.umsetzen(w, arbeitsplatz=self.ap2, text="Presse 1 belegt", benutzer=self.meister)
        self.assertEqual(w.ort_arbeitsplatz, self.ap2)
        w = services.zurueckgeben(w, zustand=Werkzeug.Zustand.VERSCHLEISS, text="Grat", benutzer=self.meister)
        r.refresh_from_db()
        self.assertEqual((w.ort, w.zustand, r.status), ("LAGER", "VERSCHLEISS", RS.ERLEDIGT))
        p = w.protokoll.get(aktion=A.RUECKGABE)
        self.assertEqual((p.zustand_vorher, p.zustand_nachher, p.ort_vorher), ("GUT", "VERSCHLEISS",
                                                                               "WT-AP2 Presse 2"))
        self.assertTrue(p.ort_nachher.startswith("Lager"))
        self.assertEqual(p.reservierung, r)
        self.assertEqual(list(w.protokoll.values_list("aktion", flat=True)),
                         [A.RUECKGABE, A.UMSETZUNG, A.AUSGABE, A.RESERVIERT, A.ANGELEGT])

    def test_ausgabe_ohne_reservierung_bei_fremder_reservierung_gesperrt(self):
        self.reservieren()
        with self.assertRaises(WZFehler):
            services.ausgeben(self.w, arbeitsplatz=self.ap2)

    def test_ausgabe_ohne_reservierung_braucht_arbeitsplatz(self):
        with self.assertRaises(WZFehler):
            services.ausgeben(self.w)
        w = services.ausgeben(self.w, arbeitsplatz=self.ap2)
        self.assertEqual(w.ort_text, "WT-AP2 Presse 2")
        with self.assertRaises(WZFehler):
            services.ausgeben(w, arbeitsplatz=self.ap1)

    def test_defektes_werkzeug_nicht_ausgeben(self):
        services.zustand_setzen(self.w, Werkzeug.Zustand.DEFEKT, "Bruch")
        with self.assertRaises(WZFehler) as ctx:
            services.ausgeben(self.w, arbeitsplatz=self.ap1)
        self.assertIn("Defekt", str(ctx.exception))

    def test_extern_und_zurueck(self):
        w = services.extern_uebergeben(self.w, ort_extern="Härterei Muster", zustand=Werkzeug.Zustand.REPARATUR)
        self.assertEqual((w.ort, w.ort_text), ("EXTERN", "Extern: Härterei Muster"))
        w = services.zurueckgeben(w, zustand=Werkzeug.Zustand.GUT)
        self.assertEqual((w.ort, w.zustand), ("LAGER", "GUT"))


class InstandhaltungTest(Basis):
    """Prüffristen und Standzeit bleiben in der Instandhaltung maßgeblich."""

    def test_ueberschrittene_frist_sperrt_ausgabe(self):
        Wartungsplan.objects.create(code="WT-P2", bezeichnung="Jahresprüfung", werkzeug=self.w, intervall_wert=12,
                                    beginn=self.heute - timedelta(days=3))
        info = services.wartungsinfo([self.w])[self.w.pk]
        self.assertTrue(info.frist_ueberschritten)
        self.assertEqual(info.ampel, "rot")
        with self.assertRaises(WZFehler) as ctx:
            services.ausgeben(self.w, arbeitsplatz=self.ap1)
        self.assertIn("frist überschritten", str(ctx.exception))

    def test_frist_bald_nur_hinweis(self):
        Wartungsplan.objects.create(code="WT-P3", bezeichnung="Prüfung", werkzeug=self.w, intervall_wert=12,
                                    beginn=self.heute + timedelta(days=5))
        info = services.wartungsinfo([self.w])[self.w.pk]
        self.assertEqual((info.frist_bald, info.ampel, info.naechste_frist),
                         (True, "gelb", self.heute + timedelta(days=5)))
        services.ausgeben(self.w, arbeitsplatz=self.ap1)

    def test_nutzung_auf_standzeitzaehler(self):
        services.werkzeug_aendern(self.w, standmenge=Decimal("1000"))
        z = Zaehler.objects.create(bezeichnung="Hübe", einheit=Zaehler.Einheit.STUECK, werkzeug=self.w)
        w = services.ausgeben(self.w, arbeitsplatz=self.ap1)
        w = services.zurueckgeben(w, nutzung=Decimal("600"))
        z.refresh_from_db()
        self.assertEqual(z.stand, Decimal("600"))
        self.assertEqual(Zaehlerstand.objects.get(zaehler=z).quelle, Zaehlerstand.Quelle.WERKZEUG)
        self.assertEqual(w.protokoll.get(aktion=A.NUTZUNG).menge, Decimal("600"))
        self.assertEqual(services.wartungsinfo([w])[w.pk].standzeit_prozent, Decimal("60"))
        w = services.ausgeben(w, arbeitsplatz=self.ap1)
        w = services.zurueckgeben(w, nutzung=Decimal("400"))
        info = services.wartungsinfo([w])[w.pk]
        self.assertTrue(info.standmenge_erreicht)
        with self.assertRaises(WZFehler):
            services.ausgeben(w, arbeitsplatz=self.ap1)

    def test_nutzung_ohne_zaehler_fehler_ohne_teilbuchung(self):
        w = services.ausgeben(self.w, arbeitsplatz=self.ap1)
        with self.assertRaises(WZFehler):
            services.zurueckgeben(w, nutzung=Decimal("5"))
        w.refresh_from_db()
        self.assertEqual(w.ort, "ARBEITSPLATZ")

    def test_stoermeldung_in_instandhaltung(self):
        services.stoerung_melden(self.w, "Stempel ausgebrochen", benutzer=self.meister)
        m = Stoermeldung.objects.get(werkzeug=self.w)
        self.assertIn(self.w.nummer, m.objekt_text)
        self.assertEqual(services.wartungsinfo([self.w])[self.w.pk].offene_stoerungen, 1)
        self.assertTrue(self.w.protokoll.filter(aktion=A.STOERUNG).exists())

    def test_rueckgabe_mit_stoerung(self):
        w = services.ausgeben(self.w, arbeitsplatz=self.ap1)
        services.zurueckgeben(w, zustand=Werkzeug.Zustand.DEFEKT, text="Matrize gebrochen", stoerung=True)
        self.assertEqual(Stoermeldung.objects.filter(werkzeug=self.w).count(), 1)

    def test_wartungsinfo_feste_abfragen(self):
        weitere = [services.werkzeug_anlegen(bezeichnung=f"W{i}") for i in range(5)]
        for w in weitere:
            Wartungsplan.objects.create(code=f"WT-X{w.pk}", bezeichnung="P", werkzeug=w, intervall_wert=1)
        with CaptureQueriesContext(connection) as ctx:
            services.wartungsinfo([self.w, *weitere])
        self.assertLessEqual(len(ctx.captured_queries), 4)


class StatusTest(Basis):
    def test_sperren_entsperren(self):
        services.sperren(self.w, "Riss in der Matrize", benutzer=self.meister)
        self.w.refresh_from_db()
        self.assertEqual((self.w.status, self.w.sperrgrund), ("GESPERRT", "Riss in der Matrize"))
        services.entsperren(self.w)
        self.w.refresh_from_db()
        self.assertEqual(self.w.status, "AKTIV")

    def test_ausmustern_nur_im_lager_ohne_reservierung(self):
        r = self.reservieren()
        with self.assertRaises(WZFehler):
            services.ausmustern(self.w, "verschlissen")
        services.reservierung_stornieren(r, "entfällt")
        services.ausmustern(self.w, "verschlissen", benutzer=self.meister)
        self.w.refresh_from_db()
        self.assertEqual(self.w.status, "AUSGEMUSTERT")
        with self.assertRaises(WZFehler):
            services.entsperren(self.w)

    def test_uebersicht(self):
        w2 = services.werkzeug_anlegen(bezeichnung="Form")
        services.ausgeben(w2, arbeitsplatz=self.ap1)
        w3 = services.werkzeug_anlegen(bezeichnung="Vorrichtung")
        services.sperren(w3, "Prüfung")
        k = services.uebersicht()
        self.assertEqual((k["im_einsatz"], k["gesperrt"]), (1, 1))
        self.assertGreaterEqual(k["gesamt"], 3)

    def test_verfuegbarkeit(self):
        w2 = services.werkzeug_anlegen(bezeichnung="Ersatzwerkzeug")
        self.reservieren()
        zeilen = {w.pk: frei for w, _i, _r, frei in services.verfuegbarkeit(
            [self.w, w2], self.heute, self.heute + timedelta(days=1))}
        self.assertEqual(zeilen, {self.w.pk: False, w2.pk: True})
        zeilen = {w.pk: frei for w, _i, _r, frei in services.verfuegbarkeit(
            [self.w], self.heute + timedelta(days=5), self.heute + timedelta(days=6))}
        self.assertTrue(zeilen[self.w.pk])


class TriggerTest(Basis):
    def test_protokoll_unveraenderlich(self):
        p = self.w.protokoll.get()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Werkzeugprotokoll.objects.filter(pk=p.pk).update(text="manipuliert")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Werkzeugprotokoll.objects.filter(pk=p.pk).delete()

    def test_werkzeug_nicht_loeschbar_nummer_fest(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            Werkzeug.objects.filter(pk=self.w.pk).delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Werkzeug.objects.filter(pk=self.w.pk).update(nummer="WZ-99999")

    def test_ausgemustert_endgueltig(self):
        services.ausmustern(self.w, "Ende")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Werkzeug.objects.filter(pk=self.w.pk).update(status="AKTIV")

    def test_abgeschlossene_reservierung_fest(self):
        r = self.reservieren()
        services.reservierung_stornieren(r, "entfällt")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Reservierung.objects.filter(pk=r.pk).update(status=RS.RESERVIERT)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Reservierung.objects.filter(pk=r.pk).delete()

    def test_pflicht_trigger_vorhanden(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        with connection.cursor() as cur:
            cur.execute("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'wz_%%'")
            vorhanden = {r[0] for r in cur.fetchall()}
        for name in ("wz_werkzeug_schutz", "wz_reservierung_schutz", "wz_protokoll_unveraenderlich"):
            self.assertIn(name, PFLICHT_TRIGGER)
            self.assertIn(name, vorhanden)


class OberflaecheTest(Basis):
    def test_seiten_meister(self):
        r = self.reservieren()
        self.client.force_login(self.meister)
        for url in ("/werkzeuge/", "/werkzeuge/?status=alle", "/werkzeuge/verfuegbarkeit/",
                    "/werkzeuge/verfuegbarkeit/?auftrag=WT-FA1", "/werkzeuge/reservierungen/",
                    "/werkzeuge/protokoll/", "/werkzeuge/neu/", f"/werkzeuge/{self.w.pk}/",
                    f"/werkzeuge/{self.w.pk}/bearbeiten/", f"/werkzeuge/{self.w.pk}/reservieren/?auftrag=WT-FA1",
                    f"/werkzeuge/reservierungen/{r.pk}/", f"/produktion/auftraege/{self.fa.pk}/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get(f"/produktion/auftraege/{self.fa.pk}/"), self.w.nummer)

    def test_scan_oeffnet_detail(self):
        self.client.force_login(self.meister)
        resp = self.client.get(f"/werkzeuge/?q={self.w.nummer}&scan=1")
        self.assertRedirects(resp, f"/werkzeuge/{self.w.pk}/")

    def test_anlegen_reservieren_ausgeben_per_oberflaeche(self):
        self.client.force_login(self.meister)
        resp = self.client.post("/werkzeuge/neu/", {"bezeichnung": "Biegevorrichtung", "art": "VORRICHTUNG"})
        w = Werkzeug.objects.get(bezeichnung="Biegevorrichtung")
        self.assertRedirects(resp, f"/werkzeuge/{w.pk}/")
        heute = self.heute.isoformat()
        resp = self.client.post(f"/werkzeuge/{w.pk}/reservieren/", {"auftrag": "WT-FA1", "ag_position": 10,
                                                                    "von": heute, "bis": heute})
        self.assertRedirects(resp, f"/werkzeuge/{w.pk}/")
        r = w.reservierungen.get()
        self.assertEqual((r.auftrag, r.arbeitsgang, r.arbeitsplatz), (self.fa, self.ag, self.ap1))
        self.client.post(f"/werkzeuge/{w.pk}/aktion/ausgeben/", {"ausgeben-reservierung": r.pk,
                                                                 "ausgeben-arbeitsplatz": ""})
        w.refresh_from_db()
        self.assertEqual(w.ort_arbeitsplatz, self.ap1)
        self.client.post(f"/werkzeuge/{w.pk}/aktion/zurueckgeben/", {"zurueckgeben-zustand": "VERSCHLEISS"})
        w.refresh_from_db()
        self.assertEqual((w.ort, w.zustand), ("LAGER", "VERSCHLEISS"))
        self.client.post(f"/werkzeuge/{w.pk}/aktion/sperren/", {"grund-grund": "Prüfen"})
        w.refresh_from_db()
        self.assertEqual(w.status, "GESPERRT")

    def test_rechte(self):
        terminal, gast = User.objects.get(username="terminal"), User.objects.get(username="gast")
        produktion, leitung = User.objects.get(username="produktion"), User.objects.get(username="leitung")
        self.client.force_login(terminal)
        self.assertEqual(self.client.get("/werkzeuge/").status_code, 403)
        self.client.force_login(gast)
        self.assertEqual(self.client.get(f"/werkzeuge/{self.w.pk}/").status_code, 200)
        self.assertEqual(self.client.get("/werkzeuge/neu/").status_code, 403)
        self.assertEqual(self.client.post(f"/werkzeuge/{self.w.pk}/aktion/zustand/",
                                          {"zustand-zustand": "DEFEKT"}).status_code, 403)
        self.client.force_login(produktion)
        self.assertEqual(self.client.post(f"/werkzeuge/{self.w.pk}/aktion/sperren/",
                                          {"grund-grund": "x"}).status_code, 403)
        self.w.refresh_from_db()
        self.assertEqual(self.w.status, "AKTIV")
        self.assertTrue(hat_recht(produktion, "werkzeuge", "aendern"))
        self.assertTrue(hat_recht(leitung, "werkzeuge", "freigeben"))
        self.assertFalse(hat_recht(leitung, "werkzeuge", "aendern"))

    def test_abfragebudget(self):
        for i in range(8):
            w = services.werkzeug_anlegen(bezeichnung=f"Budget {i}")
            Wartungsplan.objects.create(code=f"WT-B{i}", bezeichnung="P", werkzeug=w, intervall_wert=6)
            services.reservieren(w, von=self.heute, bis=self.heute, zweck="Budget")
        self.client.force_login(self.meister)
        for url in ("/werkzeuge/", "/werkzeuge/?status=alle", "/werkzeuge/verfuegbarkeit/",
                    "/werkzeuge/reservierungen/", "/werkzeuge/reservierungen/?status=alle", "/werkzeuge/protokoll/"):
            self.client.get(url)
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE, url)

    def test_modul_und_profile(self):
        m = Modul.objects.get(code="werkzeuge")
        self.assertEqual((m.name, m.url_name), ("Werkzeugverwaltung", "werkzeuge:index"))
        self.assertEqual(list(PROFILE["Fertigungsleitung"][1]["werkzeuge"]), ["lesen", "anlegen", "aendern",
                                                                             "freigeben"])
        self.assertEqual(list(PROFILE["Instandhaltung"][1]["werkzeuge"]), ["lesen", "anlegen", "aendern",
                                                                          "freigeben"])
        self.assertEqual(list(PROFILE["Produktion"][1]["werkzeuge"]), ["lesen", "anlegen", "aendern"])
        self.assertEqual(list(PROFILE["Lagerist"][1]["werkzeuge"]), ["lesen", "anlegen", "aendern"])
        self.assertEqual(list(PROFILE["Arbeitsvorbereitung"][1]["werkzeuge"]), ["lesen", "anlegen"])
        self.assertEqual(list(PROFILE["Leitung"][1]["werkzeuge"]), ["lesen", "freigeben"])
        for profil in ("Terminal", "Hallenmonitor", "Betriebsrat"):
            self.assertNotIn("werkzeuge", PROFILE[profil][1])
