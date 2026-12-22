"""Tests Ausschuss- und Nacharbeitsanalyse (P6 D1): Auswertung nach Artikel, Linie, Arbeitsplatz, Grund, Fehlerart und
Zeitraum, Konsistenz mit der Kennzahl „Ausschussquote“, Befund-Workflow mit Protokoll, Datenbank-Trigger, 8D-Verknüpfung,
CSV-Export, Oberfläche, Rechte, Abfragebudget und Registrierung (Modul/Profile)."""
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
from apps.hallenmonitor.models import Produktionslinie
from apps.kennzahlen.filter import KennzahlFilter
from apps.kennzahlen.registry import berechnen
from apps.produktion import services as produktion
from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag
from apps.pruefmittel.models import AchtDReport
from apps.stammdaten.models import Arbeitsplatz, Artikel, Einheit, Schichtmodell, Steuersatz

from . import services
from .models import AusschussFehler, Befund, Befundprotokoll, Fehlerart

User = get_user_model()
FS = Fertigungsauftrag.Status
D = Decimal


class Basis(TestCase):
    """Eigene Testdaten (unabhängig von den Demodaten):

    * Arbeitsplätze AT-AP1, AT-AP2; Linie AT-L1 = {AP1}, Linie AT-L2 = {AP1, AP2} (AP1 gehört zwei Linien an)
    * FA AT-1 (Artikel AT-A1, AG 10 an AP1), FA AT-2 (Artikel AT-A2, AG 10 an AP2)
    * Rückmeldungen im Standardzeitraum: rm1 AT-1 90 gut/10 Ausschuss (Maß), rm2 AT-1 45/5 (Material) + 2 Nacharbeit,
      rm3 AT-2 50 gut + 4 Nacharbeit; außerhalb (vor 40 Tagen): rm4 AT-2 20 gut, rm5 AT-2 8 Ausschuss (Maß)
    """

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        stk, ust = Einheit.objects.get(code="Stk"), Steuersatz.objects.get(code="UST19")
        cls.meister, cls.produktion = User.objects.get(username="meister"), User.objects.get(username="produktion")
        sm = Schichtmodell.objects.create(code="AT", bezeichnung="1 Schicht", mo=8, di=8, mi=8, do=8, fr=8)
        cls.ap1 = Arbeitsplatz.objects.create(code="AT-AP1", bezeichnung="Drehen", schichtmodell=sm)
        cls.ap2 = Arbeitsplatz.objects.create(code="AT-AP2", bezeichnung="Fräsen", schichtmodell=sm)
        cls.l1 = Produktionslinie.objects.create(code="AT-L1", bezeichnung="Linie 1")
        cls.l1.arbeitsplaetze.set([cls.ap1])
        cls.l2 = Produktionslinie.objects.create(code="AT-L2", bezeichnung="Linie 2")
        cls.l2.arbeitsplaetze.set([cls.ap1, cls.ap2])
        cls.a1 = Artikel.objects.create(artikelnummer="AT-A1", bezeichnung="Welle", art=Artikel.Art.FERTIGARTIKEL,
                                        einheit=stk, steuersatz=ust)
        cls.a2 = Artikel.objects.create(artikelnummer="AT-A2", bezeichnung="Flansch", art=Artikel.Art.FERTIGARTIKEL,
                                        einheit=stk, steuersatz=ust)
        cls.fa1 = Fertigungsauftrag.objects.create(nummer="AT-1", artikel=cls.a1, menge=200, status=FS.FREIGEGEBEN)
        cls.fa2 = Fertigungsauftrag.objects.create(nummer="AT-2", artikel=cls.a2, menge=200, status=FS.FREIGEGEBEN)
        cls.ag1 = FAArbeitsgang.objects.create(auftrag=cls.fa1, position=10, bezeichnung="Drehen", arbeitsplatz=cls.ap1)
        cls.ag2 = FAArbeitsgang.objects.create(auftrag=cls.fa2, position=10, bezeichnung="Fräsen", arbeitsplatz=cls.ap2)
        jetzt = timezone.now()
        cls.rm1 = produktion.rueckmelden(cls.ag1, 90, 10, "MASS", zeitpunkt=jetzt - timedelta(days=1))
        cls.rm2 = produktion.rueckmelden(cls.ag1, 45, 5, "MATERIAL", 2, zeitpunkt=jetzt - timedelta(days=2))
        cls.rm3 = produktion.rueckmelden(cls.ag2, 50, 0, "", 4, zeitpunkt=jetzt - timedelta(days=3))
        cls.rm4 = produktion.rueckmelden(cls.ag2, 20, zeitpunkt=jetzt - timedelta(days=40))
        cls.rm5 = produktion.rueckmelden(cls.ag2, 0, 8, "MASS", zeitpunkt=jetzt - timedelta(days=40))
        cls.fa_mass = Fehlerart.objects.get(code="MASS-UEBER")
        cls.fa_mat = Fehlerart.objects.get(code="MAT-RISS")
        cls.fa_grat = Fehlerart.objects.get(code="BEA-GRAT")

    def filter(self, **werte):
        return services.AnalyseFilter.standard(**werte)

    def zeilen(self, ergebnis):
        return {z["bezeichnung"]: z for z in ergebnis["zeilen"]}

    def befund(self, rm, fehlerart, **daten):
        return services.befund_anlegen(rm, self.meister, fehlerart=fehlerart, **daten)


