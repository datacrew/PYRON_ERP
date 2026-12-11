"""Tests Inventur-Ausbau (Feature B2): Differenzbuchung, Zweitzählungsauslöser, Buchungssperre/Fortschreibung,
Bewertung, Rechte (Zählen ≠ Freigeben), GoBD-Unveränderbarkeit, Scan/Nachtrag, Oberfläche, API und Query-Budget."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.rechte import modulrechte_setzen
from apps.lager import inventur as I
from apps.lager import services
from apps.lager.models import (
    Bestandsart, Inventur, InventurPosition, InventurProtokoll, Lagerbewegung, LagerFehler, Lagerort, Lagerplatz,
    Zaehlauftrag,
)
from apps.stammdaten.models import Artikel, Einheit, Steuersatz

Art = Lagerbewegung.Art
FREI = Bestandsart.FREI
P = InventurProtokoll.Aktion
V = Inventur.Verfahren


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        User = get_user_model()
        cls.admin = User.objects.get(username="admin")
        cls.rl = Lagerort.objects.get(code="RL")
        cls.fl = Lagerort.objects.get(code="FL")
        cls.platz_a = Lagerplatz.objects.get(code="RL-01")
        Lagerplatz.objects.filter(pk=cls.platz_a.pk).update(zone="A")
        cls.platz_a.refresh_from_db()
        cls.platz_b = Lagerplatz.objects.create(lagerort=cls.rl, code="RL-B1", bezeichnung="Regal B1", zone="B")
        stk, ust = Einheit.objects.get(code="Stk"), Steuersatz.objects.get(code="UST19")
        cls.a1 = Artikel.objects.create(artikelnummer="T-9001", bezeichnung="Schraube", art="ROHSTOFF", einheit=stk,
                                        steuersatz=ust, einkaufspreis=Decimal("1.00"), ean="4006381333931")
        cls.a2 = Artikel.objects.create(artikelnummer="T-9002", bezeichnung="Mutter", art="ROHSTOFF", einheit=stk,
                                        steuersatz=ust, einkaufspreis=Decimal("1.00"))
        cls.sn = Artikel.objects.create(artikelnummer="T-9003", bezeichnung="Messgerät", art="HANDELSWARE",
                                        einheit=stk, steuersatz=ust, einkaufspreis=Decimal("50.00"),
                                        seriennummernpflicht=True)
        services.buchen(Art.ZUGANG, cls.a1, 100, nach=(cls.rl, cls.platz_a, FREI), preis=Decimal("2.00"))
        services.buchen(Art.ZUGANG, cls.a2, 40, nach=(cls.rl, cls.platz_b, FREI), preis=Decimal("0.50"))
        cls.sn1 = services.charge_holen(cls.sn, "SN-T-1", anlegen=True)
        services.buchen(Art.ZUGANG, cls.sn, 1, nach=(cls.rl, cls.platz_a, FREI), charge=cls.sn1,
                        preis=Decimal("50.00"))
        # Zähler (lesen + aendern) und Freigeber (lesen + freigeben) – Zählen und Freigeben getrennt
        cls.zaehler = cls._benutzer("inv_zaehler", ["lesen", "aendern"])
        cls.zaehler2 = cls._benutzer("inv_zaehler2", ["lesen", "aendern"])
        cls.freigeber = cls._benutzer("inv_freigeber", ["lesen", "freigeben"])

    @classmethod
    def _benutzer(cls, name, rechte):
        u = get_user_model().objects.create_user(name, f"{name}@example.invalid", "geheim12345")
        rolle = Rolle.objects.create(name=f"Rolle {name}")
        modulrechte_setzen(rolle, {"lager": rechte})
        rolle.benutzer.add(u)
        return u

    def inventur(self, **optionen):
        optionen.setdefault("artikel_praefix", "T-")
        return I.anlegen(self.rl, benutzer=self.admin, **optionen)

    def pos(self, inv, artikel):
        return inv.positionen.get(artikel=artikel)

    def bestand(self, artikel, platz):
        return services.bestand_summen(artikel)[FREI] if platz is None else \
            I.buchbestand(Inventur(lagerort=self.rl), artikel.pk, platz.pk, None, FREI)


class AblaufTests(Basis):
    def test_anlage_zaehlauftraege_je_zone_und_ueberschneidung(self):
        inv = self.inventur()
        self.assertEqual(inv.positionen.count(), 3)
        auftraege = list(inv.auftraege.values_list("zone", "bezeichnung"))
        self.assertEqual(auftraege, [("A", "Zone A"), ("B", "Zone B")])
        self.assertEqual(self.pos(inv, self.a2).zaehlauftrag.zone, "B")
        self.assertTrue(inv.protokoll.filter(aktion=P.ANGELEGT).exists())
        with self.assertRaisesMessage(LagerFehler, "läuft bereits"):
            self.inventur(zone="A")
        # anderer Artikelbereich überschneidet sich nicht
        andere = I.anlegen(self.rl, benutzer=self.admin, artikel_praefix="X-")
        self.assertEqual(andere.positionen.count(), 0)
        nur_b = I.anlegen(self.fl, benutzer=self.admin, zone="B")
        self.assertEqual(nur_b.auftraege.count(), 1)

    def test_differenzbuchung_zum_bestandspreis_und_protokoll(self):
        inv = self.inventur(zweitzaehlung=False)
        I.zaehlen(self.pos(inv, self.a1), 97, self.zaehler)
        I.zaehlen(self.pos(inv, self.a2), 42, self.zaehler)
        I.zaehlen(self.pos(inv, self.sn), 1, self.zaehler)
        I.zaehlung_abschliessen(inv, self.zaehler)
        self.assertEqual(I.freigeben(inv, self.freigeber), 2)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Inventur.Status.GEBUCHT)
        p1 = self.pos(inv, self.a1)
        self.assertEqual((p1.differenz, p1.bewertungspreis), (Decimal("-3"), Decimal("2.0000")))
        self.assertEqual((p1.wert_ist, p1.wert_differenz), (Decimal("194.00"), Decimal("-6.00")))
        self.assertEqual(p1.bewegung.art, Art.INVENTUR)
        self.assertEqual(p1.bewegung.buchungsdatum, inv.stichtag)
        self.assertEqual(p1.bewegung.beleg_nummer, inv.nummer)
        self.assertEqual(self.pos(inv, self.a2).wert_differenz, Decimal("1.00"))
        self.assertIsNone(self.pos(inv, self.sn).bewegung)  # keine Differenz → keine Buchung
        self.assertEqual(self.bestand(self.a1, self.platz_a), Decimal("97"))
        self.assertEqual(self.bestand(self.a2, self.platz_b), Decimal("42"))
        aktionen = list(inv.protokoll.values_list("aktion", flat=True))
        self.assertEqual(aktionen.count(P.GEZAEHLT), 3)
        self.assertEqual(aktionen.count(P.GEBUCHT), 2)
        self.assertEqual(aktionen[-1], P.FREIGEGEBEN)
        with self.assertRaisesMessage(LagerFehler, "bereits"):
            I.freigeben(inv, self.freigeber)

    def test_zweitzaehlungsausloeser_mit_toleranz(self):
        inv = self.inventur(toleranz_prozent=5)
        p1 = I.zaehlen(self.pos(inv, self.a1), 96, self.zaehler)  # 4 % → innerhalb
        self.assertFalse(p1.zweitzaehlung_noetig)
        p2 = I.zaehlen(self.pos(inv, self.a2), 30, self.zaehler)  # 25 % → Zweitzählung
        self.assertTrue(p2.zweitzaehlung_noetig)
        self.assertEqual(p2.offene_zaehlung, 2)
        self.assertTrue(inv.protokoll.filter(aktion=P.ZWEITZAEHLUNG, position=p2).exists())
        I.zaehlen(self.pos(inv, self.sn), 1, self.zaehler)
        with self.assertRaisesMessage(LagerFehler, "Zweitzählung"):
            I.zaehlung_abschliessen(inv, self.zaehler)
        p2 = I.zaehlen(p2, 38, self.zaehler2)
        self.assertEqual((p2.zaehlung1, p2.zaehlung2, p2.istmenge), (Decimal("30"), Decimal("38"), Decimal("38")))
        self.assertIsNone(p2.offene_zaehlung)
        I.zaehlung_abschliessen(inv, self.zaehler)
        I.freigeben(inv, self.freigeber)
        self.assertEqual(self.bestand(self.a2, self.platz_b), Decimal("38"))  # maßgeblich: Zweitzählung

    def test_toleranz_null_und_andere_person(self):
        inv = self.inventur(zweitzaehlung_anderer_zaehler=True)
        p = I.zaehlen(self.pos(inv, self.a1), 99, self.zaehler)
        self.assertTrue(p.zweitzaehlung_noetig)  # Toleranz 0 → jede Abweichung
        with self.assertRaisesMessage(LagerFehler, "andere Person"):
            I.zaehlen(p, 99, self.zaehler)
        I.zaehlen(p, 99, self.zaehler2)
        self.assertFalse(I.zaehlen(self.pos(inv, self.a2), 40, self.zaehler).zweitzaehlung_noetig)

    def test_buchungssperre(self):
        inv = self.inventur(verfahren=V.SPERRE, zone="A")
        with self.assertRaisesMessage(LagerFehler, "gesperrt"):
            services.buchen(Art.ABGANG, self.a1, 1, von=(self.rl, self.platz_a, FREI))
        with self.assertRaisesMessage(LagerFehler, "gesperrt"):
            services.buchen(Art.UMBUCHUNG, self.a1, 1, von=(self.rl, self.platz_a, FREI),
                            nach=(self.fl, None, FREI))
        services.buchen(Art.ABGANG, self.a2, 1, von=(self.rl, self.platz_b, FREI))  # andere Zone erlaubt
        services.buchen(Art.ZUGANG, self.a1, 1, nach=(self.fl, None, FREI), preis=2)  # anderer Lagerort
        p = I.zaehlen(self.pos(inv, self.a1), 95, self.zaehler)
        I.zaehlen(p, 95, self.zaehler)  # Zweitzählung (Toleranz 0)
        I.zaehlen(self.pos(inv, self.sn), 1, self.zaehler)
        I.zaehlung_abschliessen(inv, self.zaehler)
        with self.assertRaisesMessage(LagerFehler, "gesperrt"):  # auch während der Freigabe
            services.buchen(Art.ABGANG, self.a1, 1, von=(self.rl, self.platz_a, FREI))
        I.freigeben(inv, self.freigeber)  # Inventurbuchung selbst ist erlaubt
        self.assertEqual(self.bestand(self.a1, self.platz_a), Decimal("95"))
        services.buchen(Art.ABGANG, self.a1, 1, von=(self.rl, self.platz_a, FREI))  # Sperre aufgehoben

    def test_fortschreibung_bewegung_nach_zaehlung(self):
        inv = self.inventur(zweitzaehlung=False)
        I.zaehlen(self.pos(inv, self.a1), 98, self.zaehler)  # Buchbestand bei Zählung 100 → Differenz −2
        services.buchen(Art.ABGANG, self.a1, 10, von=(self.rl, self.platz_a, FREI))  # Entnahme nach der Zählung
        I.zaehlen(self.pos(inv, self.a2), 40, self.zaehler)
        I.zaehlen(self.pos(inv, self.sn), 1, self.zaehler)
        I.zaehlung_abschliessen(inv, self.zaehler)
        I.freigeben(inv, self.freigeber)
        self.assertEqual(self.pos(inv, self.a1).differenz, Decimal("-2"))
        self.assertEqual(self.bestand(self.a1, self.platz_a), Decimal("88"))  # 100 − 10 − 2

    def test_bewertung_vorschau_und_festgeschrieben(self):
        inv = self.inventur(zweitzaehlung=False)
        I.zaehlen(self.pos(inv, self.a1), 110, self.zaehler)
        I.zaehlen(self.pos(inv, self.a2), 40, self.zaehler)
        d = I.bewertung(inv)
        self.assertFalse(d["gebucht"])
        self.assertEqual(d["summen"]["mehr"], Decimal("20.00"))       # 10 × 2,00
        self.assertEqual(d["summen"]["soll"], Decimal("270.00"))      # 200 + 20 + 50
        I.zaehlen(self.pos(inv, self.sn), 0, self.zaehler)
        I.zaehlung_abschliessen(inv, self.zaehler)
        I.freigeben(inv, self.freigeber)
        inv.refresh_from_db()
        d = I.bewertung(inv)
        self.assertTrue(d["gebucht"])
        self.assertEqual((d["summen"]["mehr"], d["summen"]["minder"]), (Decimal("20.00"), Decimal("-50.00")))
        self.assertEqual(d["summen"]["ist"], Decimal("240.00"))
        csv = I.bewertung_csv(d)
        self.assertIn("T-9001", csv)
        self.assertIn("Summe", csv)
        self.assertIn("Freigegeben", I.protokoll_csv(inv))

    def test_permanente_inventur_bucht_zum_freigabedatum(self):
        from datetime import timedelta

        from django.utils import timezone

        stichtag = timezone.localdate() - timedelta(days=3)
        inv = self.inventur(art=Inventur.Art.PERMANENT, artikel_praefix="T-9002", stichtag=stichtag)
        I.zaehlen(self.pos(inv, self.a2), 39, self.zaehler)
        I.zaehlen(self.pos(inv, self.a2), 39, self.zaehler)
        I.zaehlung_abschliessen(inv, self.zaehler)
        I.freigeben(inv, self.freigeber)
        self.assertEqual(self.pos(inv, self.a2).bewegung.buchungsdatum, timezone.localdate())

    def test_zurueckweisen_und_storno(self):
        inv = self.inventur(zweitzaehlung=False)
        for a in (self.a1, self.a2, self.sn):
            I.zaehlen(self.pos(inv, a), 1, self.zaehler)
        I.zaehlung_abschliessen(inv, self.zaehler)
        with self.assertRaisesMessage(LagerFehler, "nicht in Zählung"):
            I.zaehlen(self.pos(inv, self.a1), 2, self.zaehler)
        with self.assertRaisesMessage(LagerFehler, "Grund"):
            I.zurueckweisen(inv, self.freigeber, "")
        I.zurueckweisen(inv, self.freigeber, "Regal B nachzählen")
        self.assertFalse(inv.auftraege.exclude(status=Zaehlauftrag.Status.OFFEN).exists())
        I.zaehlen(self.pos(inv, self.a1), 100, self.zaehler)
        I.stornieren(inv, self.admin, "Abbruch")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Inventur.Status.STORNIERT)
        self.assertEqual(self.bestand(self.a1, self.platz_a), Decimal("100"))
        with self.assertRaisesMessage(LagerFehler, "Gegenbuchung"):
            I.stornieren(inv, self.admin, "nochmal")

    def test_zaehlauftrag_abschliessen(self):
        inv = self.inventur()
        a = inv.auftraege.get(zone="B")
        with self.assertRaisesMessage(LagerFehler, "noch nicht gezählt"):
            I.auftrag_abschliessen(a, self.zaehler)
        I.zaehlen(self.pos(inv, self.a2), 40, self.zaehler)
        I.auftrag_abschliessen(a, self.zaehler)
        with self.assertRaisesMessage(LagerFehler, "abgeschlossen"):
            I.zaehlen(self.pos(inv, self.a2), 41, self.zaehler)


class ScanTests(Basis):
    def test_scan_codes_und_seriennummer(self):
        inv = self.inventur(zweitzaehlung=False)
        p1 = self.pos(inv, self.a1)
        self.assertEqual(I.scan_aufloesen(inv, p1.code)["positionen"], [p1])
        r = I.scan_aufloesen(inv, "rl-01")
        self.assertEqual((r["typ"], len(r["positionen"])), ("lagerplatz", 2))
        self.assertEqual(I.scan_aufloesen(inv, "4006381333931")["positionen"], [p1])  # EAN
        self.assertEqual(I.scan_aufloesen(inv, "T-9002", self.platz_a)["positionen"], [])  # anderer Platz
        r = I.scan_aufloesen(inv, "SN-T-1")
        self.assertEqual((r["typ"], r["charge"], len(r["positionen"])), ("charge", self.sn1, 1))
        with self.assertRaisesMessage(LagerFehler, "nicht erkannt"):
            I.scan_aufloesen(inv, "UNBEKANNT-42")
        with self.assertRaisesMessage(LagerFehler, "seriennummernpflichtig"):
            I.zaehlen(self.pos(inv, self.sn), 2, self.zaehler)
        # Mobile Seite: Scan der Seriennummer zählt direkt 1
        self.client.force_login(self.zaehler)
        url = reverse("lager:inventur_zaehlen", args=[inv.pk])
        r = self.client.post(url, {"aktion": "scan", "code": "SN-T-1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.pos(inv, self.sn).zaehlung1, Decimal("1"))
        r = self.client.post(url, {"aktion": "scan", "code": p1.code})
        self.assertIn(f"position={p1.pk}", r.url)
        self.assertContains(self.client.get(r.url), 'name="menge"')
        self.client.post(url, {"aktion": "zaehlen", "position": p1.pk, "menge": "60"})
        self.client.post(url, {"aktion": "zaehlen", "position": p1.pk, "menge": "40", "modus": "addieren"})
        self.assertEqual(self.pos(inv, self.a1).zaehlung1, Decimal("100"))

    def test_nachtrag(self):
        inv = self.inventur()
        neu = Artikel.objects.create(artikelnummer="T-9004", bezeichnung="Fund", art="ROHSTOFF",
                                     einheit=self.a1.einheit, steuersatz=self.a1.steuersatz)
        self.client.force_login(self.zaehler)
        url = reverse("lager:inventur_zaehlen", args=[inv.pk])
        r = self.client.post(url, {"aktion": "scan", "code": "T-9004", "platz": self.platz_b.pk})
        self.assertIn(f"nachtrag={neu.pk}", r.url)
        r = self.client.post(url, {"aktion": "nachtrag", "artikel": neu.pk, "platz": self.platz_b.pk})
        pos = inv.positionen.get(artikel=neu)
        self.assertTrue(pos.nachtrag)
        self.assertEqual((pos.sollmenge, pos.zaehlauftrag.zone), (Decimal("0"), "B"))
        self.assertTrue(inv.protokoll.filter(aktion=P.NACHTRAG).exists())
        with self.assertRaisesMessage(LagerFehler, "außerhalb"):
            I.nachtragen(inv, Artikel.objects.exclude(artikelnummer__startswith="T-").first(), self.platz_b)
        with self.assertRaisesMessage(LagerFehler, "Charge angeben"):
            I.nachtragen(inv, self.sn, self.platz_a)


class GobdTests(Basis):
    def _gebucht(self):
        inv = self.inventur(zweitzaehlung=False)
        for a, m in ((self.a1, 99), (self.a2, 40), (self.sn, 1)):
            I.zaehlen(self.pos(inv, a), m, self.zaehler)
        I.zaehlung_abschliessen(inv, self.zaehler)
        I.freigeben(inv, self.freigeber)
        return inv

    def test_protokoll_unveraenderlich(self):
        inv = self._gebucht()
        e = inv.protokoll.first()
        with self.assertRaises(LagerFehler):
            e.save()
        with self.assertRaises(LagerFehler):
            e.delete()
        for sql in ("UPDATE lager_inventurprotokoll SET text = 'x' WHERE id = %s",
                    "DELETE FROM lager_inventurprotokoll WHERE id = %s"):
            with self.subTest(sql), self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as c:
                c.execute(sql, [e.pk])

    def test_gebuchte_inventur_festgeschrieben(self):
        inv = self._gebucht()
        p = self.pos(inv, self.a1)
        for sql, pk in (("UPDATE lager_inventur SET bezeichnung = 'x' WHERE id = %s", inv.pk),
                        ("DELETE FROM lager_inventur WHERE id = %s", inv.pk),
                        ("UPDATE lager_inventurposition SET istmenge = 1 WHERE id = %s", p.pk),
                        ("DELETE FROM lager_inventurposition WHERE id = %s", p.pk)):
            with self.subTest(sql), self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as c:
                c.execute(sql, [pk])
        # Korrektur nur als Gegenbuchung im Lagerjournal
        services.buchen(Art.ZUGANG, self.a1, 1,
                        nach=(self.rl, self.platz_a, FREI), preis=2, grund=f"Korrektur zu {inv.nummer}")
        self.assertEqual(self.bestand(self.a1, self.platz_a), Decimal("100"))
        self.assertEqual(self.pos(inv, self.a1).differenz, Decimal("-1"))

    def test_offene_inventur_bearbeitbar(self):
        inv = self.inventur()
        InventurPosition.objects.filter(inventur=inv).update(zaehlauftrag=None)  # kein Trigger-Fehler
        Inventur.objects.filter(pk=inv.pk).update(bezeichnung="geändert")


class OberflaecheTests(Basis):
    def test_rechte_zaehlen_getrennt_von_freigeben(self):
        inv = self.inventur(zweitzaehlung=False)
        p1 = self.pos(inv, self.a1)
        detail = reverse("lager:inventur", args=[inv.pk])
        aktion = reverse("lager:inventur_aktion", args=[inv.pk])
        self.client.force_login(self.zaehler)
        r = self.client.get(detail)
        self.assertNotContains(r, "Buchbestand</th>")  # Blindzählung
        self.assertEqual(self.client.get(reverse("lager:inventur_bewertung", args=[inv.pk])).status_code, 403)
        self.client.post(detail, {f"menge_{p.pk}": "5" for p in inv.positionen.exclude(artikel=self.sn)}
                         | {f"menge_{self.pos(inv, self.sn).pk}": "1"})
        self.assertEqual(self.pos(inv, self.a1).zaehlung1, Decimal("5"))
        self.client.post(aktion, {"aktion": "abschliessen"})
        inv.refresh_from_db()
        self.assertEqual(inv.status, Inventur.Status.FREIGABE)
        self.assertEqual(self.client.post(aktion, {"aktion": "freigeben"}).status_code, 403)
        self.assertEqual(self.client.post(aktion, {"aktion": "stornieren", "grund": "x"}).status_code, 403)
        self.client.force_login(self.freigeber)
        self.assertEqual(self.client.post(detail, {f"menge_{p1.pk}": "7"}).status_code, 403)  # darf nicht zählen
        self.assertEqual(self.client.get(reverse("lager:inventur_zaehlen", args=[inv.pk])).status_code, 403)
        self.assertContains(self.client.get(detail), "Freigeben und buchen")
        self.client.post(aktion, {"aktion": "freigeben"})
        inv.refresh_from_db()
        self.assertEqual(inv.status, Inventur.Status.GEBUCHT)
        self.assertEqual(self.bestand(self.a1, self.platz_a), Decimal("5"))

    def test_anlage_ueber_oberflaeche_und_seiten(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("lager:inventur_neu"), {
            "lagerort": self.rl.pk, "art": "STICHTAG", "stichtag": "2026-12-31", "verfahren": "SPERRE",
            "artikel_praefix": "T-", "blindzaehlung": "on", "zweitzaehlung": "on", "toleranz_prozent": "2",
            "auftraege_je_zone": "on"})
        inv = Inventur.objects.latest("pk")
        self.assertRedirects(r, reverse("lager:inventur", args=[inv.pk]))
        self.assertEqual((inv.verfahren, inv.toleranz_prozent, inv.auftraege.count()), (V.SPERRE, Decimal("2"), 2))
        for name in ("inventur", "inventur_zaehlen", "inventur_bewertung", "inventur_protokoll"):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(f"lager:{name}", args=[inv.pk])).status_code, 200)
        r = self.client.get(reverse("lager:inventur_bewertung", args=[inv.pk]) + "?format=csv")
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        self.assertContains(self.client.get(reverse("lager:inventur_liste") + "?status=OFFEN"), inv.nummer)

    def test_query_budget_listen(self):
        for i in range(3):
            andere = I.anlegen(self.rl, benutzer=self.admin, artikel_praefix=f"T-900{i + 1}")
            for p in andere.positionen.all():
                I.zaehlen(p, 1, self.zaehler)
        inv = Inventur.objects.get(artikel_praefix="T-9001")
        self.client.force_login(self.admin)
        api = APIClient()
        api.force_authenticate(self.admin)
        urls = [(reverse("lager:inventur_liste"), self.client), (reverse("lager:inventur", args=[inv.pk]), self.client),
                (reverse("lager:inventur_zaehlen", args=[inv.pk]), self.client),
                (reverse("lager:inventur_protokoll", args=[inv.pk]), self.client),
                (reverse("lager:inventur_bewertung", args=[inv.pk]), self.client),
                ("/api/v1/inventuren/", api), (f"/api/v1/inventuren/{inv.pk}/", api),
                ("/api/v1/inventurpositionen/", api), ("/api/v1/inventurprotokoll/", api)]
        for url, client in urls:
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                antwort = client.get(url)
            self.assertEqual(antwort.status_code, 200, url)
            self.assertLessEqual(len(ctx), BUDGET_QUERIES_LISTE, f"{url}: {len(ctx)} Queries")


class ApiTests(Basis):
    def setUp(self):
        self.api = APIClient()

    def test_ablauf_filter_rechte_und_blindzaehlung(self):
        self.api.force_authenticate(self.admin)
        r = self.api.post("/api/v1/inventuren/", {"lagerort": self.rl.pk, "artikel_praefix": "T-",
                                                   "zweitzaehlung": False}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        iid = r.json()["id"]
        self.assertEqual(len(r.json()["auftraege"]), 2)
        self.assertEqual(self.api.post("/api/v1/inventuren/", {"lagerort": self.rl.pk}, format="json").status_code,
                         409)  # Überschneidung
        liste = self.api.get("/api/v1/inventuren/?status=OFFEN&lagerort=%d" % self.rl.pk).json()
        self.assertEqual(liste["count"], 1)
        self.assertIn("results", liste)
        self.assertEqual(liste["results"][0]["anzahl"], 3)

        self.api.force_authenticate(self.zaehler)
        pos = self.api.get(f"/api/v1/inventurpositionen/?inventur={iid}&offen=ja").json()
        self.assertEqual(pos["count"], 3)
        self.assertIsNone(pos["results"][0]["sollmenge"])  # Blindzählung: Buchbestand verdeckt
        p1 = InventurPosition.objects.get(inventur_id=iid, artikel=self.a1)
        r = self.api.post(f"/api/v1/inventuren/{iid}/zaehlen/", {"code": p1.code, "menge": "90"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["istmenge"], "90.000")
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/zaehlen/", {"code": "SN-T-1", "menge": "1"},
                                       format="json").status_code, 200)
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/zaehlen/", {"position": 999999, "menge": "1"},
                                       format="json").status_code, 409)
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/abschliessen/").status_code, 409)  # a2 offen
        p2 = InventurPosition.objects.get(inventur_id=iid, artikel=self.a2)
        self.api.post(f"/api/v1/inventuren/{iid}/zaehlen/", {"position": p2.pk, "menge": "40"}, format="json")
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/abschliessen/").json()["status"], "FREIGABE")
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/freigeben/").status_code, 403)
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/stornieren/", {"grund": "x"}).status_code, 403)

        self.api.force_authenticate(self.freigeber)
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/zaehlen/", {"position": p2.pk, "menge": "1"},
                                       format="json").status_code, 403)
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/zurueckweisen/", {}).status_code, 400)
        r = self.api.post(f"/api/v1/inventuren/{iid}/freigeben/")
        self.assertEqual(r.json()["status"], "GEBUCHT")
        self.assertEqual(self.api.post(f"/api/v1/inventuren/{iid}/freigeben/").status_code, 409)
        prot = self.api.get(f"/api/v1/inventurprotokoll/?inventur={iid}&aktion=GEBUCHT").json()
        self.assertEqual(prot["count"], 1)
        self.assertEqual(prot["results"][0]["menge"], "-10.000")
        pos = self.api.get(f"/api/v1/inventurpositionen/?inventur={iid}&artikel={self.a1.pk}").json()["results"][0]
        self.assertEqual((pos["differenz"], pos["wert_differenz"]), ("-10.000", "-20.00"))
        self.api.force_authenticate(self.admin)
        self.assertEqual(self.api.delete(f"/api/v1/inventuren/{iid}/").status_code, 405)
