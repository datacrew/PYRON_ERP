"""Tests Instandhaltung (P5 E3): Fälligkeitsberechnung (zeit-/zählerbasiert, „was zuerst eintritt“, Vorlauf),
Auftragserzeugung per Job/Zeitplan, Kapazitätswirkung (Ausfallzeit anlegen/kürzen/löschen), Ersatzteilentnahme aus
dem Lager, Wartungsnachweis (SHA-256) und GoBD-Trigger, Rechte (Melden getrennt von Planen), API, Query-Budget.
Schnelles Setup ohne Demodaten: Grunddaten, ein Arbeitsplatz, ein Ersatzteil mit Lagerbestand."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.jobs import queue
from apps.jobs.models import Job, Zeitplan
from apps.lager import services as lager
from apps.lager.models import Bestandsart, Lagerbewegung, Lagerort
from apps.produktion import kalender as K
from apps.produktion.models import Ausfallzeit
from apps.stammdaten.models import Arbeitsplatz, Artikel, Einheit, Steuersatz

from . import services as S
from .models import (Ersatzteilentnahme, IHFehler, IHProtokoll, Prioritaet, Stoermeldung, Wartungsauftrag,
                     Wartungsplan, Zaehler, Zaehlerstand, sha256)

D = Decimal
St = Wartungsauftrag.Status


def montag_nach(tag):
    return tag + timedelta(days=(7 - tag.weekday()) % 7 or 7)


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

        cls.ih = benutzer("ih_planer", "Instandhaltung")
        cls.werker = benutzer("ih_werker", "Terminal")
        cls.produktion = benutzer("ih_prod", "Produktion")
        cls.leitung = benutzer("ih_leitung", "Leitung")
        cls.leser = benutzer("ih_leser", "Nur Lesen")
        cls.gast = benutzer("ih_gast")
        cls.ap = Arbeitsplatz.objects.create(code="IH-CNC", bezeichnung="CNC-Fräse")
        cls.lager = Lagerort.objects.create(code="IH-ET", bezeichnung="Ersatzteillager")
        cls.teil = Artikel.objects.create(artikelnummer="ET-100", bezeichnung="Hydraulikfilter", art="ROHSTOFF",
                                          einheit=Einheit.objects.get(code="Stk"),
                                          steuersatz=Steuersatz.objects.get(code="UST19"), einkaufspreis=D("12.50"))
        lager.buchen(Lagerbewegung.Art.ZUGANG, cls.teil, 10, nach=(cls.lager, None, Bestandsart.FREI),
                     preis=D("12.50"))
        cls.heute = timezone.localdate()

    def plan(self, **kw):
        daten = {"code": "WP-1", "bezeichnung": "Ölwechsel", "arbeitsplatz": self.ap, "intervall_wert": 3,
                 "intervall_einheit": Wartungsplan.Einheit.MONATE, "beginn": self.heute, "vorlauf_tage": 7,
                 "taetigkeiten": "Öl ablassen\nFilter tauschen"}
        daten.update(kw)
        return Wartungsplan.objects.create(**daten)

    def zaehler(self, stand=0):
        return Zaehler.objects.create(bezeichnung="Spindelstunden", arbeitsplatz=self.ap, stand=stand)

    def auftrag(self, **kw):
        return S.auftrag_anlegen(titel=kw.pop("titel", "Prüfung"), arbeitsplatz=kw.pop("arbeitsplatz", self.ap),
                                 benutzer=self.ih, **kw)

    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()


class FaelligkeitTests(Basis):
    def test_zeitbasiert_mit_vorlauf_und_folgeintervall(self):
        p = self.plan(beginn=self.heute + timedelta(days=10))
        self.assertFalse(S.faelligkeit(p, self.heute).faellig)               # 10 Tage > 7 Tage Vorlauf
        f = S.faelligkeit(p, self.heute + timedelta(days=3))
        self.assertTrue(f.faellig)
        self.assertEqual(f.datum, self.heute + timedelta(days=10))
        p.letzte_ausfuehrung = self.heute
        self.assertEqual(S.faelligkeit(p, self.heute).datum, S.monate_addieren(self.heute, 3))

    def test_monatsende_wird_korrekt_gekappt(self):
        from datetime import date
        self.assertEqual(S.monate_addieren(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(S.intervall_addieren(date(2026, 1, 1), 2, Wartungsplan.Einheit.WOCHEN), date(2026, 1, 15))
        self.assertEqual(S.monate_addieren(date(2028, 2, 29), 12), date(2029, 2, 28))

    def test_zaehlerbasiert_mit_vorlauf(self):
        z = self.zaehler(stand=D("450"))
        p = self.plan(intervall_wert=None, zaehler=z, intervall_zaehler=D("500"), vorlauf_zaehler=D("25"),
                      letzter_zaehlerstand=D("0"))
        self.assertFalse(S.faelligkeit(p, self.heute).faellig)
        S.zaehler_ablesen(z, D("480"), benutzer=self.werker)
        p.refresh_from_db()
        f = S.faelligkeit(p, self.heute)
        self.assertTrue(f.zaehler_faellig)
        self.assertEqual(f.stand, D("500"))
        self.assertIn("Zählerstand", f.grund)

    def test_was_zuerst_eintritt(self):
        z = self.zaehler(stand=D("10"))
        p = self.plan(beginn=self.heute + timedelta(days=60), zaehler=z, intervall_zaehler=D("100"),
                      letzter_zaehlerstand=D("0"))
        self.assertFalse(S.faelligkeit(p, self.heute).faellig)
        S.zaehler_ablesen(z, D("100"), benutzer=self.ih)
        p.refresh_from_db()
        f = S.faelligkeit(p, self.heute)
        self.assertTrue(f.faellig)
        self.assertTrue(f.zaehler_faellig)
        self.assertFalse(f.zeit_faellig)
        self.assertTrue(S.faelligkeit(p, self.heute + timedelta(days=55)).zeit_faellig)

    def test_zaehler_darf_nicht_sinken(self):
        z = self.zaehler(stand=D("100"))
        with self.assertRaisesMessage(IHFehler, "nicht kleiner"):
            S.zaehler_ablesen(z, D("99"))
        self.assertEqual(Zaehlerstand.objects.filter(zaehler=z).count(), 0)


class JobTests(Basis):
    def test_auftragserzeugung_per_job_und_zeitplan(self):
        p = self.plan()
        nicht_faellig = self.plan(code="WP-2", beginn=self.heute + timedelta(days=90))
        queue.standard_zeitplaene_anlegen()
        zp = Zeitplan.objects.get(typ="instandhaltung.faelligkeit")
        self.assertTrue(zp.aktiv)
        job, _ = queue.einreihen("instandhaltung.faelligkeit", zeitplan=zp)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        a = Wartungsauftrag.objects.get(plan=p)
        self.assertEqual((a.status, a.art, a.faellig_am), (St.OFFEN, Wartungsauftrag.Art.PLAN, self.heute))
        self.assertEqual([c["text"] for c in a.checkliste], ["Öl ablassen", "Filter tauschen"])
        self.assertTrue(a.nummer.startswith("WA-"))
        self.assertFalse(Wartungsauftrag.objects.filter(plan=nicht_faellig).exists())
        # Zweiter Lauf: kein doppelter Auftrag, solange einer offen ist
        erg = S.faelligkeiten_pruefen()
        self.assertEqual((erg.erzeugt, erg.offen_vorhanden), (0, 1))
        self.assertEqual(Wartungsauftrag.objects.filter(plan=p).count(), 1)

    def test_job_ohne_benutzer_nur_ueber_zeitplan_und_recht_wird_geprueft(self):
        self.plan()
        job, _ = queue.einreihen("instandhaltung.faelligkeit", benutzer=None)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)
        job, _ = queue.einreihen("instandhaltung.faelligkeit", benutzer=self.werker)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)
        self.assertFalse(Wartungsauftrag.objects.exists())
        job, _ = queue.einreihen("instandhaltung.faelligkeit", benutzer=self.ih)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT)
        self.assertEqual(Wartungsauftrag.objects.count(), 1)

    def test_automatisch_einplanen_legt_ausfallzeit_an(self):
        p = self.plan(automatisch_einplanen=True, dauer_tage=2, dauer_stunden=D("4"))
        erg = S.faelligkeiten_pruefen(benutzer=self.ih)
        self.assertEqual((erg.erzeugt, erg.eingeplant), (1, 1))
        a = Wartungsauftrag.objects.get(plan=p)
        self.assertEqual(a.status, St.GEPLANT)
        az = a.ausfallzeit
        self.assertEqual((az.arbeitsplatz_id, az.von, az.bis, az.stunden_je_tag),
                         (self.ap.pk, self.heute, self.heute + timedelta(days=1), D("4")))
        self.assertEqual(az.grund, Ausfallzeit.Grund.WARTUNG)


class KapazitaetTests(Basis):
    def test_einplanen_kuerzen_und_storno(self):
        mo = montag_nach(self.heute)
        a = self.auftrag()
        frei = K.Kalender([self.ap]).minuten(self.ap, mo)
        self.assertEqual(frei, 480)
        S.einplanen(a, mo, mo + timedelta(days=2), D("2"), benutzer=self.ih)
        kal = K.Kalender([self.ap])
        self.assertEqual([kal.minuten(self.ap, mo + timedelta(days=i)) for i in range(4)], [360, 360, 360, 480])
        # Umplanen ändert dieselbe Ausfallzeit (kein Duplikat), ganztägig
        S.einplanen(a, mo, mo + timedelta(days=1), None, benutzer=self.ih)
        self.assertEqual(Ausfallzeit.objects.filter(arbeitsplatz=self.ap).count(), 1)
        self.assertEqual(K.Kalender([self.ap]).minuten(self.ap, mo), 0)
        S.stornieren(a, "Maschine verkauft", benutzer=self.ih)
        self.assertFalse(Ausfallzeit.objects.filter(arbeitsplatz=self.ap).exists())
        self.assertEqual(K.Kalender([self.ap]).minuten(self.ap, mo), 480)

    def test_erledigung_kuerzt_ausfallzeit(self):
        a = self.auftrag()
        S.einplanen(a, self.heute - timedelta(days=1), self.heute + timedelta(days=5), None, benutzer=self.ih)
        S.erledigen(a, erledigt_am=self.heute, ergebnis="i. O.", benutzer=self.ih)
        a.refresh_from_db()
        self.assertEqual(a.ausfallzeit.bis, self.heute)

    def test_stillstand_meldung_blockiert_heute(self):
        m = S.stoerung_melden(beschreibung="Spindel blockiert", arbeitsplatz=self.ap, stillstand=True,
                              benutzer=self.werker)
        self.assertEqual(m.prioritaet, Prioritaet.STILLSTAND)
        a = S.stoerung_uebernehmen(m, benutzer=self.ih)
        m.refresh_from_db()
        self.assertEqual((m.status, a.art, a.status),
                         (Stoermeldung.Status.IN_ARBEIT, Wartungsauftrag.Art.STOERUNG, St.GEPLANT))
        self.assertEqual(a.ausfallzeit.grund, Ausfallzeit.Grund.STOERUNG)
        self.assertEqual((a.ausfallzeit.von, a.ausfallzeit.bis), (self.heute, self.heute))
        S.erledigen(a, ergebnis="Lager getauscht", benutzer=self.ih)
        m.refresh_from_db()
        self.assertEqual(m.status, Stoermeldung.Status.BEHOBEN)


class LagerTests(Basis):
    def test_entnahme_rueckgabe_und_bestand(self):
        a = self.auftrag()
        e = S.ersatzteil_buchen(a, self.teil, 3, self.lager, benutzer=self.ih)
        self.assertEqual((e.art, e.wert), (Ersatzteilentnahme.Art.ENTNAHME, D("37.50")))
        self.assertEqual(lager.verfuegbar(self.teil), D("7"))
        b = e.bewegung
        self.assertEqual((b.quelle, b.beleg_nummer), ("instandhaltung", a.nummer))
        with self.assertRaisesMessage(IHFehler, "höchstens die entnommene Menge"):
            S.ersatzteil_buchen(a, self.teil, 4, self.lager, rueckgabe=True)
        S.ersatzteil_buchen(a, self.teil, 1, self.lager, rueckgabe=True, benutzer=self.ih)
        self.assertEqual(lager.verfuegbar(self.teil), D("8"))
        with self.assertRaisesMessage(IHFehler, "Nicht genügend Bestand"):
            S.ersatzteil_buchen(a, self.teil, 50, self.lager)
        with self.assertRaisesMessage(IHFehler, "zurückgegeben"):
            S.stornieren(a, "doch nicht")
        S.erledigen(a, ergebnis="Filter getauscht", benutzer=self.ih)
        a.refresh_from_db()
        self.assertIn("-3 ET-100", a.nachweis)
        self.assertIn("+1 ET-100", a.nachweis)
        with self.assertRaises(IHFehler):
            S.ersatzteil_buchen(a, self.teil, 1, self.lager)


class NachweisGoBDTests(Basis):
    def test_nachweis_pruefsumme_und_planfortschreibung(self):
        z = self.zaehler(stand=D("40"))
        p = self.plan(zaehler=z, intervall_zaehler=D("500"))
        a = S.auftrag_aus_plan(p, benutzer=self.ih)
        S.erledigen(a, ergebnis="Öl gewechselt", ausgefuehrt_von="Fa. Muster", zaehlerstand=D("520"),
                    erledigte_punkte=[0], benutzer=self.ih)
        a.refresh_from_db()
        p.refresh_from_db()
        self.assertEqual(a.status, St.ERLEDIGT)
        self.assertEqual(a.nachweis_pruefsumme, sha256(a.nachweis))
        self.assertTrue(a.nachweis_ok)
        self.assertIn("[x] Öl ablassen", a.nachweis)
        self.assertIn("[ ] Filter tauschen", a.nachweis)
        self.assertEqual((p.letzte_ausfuehrung, p.letzter_zaehlerstand), (self.heute, D("520")))
        z.refresh_from_db()
        self.assertEqual(z.stand, D("520"))
        self.assertTrue(IHProtokoll.objects.filter(auftrag=a, aktion=IHProtokoll.Aktion.ERLEDIGT).exists())
        with self.assertRaisesMessage(IHFehler, "kann nicht erledigt"):
            S.erledigen(a, ergebnis="nochmal")

    def test_erledigung_braucht_ergebnis_und_kein_zukunftsdatum(self):
        a = self.auftrag()
        with self.assertRaises(IHFehler):
            S.erledigen(a, ergebnis="")
        with self.assertRaises(IHFehler):
            S.erledigen(a, ergebnis="ok", erledigt_am=self.heute + timedelta(days=1))

    def test_trigger_schuetzen_nachweis_staende_protokoll_entnahmen(self):
        a = self.auftrag()
        e = S.ersatzteil_buchen(a, self.teil, 1, self.lager, benutzer=self.ih)
        S.erledigen(a, ergebnis="ok", benutzer=self.ih)
        q = Wartungsauftrag.objects.filter(pk=a.pk)
        self.assertDbFehler(lambda: q.update(ergebnis="manipuliert"))
        self.assertDbFehler(lambda: q.update(nachweis="anders"))
        self.assertDbFehler(lambda: q.delete())
        self.assertDbFehler(lambda: Ersatzteilentnahme.objects.filter(pk=e.pk).update(menge=5))
        self.assertDbFehler(lambda: Ersatzteilentnahme.objects.filter(pk=e.pk).delete())
        zs = S.zaehler_ablesen(self.zaehler(), D("5"), benutzer=self.ih)
        self.assertDbFehler(lambda: Zaehlerstand.objects.filter(pk=zs.pk).update(stand=1))
        self.assertDbFehler(lambda: Zaehlerstand.objects.filter(pk=zs.pk).delete())
        pr = IHProtokoll.objects.first()
        self.assertDbFehler(lambda: IHProtokoll.objects.filter(pk=pr.pk).update(text="x"))
        self.assertDbFehler(lambda: IHProtokoll.objects.filter(pk=pr.pk).delete())
        # Nachweis ohne passende Prüfsumme wird von der Datenbank abgewiesen
        b = self.auftrag(titel="Zweiter")
        self.assertDbFehler(lambda: Wartungsauftrag.objects.filter(pk=b.pk).update(
            status=St.ERLEDIGT, erledigt_am=self.heute, nachweis="x", nachweis_pruefsumme="0" * 64))
        # Erlaubt: Verweise leeren (Benutzer/Ausfallzeit gelöscht)
        Wartungsauftrag.objects.filter(pk=a.pk).update(erledigt_von=None)

    def test_erp_pruefen_kennt_trigger(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER
        with connection.cursor() as c:
            c.execute("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
            vorhanden = {r[0] for r in c.fetchall()}
        ih = [t for t in PFLICHT_TRIGGER if t.startswith("ih_")]
        self.assertEqual(len(ih), 4)
        for name in ih:
            self.assertIn(name, vorhanden)


class RechteTests(Basis):
    def test_melden_getrennt_von_planen(self):
        mo = reverse("instandhaltung:melden")
        self.client.force_login(self.werker)
        self.assertEqual(self.client.get(mo).status_code, 200)
        r = self.client.post(mo, {"s-arbeitsplatz": self.ap.pk, "s-beschreibung": "Leckage", "s-prioritaet": "2"})
        self.assertEqual(r.status_code, 302, r.content[:500])
        self.assertTrue(Stoermeldung.objects.filter(gemeldet_von=self.werker).exists())
        for name in ("auftrag_neu", "plan_neu", "zaehler_neu"):
            self.assertEqual(self.client.get(reverse(f"instandhaltung:{name}")).status_code, 403, name)
        m = Stoermeldung.objects.get()
        r = self.client.post(reverse("instandhaltung:stoermeldungen"), {"aktion": "uebernehmen", "meldung": m.pk})
        self.assertEqual(r.status_code, 403)
        a = self.auftrag()
        r = self.client.post(reverse("instandhaltung:auftrag_detail", args=[a.pk]), {"aktion": "beginnen"})
        self.assertEqual(r.status_code, 403)
        # Planer darf alles, Leitung erledigt (freigeben), Nur Lesen und Gast nichts Schreibendes
        self.client.force_login(self.ih)
        self.assertEqual(self.client.get(reverse("instandhaltung:plan_neu")).status_code, 200)
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("instandhaltung:index")).status_code, 200)
        self.assertEqual(self.client.get(mo).status_code, 403)
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("instandhaltung:index")).status_code, 403)

    def test_api_rechte(self):
        api = APIClient()
        api.force_authenticate(self.werker)
        url = "/api/v1/instandhaltung/stoermeldungen/"
        r = api.post(url, {"arbeitsplatz": self.ap.pk, "beschreibung": "Lärm"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(api.post(f"{url}{r.data['id']}/uebernehmen/").status_code, 403)
        self.assertEqual(api.post("/api/v1/instandhaltung/auftraege/", {"titel": "x", "arbeitsplatz": self.ap.pk},
                                  format="json").status_code, 403)
        api.force_authenticate(self.leser)
        self.assertEqual(api.get(url).status_code, 200)
        self.assertEqual(api.post(url, {"arbeitsplatz": self.ap.pk, "beschreibung": "x"}, format="json").status_code,
                         403)


class ApiTests(Basis):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.ih)

    def test_ablauf_ueber_api(self):
        r = self.api.post("/api/v1/instandhaltung/plaene/", {
            "code": "API-1", "bezeichnung": "Sichtprüfung", "arbeitsplatz": self.ap.pk, "intervall_wert": 1,
            "intervall_einheit": "WOCHEN", "beginn": str(self.heute)}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.data["naechste_faelligkeit"]["faellig"])
        plan_id = r.data["id"]
        r = self.api.post("/api/v1/instandhaltung/plaene/", {"code": "API-2", "bezeichnung": "ohne Intervall",
                                                             "arbeitsplatz": self.ap.pk}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api.post(f"/api/v1/instandhaltung/plaene/{plan_id}/ausloesen/")
        self.assertEqual(r.status_code, 201, r.content)
        aid = r.data["id"]
        self.assertEqual(self.api.post(f"/api/v1/instandhaltung/plaene/{plan_id}/ausloesen/").status_code, 409)
        base = f"/api/v1/instandhaltung/auftraege/{aid}/"
        r = self.api.post(base + "einplanen/", {"von": str(self.heute), "stunden_je_tag": "3"}, format="json")
        self.assertEqual((r.status_code, r.data["status"]), (200, "GEPLANT"), r.content)
        self.assertIsNotNone(r.data["ausfallzeit"])
        r = self.api.post(base + "ersatzteil/", {"artikel": self.teil.pk, "menge": "2", "lagerort": self.lager.pk},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        unbekannt = {"artikel": 999999, "menge": "1", "lagerort": self.lager.pk}
        self.assertEqual(self.api.post(base + "ersatzteil/", unbekannt, format="json").status_code, 400)
        self.assertEqual(self.api.get(base + "nachweis/").status_code, 409)
        r = self.api.post(base + "erledigen/", {"ergebnis": "alles i. O.", "erledigte_punkte": []}, format="json")
        self.assertEqual((r.status_code, r.data["status"], r.data["nachweis_ok"]), (200, "ERLEDIGT", True))
        r = self.api.get(base + "nachweis/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"SHA-256", r.content)
        self.assertEqual(self.api.post(base + "stornieren/", {"grund": "x"}, format="json").status_code, 409)
        r = self.api.get("/api/v1/instandhaltung/auftraege/?status=ERLEDIGT")
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(self.api.get("/api/v1/instandhaltung/auftraege/?status=QUATSCH").status_code, 400)
        z = self.zaehler()
        r = self.api.post("/api/v1/instandhaltung/zaehlerstaende/", {"zaehler": z.pk, "stand": "12"}, format="json")
        self.assertEqual(r.status_code, 201)
        r = self.api.post("/api/v1/instandhaltung/zaehlerstaende/", {"zaehler": z.pk, "stand": "11"}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("fehler", r.data)


class OberflaecheTests(Basis):
    def test_seiten_und_ablauf(self):
        self.client.force_login(self.ih)
        p = self.plan()
        z = self.zaehler()
        r = self.client.post(reverse("instandhaltung:index"))
        self.assertEqual(r.status_code, 302)
        a = Wartungsauftrag.objects.get(plan=p)
        S.ersatzteil_buchen(a, self.teil, 1, self.lager, benutzer=self.ih)
        S.erledigen(a, ergebnis="ok", benutzer=self.ih)
        for name, args in (("index", []), ("melden", []), ("stoermeldungen", []), ("auftraege", []),
                           ("auftrag_neu", []), ("auftrag_detail", [a.pk]), ("nachweis", [a.pk]), ("plaene", []),
                           ("plan_neu", []), ("plan_detail", [p.pk]), ("plan_bearbeiten", [p.pk]), ("zaehler", []),
                           ("zaehler_neu", []), ("zaehler_bearbeiten", [z.pk]), ("protokoll", [])):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(f"instandhaltung:{name}", args=args)).status_code, 200)

    def test_hilfe_artikel_zuordnung_und_rechtefilter(self):
        from apps.core import hilfe
        hilfe.neu_laden()
        self.assertEqual(hilfe.fuer_seite(self.ih, "instandhaltung:melden").slug, "instandhaltung")
        self.assertIn("instandhaltung", {x.slug for x in hilfe.sichtbare(self.werker)})
        ohne = get_user_model().objects.create_user("ih_ohne", password="x")
        self.assertNotIn("instandhaltung", {x.slug for x in hilfe.sichtbare(ohne)})

    def test_query_budget_listen(self):
        for i in range(6):
            p = self.plan(code=f"QB-{i}", zaehler=self.zaehler(stand=i), intervall_zaehler=D("100"))
            a = S.auftrag_aus_plan(p, benutzer=self.ih)
            S.einplanen(a, self.heute, self.heute, None, benutzer=self.ih)
            S.ersatzteil_buchen(a, self.teil, 1, self.lager, benutzer=self.ih)
            S.stoerung_melden(beschreibung=f"Störung {i}", arbeitsplatz=self.ap, benutzer=self.werker)
            S.zaehler_ablesen(p.zaehler, D(i + 1), benutzer=self.ih)
        self.client.force_login(self.ih)
        api = APIClient()
        api.force_authenticate(self.ih)
        seiten = ("index", "melden", "stoermeldungen", "auftraege", "plaene", "zaehler", "protokoll")
        urls = [reverse(f"instandhaltung:{n}") for n in seiten]
        api_urls = [f"/api/v1/instandhaltung/{n}/" for n in ("zaehler", "zaehlerstaende", "plaene", "stoermeldungen",
                                                             "auftraege", "protokoll")]
        for url in urls + api_urls:
            client = api if url.startswith("/api/") else self.client
            client.get(url)                                  # Caches (Rechte/Menü) aufwärmen
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, f"{url}: {len(ctx)} Queries")


class WerkzeugObjektTests(Basis):
    """P6 D2: Werkzeuge und Vorrichtungen als Wartungsobjekt – Prüffristen und Standzeit werden hier geführt."""

    def setUp(self):
        from apps.werkzeuge import services as wz
        self.werkzeug = wz.werkzeug_anlegen(bezeichnung="Folgeverbundwerkzeug")

    def test_plan_zaehler_und_auftrag_fuer_werkzeug(self):
        z = Zaehler.objects.create(bezeichnung="Hübe", einheit=Zaehler.Einheit.STUECK, werkzeug=self.werkzeug)
        p = self.plan(code="WZ-P1", arbeitsplatz=None, werkzeug=self.werkzeug, zaehler=z,
                      intervall_zaehler=D("50000"))
        self.assertIn(self.werkzeug.nummer, p.objekt_text)
        a = S.auftrag_aus_plan(p, benutzer=self.ih)
        self.assertEqual((a.werkzeug, a.arbeitsplatz), (self.werkzeug, None))
        m = S.stoerung_melden(beschreibung="Stempel gebrochen", werkzeug=self.werkzeug, benutzer=self.werker)
        self.assertEqual(m.werkzeug, self.werkzeug)

    def test_objekt_pflicht(self):
        self.assertDbFehler(lambda: Wartungsplan.objects.create(code="WZ-P0", bezeichnung="ohne", intervall_wert=1))

    def test_formular_vorbelegung(self):
        self.client.force_login(self.ih)
        resp = self.client.get(reverse("instandhaltung:plan_neu") + f"?werkzeug={self.werkzeug.pk}")
        self.assertEqual(resp.context["form"].initial.get("werkzeug"), self.werkzeug.pk)