class AuswertungTests(Basis):
    def test_summen_und_quoten(self):
        e = services.auswerten(self.filter(linie=self.l2.pk))
        s = e["summe"]
        self.assertEqual((s["gefertigt"], s["ausschuss"], s["nacharbeit"], s["anzahl"], s["ohne_befund"]),
                         (200, 15, 6, 3, 3))
        self.assertEqual((s["ausschussquote"], s["nacharbeitsquote"]), (D("7.50"), D("3.00")))

    def test_nach_artikel_mit_pareto(self):
        e = services.auswerten(self.filter(linie=self.l2.pk), "artikel")
        z = self.zeilen(e)
        a1, a2 = z["AT-A1 Welle"], z["AT-A2 Flansch"]
        self.assertEqual((a1["gefertigt"], a1["ausschuss"], a1["ausschussquote"], a1["nacharbeit"], a1["anzahl"]),
                         (150, 15, D("10.00"), 2, 2))
        self.assertEqual((a2["gefertigt"], a2["ausschuss"], a2["nacharbeit"], a2["nacharbeitsquote"]),
                         (50, 0, 4, D("8.00")))
        self.assertEqual([r["bezeichnung"] for r in e["zeilen"]], ["AT-A1 Welle", "AT-A2 Flansch"])
        self.assertEqual((a1["anteil"], a1["kumuliert"], a2["kumuliert"]), (D("100.0"), D("100.0"), D("100.0")))
        self.assertEqual(a1["drill"], {"artikel": "AT-A1"})
        e = services.auswerten(self.filter(linie=self.l2.pk), "artikel", "nacharbeit")
        self.assertEqual([r["bezeichnung"] for r in e["zeilen"]], ["AT-A2 Flansch", "AT-A1 Welle"])
        self.assertEqual(e["zeilen"][0]["anteil"], D("66.7"))

    def test_nach_linie_mit_mehrfachzuordnung(self):
        e = services.auswerten(self.filter(artikel=self.a1.pk), "linie")
        z = self.zeilen(e)
        self.assertEqual((z["AT-L1 Linie 1"]["ausschuss"], z["AT-L2 Linie 2"]["ausschuss"]), (15, 15))
        self.assertEqual(e["summe"]["ausschuss"], 15)  # Summe ohne Mehrfachzählung
        self.assertTrue(e["mehrfach_linie"])
        e = services.auswerten(self.filter(linie=self.l1.pk), "arbeitsplatz")
        self.assertEqual([r["schluessel"] for r in e["zeilen"]], [self.ap1.pk])

    def test_nach_grund_und_fehlerart(self):
        e = services.auswerten(self.filter(linie=self.l2.pk), "grund")
        z = self.zeilen(e)
        self.assertEqual((z["Maßabweichung"]["ausschuss"], z["Materialfehler"]["ausschuss"]), (10, 5))
        self.assertEqual(z["Maßabweichung"]["ausschussquote"], D("5.00"))  # bezogen auf die gesamte Menge (200)
        self.assertEqual(z[services.UNGEKLAERT]["nacharbeit"], 4)
        # Reine Nacharbeit erhält ihren Grund über die Fehlerart des Befunds
        self.befund(self.rm3, self.fa_grat)
        self.befund(self.rm1, self.fa_mass)
        z = self.zeilen(services.auswerten(self.filter(linie=self.l2.pk), "grund"))
        self.assertEqual(z["Bearbeitungsfehler"]["nacharbeit"], 4)
        self.assertNotIn(services.UNGEKLAERT, z)
        z = self.zeilen(services.auswerten(self.filter(linie=self.l2.pk), "fehlerart"))
        self.assertEqual(z[str(self.fa_mass)]["ausschuss"], 10)
        self.assertEqual(z[services.UNGEKLAERT]["ausschuss"], 5)
        self.assertEqual(z[services.UNGEKLAERT]["drill"], {"ohne_befund": "1"})

    def test_grundfilter_behaelt_nenner(self):
        e = services.auswerten(self.filter(linie=self.l2.pk, grund="MASS"), "artikel")
        self.assertEqual((e["summe"]["gefertigt"], e["summe"]["ausschuss"], e["summe"]["ausschussquote"]),
                         (200, 10, D("5.00")))
        self.assertEqual(e["zeilen"][0]["gefertigt"], 150)
        self.befund(self.rm1, self.fa_mass)
        e = services.auswerten(self.filter(linie=self.l2.pk, fehlerart=self.fa_mass.pk))
        self.assertEqual((e["summe"]["ausschuss"], e["summe"]["anzahl"], e["summe"]["mit_befund"]), (10, 1, 1))

    def test_zeitraum_und_zeitgruppierung(self):
        heute = timezone.localdate()
        e = services.auswerten(self.filter(arbeitsplatz=self.ap2.pk), "tag")
        self.assertEqual((e["summe"]["gefertigt"], e["summe"]["ausschuss"]), (50, 0))
        f = services.AnalyseFilter(von=heute - timedelta(days=60), bis=heute, arbeitsplatz=self.ap2.pk)
        e = services.auswerten(f, "monat")
        self.assertEqual((e["summe"]["gefertigt"], e["summe"]["ausschuss"], e["summe"]["nacharbeit"]), (78, 8, 4))
        self.assertEqual(sum(z["ausschuss"] for z in e["zeilen"]), 8)
        self.assertEqual(e["zeilen"], sorted(e["zeilen"], key=lambda z: z["schluessel"]))
        woche = services.auswerten(f, "woche")["zeilen"][0]
        self.assertTrue(woche["bezeichnung"].startswith("KW "))
        self.assertGreaterEqual(woche["drill"]["von"], f.von.isoformat())

    def test_konsistent_mit_kennzahl_ausschussquote(self):
        heute = timezone.localdate()
        f = self.filter(artikel=self.a1.pk)
        kf = KennzahlFilter(von=f.von, bis=f.bis, stichtag=heute, artikel=self.a1.pk)
        k = berechnen("ausschussquote", kf)
        s = services.auswerten(f)["summe"]
        self.assertEqual((k.details["gut"] + k.details["ausschuss"], k.details["ausschuss"]),
                         (s["gefertigt"], s["ausschuss"]))
        self.assertEqual(round(k.wert, 1), round(s["ausschussquote"], 1))

    def test_filterpruefung(self):
        heute = timezone.localdate()
        with self.assertRaisesMessage(AusschussFehler, "nicht vor"):
            services.auswerten(services.AnalyseFilter(von=heute, bis=heute - timedelta(days=1)))
        with self.assertRaisesMessage(AusschussFehler, "Höchstens"):
            services.auswerten(services.AnalyseFilter(von=heute - timedelta(days=400), bis=heute))
        with self.assertRaises(AusschussFehler):
            services.auswerten(self.filter(), "mitarbeiter")

    def test_csv(self):
        text = services.als_csv(services.auswerten(self.filter(linie=self.l2.pk), "artikel"))
        self.assertTrue(text.startswith("\ufeff"))
        self.assertIn("AT-A1 Welle;150;15;10;2;", text)
        self.assertIn("Summe;200;15;7,5;6;3;3;3;;", text)

    def test_offene_rueckmeldungen(self):
        self.befund(self.rm1, self.fa_mass)
        offen = set(services.offene_rueckmeldungen(self.filter(linie=self.l2.pk)))
        self.assertEqual(offen, {self.rm2, self.rm3})


class BefundTests(Basis):
    def test_grund_muss_passen(self):
        with self.assertRaisesMessage(AusschussFehler, "passende Fehlerart"):
            self.befund(self.rm1, self.fa_mat)
        # Reine Nacharbeit: jede Fehlerart zulässig
        self.befund(self.rm3, self.fa_mass)

    def test_nur_mit_ausschuss_oder_nacharbeit_und_einmalig(self):
        with self.assertRaisesMessage(AusschussFehler, "nur für Rückmeldungen"):
            self.befund(self.rm4, self.fa_mass)
        self.befund(self.rm1, self.fa_mass)
        with self.assertRaisesMessage(AusschussFehler, "bereits einen Befund"):
            self.befund(self.rm1, self.fa_mass)

    def test_inaktive_fehlerart(self):
        Fehlerart.objects.filter(pk=self.fa_mass.pk).update(aktiv=False)
        self.fa_mass.refresh_from_db()
        with self.assertRaisesMessage(AusschussFehler, "inaktiv"):
            self.befund(self.rm1, self.fa_mass)

    def test_workflow_mit_protokoll(self):
        b = self.befund(self.rm1, self.fa_mass)
        with self.assertRaisesMessage(AusschussFehler, "Ursache, Maßnahme"):
            services.befund_abschliessen(b, self.meister)
        b = services.befund_aendern(b, self.meister, ursache="Werkzeug verschlissen", massnahme="Werkzeugwechsel")
        b = services.befund_aendern(b, self.meister, ursache="Werkzeug verschlissen")  # keine Änderung
        b = services.befund_abschliessen(b, self.meister)
        self.assertEqual(b.status, Befund.Status.ABGESCHLOSSEN)
        with self.assertRaisesMessage(AusschussFehler, "wiedereröffnen"):
            services.befund_aendern(b, self.meister, massnahme="x")
        with self.assertRaisesMessage(AusschussFehler, "Grund"):
            services.befund_wiedereroeffnen(b, self.meister, "")
        b = services.befund_wiedereroeffnen(b, self.meister, "Wiederholung festgestellt")
        self.assertTrue(b.ist_offen)
        self.assertIsNone(b.abgeschlossen_am)
        aktionen = list(b.protokoll.values_list("aktion", flat=True))
        A = Befundprotokoll.Aktion
        self.assertEqual(aktionen, [A.ANGELEGT, A.GEAENDERT, A.ABGESCHLOSSEN, A.WIEDEREROEFFNET])
        self.assertEqual(b.protokoll.get(aktion=A.GEAENDERT).aenderungen["ursache"], ["", "Werkzeug verschlissen"])

    def test_achtd_aus_befund(self):
        b = self.befund(self.rm1, self.fa_mass, massnahme="100 % Sortierung")
        r = services.achtd_aus_befund(b, self.meister)
        self.assertEqual((r.art, r.artikel, r.referenz, r.d3_sofort), (AchtDReport.Art.INTERN, self.a1, "AT-1",
                                                                       "100 % Sortierung"))
        self.assertIn("AT-1", r.d2_problem)
        b.refresh_from_db()
        self.assertEqual(b.achtd, r)
        self.assertTrue(b.protokoll.filter(aktion=Befundprotokoll.Aktion.ACHTD).exists())
        with self.assertRaisesMessage(AusschussFehler, "bereits"):
            services.achtd_aus_befund(b, self.meister)
        r2 = services.achtd_aus_befund(self.befund(self.rm2, self.fa_mat), self.meister)
        self.assertNotEqual(r.nummer, r2.nummer)


class TriggerTests(Basis):
    def abgeschlossen(self):
        b = self.befund(self.rm1, self.fa_mass, ursache="u", massnahme="m")
        return services.befund_abschliessen(b, self.meister)

    def test_abgeschlossener_befund_unveraenderlich(self):
        b = self.abgeschlossen()
        for aktion in (lambda: Befund.objects.filter(pk=b.pk).update(ursache="x"),
                       lambda: Befund.objects.filter(pk=b.pk).update(status="OFFEN", massnahme="x"),
                       lambda: Befund.objects.filter(pk=b.pk).update(fehlerart=Fehlerart.objects.get(code="MASS-UNTER"))):
            with self.assertRaises(DatabaseError), transaction.atomic():
                aktion()
        # Wiedereröffnen ohne inhaltliche Änderung ist erlaubt
        Befund.objects.filter(pk=b.pk).update(status="OFFEN", abgeschlossen_am=None)

    def test_befund_nie_loeschbar_rueckmeldung_fest(self):
        b = self.befund(self.rm1, self.fa_mass)
        with self.assertRaises(AusschussFehler):
            b.delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Befund.objects.filter(pk=b.pk).delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Befund.objects.filter(pk=b.pk).update(rueckmeldung=self.rm2)

    def test_protokoll_unveraenderlich(self):
        b = self.befund(self.rm1, self.fa_mass)
        p = b.protokoll.first()
        with self.assertRaises(AusschussFehler):
            p.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Befundprotokoll.objects.filter(pk=p.pk).update(text="x")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Befundprotokoll.objects.filter(pk=p.pk).delete()

    def test_fehlerart_code_fest_sobald_verwendet(self):
        frei = Fehlerart.objects.get(code="MASS-FORM")
        Fehlerart.objects.filter(pk=frei.pk).update(code="MASS-FORM2")  # unbenutzt: erlaubt
        self.befund(self.rm1, self.fa_mass)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Fehlerart.objects.filter(pk=self.fa_mass.pk).update(code="NEU")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Fehlerart.objects.filter(pk=self.fa_mass.pk).update(grund="SONSTIGES")
        Fehlerart.objects.filter(pk=self.fa_mass.pk).update(bezeichnung="Übermaß", aktiv=False)  # erlaubt

    def test_pflicht_trigger_vorhanden(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        with connection.cursor() as cur:
            cur.execute("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'ausschuss_%%'")
            vorhanden = {r[0] for r in cur.fetchall()}
        for name in ("ausschuss_befund_schutz", "ausschuss_protokoll_unveraenderlich", "ausschuss_fehlerart_schutz"):
            self.assertIn(name, PFLICHT_TRIGGER)
            self.assertIn(name, vorhanden)

    def test_fehlerkatalog_grunddaten(self):
        self.assertEqual(Fehlerart.objects.filter(code__in=[c for c, *_ in __import__(
            "apps.ausschuss.migrations.0003_fehlerkatalog", fromlist=["KATALOG"]).KATALOG]).count(), 15)
        from apps.produktion.models import Rueckmeldung
        self.assertEqual(set(Fehlerart.objects.values_list("grund", flat=True)), set(Rueckmeldung.Grund.values))


class AnsichtTests(Basis):
    def test_seiten_und_ablauf_ueber_oberflaeche(self):
        self.client.force_login(self.meister)
        q = f"linie={self.l2.pk}"
        for url in ("/ausschuss/", f"/ausschuss/?{q}&gruppierung=linie", f"/ausschuss/?{q}&gruppierung=grund",
                    f"/ausschuss/?{q}&gruppierung=woche&bezug=nacharbeit", f"/ausschuss/rueckmeldungen/?{q}",
                    "/ausschuss/rueckmeldungen/?ohne_befund=on&artikel=AT-A1", "/ausschuss/befunde/",
                    "/ausschuss/fehlerarten/", "/ausschuss/?von=2026-02-01&bis=2026-01-01",
                    "/ausschuss/?artikel=GIBTESNICHT", f"/ausschuss/rueckmeldungen/{self.rm2.pk}/befund/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        antwort = self.client.get(f"/ausschuss/?{q}")
        self.assertContains(antwort, "AT-A1 Welle")
        self.assertContains(antwort, "7,50 %")
        antwort = self.client.post(f"/ausschuss/rueckmeldungen/{self.rm2.pk}/befund/",
                                   {"fehlerart": self.fa_mass.pk})  # passt nicht zum Grund „Material“
        self.assertEqual(antwort.status_code, 200)
        self.assertFalse(Befund.objects.filter(rueckmeldung=self.rm2).exists())
        antwort = self.client.post(f"/ausschuss/rueckmeldungen/{self.rm2.pk}/befund/",
                                   {"fehlerart": self.fa_mat.pk, "ursache": "Lunker im Rohteil"})
        b = Befund.objects.get(rueckmeldung=self.rm2)
        self.assertRedirects(antwort, f"/ausschuss/befunde/{b.pk}/")
        self.assertRedirects(self.client.get(f"/ausschuss/rueckmeldungen/{self.rm2.pk}/befund/"),
                             f"/ausschuss/befunde/{b.pk}/")
        for url in (f"/ausschuss/befunde/{b.pk}/", f"/ausschuss/befunde/{b.pk}/bearbeiten/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.post(f"/ausschuss/befunde/{b.pk}/bearbeiten/",
                         {"fehlerart": self.fa_mat.pk, "ursache": "Lunker im Rohteil", "massnahme": "Charge gesperrt"})
        self.client.post(f"/ausschuss/befunde/{b.pk}/8d/")
        b.refresh_from_db()
        self.assertIsNotNone(b.achtd)
        self.client.post(f"/ausschuss/befunde/{b.pk}/abschliessen/")
        b.refresh_from_db()
        self.assertEqual(b.status, Befund.Status.ABGESCHLOSSEN)
        self.assertContains(self.client.get(f"/ausschuss/befunde/{b.pk}/"), b.achtd.nummer)
        self.client.post(f"/ausschuss/befunde/{b.pk}/wiedereroeffnen/", {"grund": "erneut aufgetreten"})
        b.refresh_from_db()
        self.assertTrue(b.ist_offen)
        antwort = self.client.get(f"/ausschuss/?{q}&gruppierung=fehlerart&format=csv")
        self.assertEqual(antwort["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("MAT-RISS", antwort.content.decode("utf-8"))

    def test_rechte(self):
        b = self.befund(self.rm1, self.fa_mass, ursache="u", massnahme="m")
        self.client.force_login(User.objects.get(username="terminal"))
        self.assertEqual(self.client.get("/ausschuss/").status_code, 403)
        self.client.force_login(User.objects.get(username="gast"))
        self.assertEqual(self.client.get("/ausschuss/").status_code, 200)
        self.assertEqual(self.client.get(f"/ausschuss/befunde/{b.pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"/ausschuss/rueckmeldungen/{self.rm2.pk}/befund/").status_code, 403)
        self.assertEqual(self.client.post(f"/ausschuss/befunde/{b.pk}/abschliessen/").status_code, 403)
        b.refresh_from_db()
        self.assertTrue(b.ist_offen)
        self.assertTrue(hat_recht(self.produktion, "ausschuss", "aendern"))
        self.assertFalse(hat_recht(self.produktion, "ausschuss", "freigeben"))
        self.client.force_login(self.produktion)
        self.assertEqual(self.client.post(f"/ausschuss/befunde/{b.pk}/8d/").status_code, 403)
        self.assertTrue(hat_recht(self.meister, "ausschuss", "freigeben"))
        self.assertFalse(hat_recht(self.meister, "ausschuss", "loeschen"))

    def test_abfragebudget(self):
        self.befund(self.rm1, self.fa_mass)
        self.befund(self.rm3, self.fa_grat)
        self.client.force_login(self.meister)
        for url in ("/ausschuss/", "/ausschuss/?gruppierung=linie", "/ausschuss/?gruppierung=auftrag",
                    "/ausschuss/?gruppierung=fehlerart", "/ausschuss/?gruppierung=tag",
                    "/ausschuss/rueckmeldungen/", "/ausschuss/befunde/?status=alle", "/ausschuss/fehlerarten/"):
            self.client.get(url)
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE, url)

    def test_keine_personen_in_der_oberflaeche(self):
        from apps.stammdaten.models import Mitarbeiter

        ma = Mitarbeiter.objects.first()
        self.assertIsNotNone(ma)
        rm = produktion.rueckmelden(self.ag1, 1, 1, "MASS", mitarbeiter=ma)
        self.client.force_login(self.meister)
        antwort = self.client.get(f"/ausschuss/rueckmeldungen/?arbeitsplatz={self.ap1.pk}")
        self.assertContains(antwort, f"/ausschuss/rueckmeldungen/{rm.pk}/befund/")
        self.assertNotContains(antwort, ma.nachname)


class RegistrierungTests(TestCase):
    def test_modul_und_profile(self):
        m = Modul.objects.get(code="ausschuss")
        self.assertEqual((m.name, m.url_name), ("Ausschussanalyse", "ausschuss:index"))
        self.assertEqual(len(PROFILE["Qualitätsbeauftragter"][1]["ausschuss"]), 5)
        self.assertEqual(list(PROFILE["Fertigungsleitung"][1]["ausschuss"]), ["lesen", "anlegen", "aendern", "freigeben"])
        self.assertEqual(list(PROFILE["Produktion"][1]["ausschuss"]), ["lesen", "anlegen", "aendern"])
        self.assertEqual(list(PROFILE["Leitung"][1]["ausschuss"]), ["lesen", "freigeben"])
        for profil in ("Terminal", "Hallenmonitor", "Betriebsrat"):
            self.assertNotIn("ausschuss", PROFILE[profil][1])

    def test_keine_personenauswertung(self):
        """Das Modul liest das Feld ``Rueckmeldung.mitarbeiter`` nie und bietet keine Auswertung je Person."""
        import inspect
        from pathlib import Path

        from django.conf import settings

        from . import forms, views

        for modul in (forms, views, services):
            quelltext = inspect.getsource(modul)
            self.assertNotIn("mitarbeiter", quelltext.lower().replace("rueckmeldung.mitarbeiter", ""))
            self.assertNotIn('values("benutzer', quelltext)
        for datei in (Path(settings.BASE_DIR) / "templates" / "ausschuss").glob("*.html"):
            self.assertNotIn("mitarbeiter", datei.read_text(encoding="utf-8"), datei.name)
        self.assertNotIn("mitarbeiter", services.GRUPPIERUNGEN)
