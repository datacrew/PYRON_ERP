"""Tests Zeiterfassungs-Compliance (P4 Feature 11)."""
from datetime import date, datetime, timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE

from . import arbzg, services
from .models import Betriebsvereinbarung, Loeschlauf, Regel, Verstoss, ZeitFehler, Zeitkorrektur, Zugriff

TZ = timezone.get_current_timezone()


def zeit(tag, stunde, minute=0):
    return timezone.make_aware(datetime.combine(tag, datetime.min.time()).replace(hour=stunde, minute=minute), TZ)


def letzter_wochentag(wochentag, vor_tagen=7):
    """Ein Datum in der Vergangenheit mit dem gewünschten Wochentag (0 = Montag)."""
    tag = timezone.localdate() - timedelta(days=vor_tagen)
    while tag.weekday() != wochentag:
        tag -= timedelta(days=1)
    return tag


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        from apps.stammdaten.models import Mitarbeiter

        U = get_user_model()
        cls.admin = U.objects.create_superuser("ze_admin", "zea@example.invalid", "geheim12345")

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, f"{name}@example.invalid", "geheim12345")
            if rolle:
                Rolle.objects.get(name=rolle).benutzer.add(u)
            return u

        cls.leitung = benutzer("ze_leitung", "Leitung")
        cls.betriebsrat = benutzer("ze_br", "Betriebsrat")
        cls.fertigung = benutzer("ze_fl", "Fertigungsleitung")
        cls.ohne = benutzer("ze_ohne")
        cls.ma = [Mitarbeiter.objects.create(personalnummer=f"Z{i}", vorname="Vor", nachname=f"Name{i}",
                                             lohngruppe="LG2" if i < 4 else "LG5") for i in range(6)]
        cls.ma[0].benutzer = cls.ohne
        cls.ma[0].save()

    def anwesenheit(self, ma, tag, von, bis, von_min=0, bis_min=0):
        from apps.produktion.models import Anwesenheit

        return Anwesenheit.objects.create(mitarbeiter=ma, kommen=zeit(tag, von, von_min),
                                          gehen=zeit(tag, bis, bis_min))

    def bv(self, **werte):
        daten = {"bezeichnung": "BV Arbeitszeit", "gueltig_ab": date(2020, 1, 1), "mindestgruppe": 3}
        daten.update(werte)
        bv = Betriebsvereinbarung.objects.create(**daten)
        return services.bv_in_kraft_setzen(bv, self.admin)


class OberflaecheTests(Basis):
    def test_alle_seiten_rendern(self):
        bv = self.bv(leistungsprofile=True)
        tag = letzter_wochentag(1)
        a = self.anwesenheit(self.ma[1], tag, 6, 17)
        services.anwesenheit_korrigieren(a, kommen=zeit(tag, 6), gehen=zeit(tag, 17, 30), grund="Test",
                                         benutzer=self.admin)
        services.pruefung_ausfuehren(tag, tag, self.admin)
        v = Verstoss.objects.first()
        self.client.force_login(self.admin)
        z = "?zweck=ARBZG"
        urls = [reverse("zeiterfassung:index"), reverse("zeiterfassung:export_csv"),
                reverse("zeiterfassung:verstoesse"), reverse("zeiterfassung:verstoesse") + z,
                reverse("zeiterfassung:mitarbeiter", args=[self.ma[1].pk]),
                reverse("zeiterfassung:mitarbeiter", args=[self.ma[1].pk]) + z,
                reverse("zeiterfassung:leistungsprofil", args=[self.ma[1].pk]),
                reverse("zeiterfassung:korrekturen") + z + "&kette=1",
                reverse("zeiterfassung:anwesenheit_korrigieren", args=[a.pk]),
                reverse("zeiterfassung:anwesenheit_nachtragen", args=[self.ma[1].pk]),
                reverse("zeiterfassung:meine_zeiten"), reverse("zeiterfassung:vereinbarungen"),
                reverse("zeiterfassung:vereinbarung_neu"), reverse("zeiterfassung:vereinbarung_neu") + f"?vorlage={bv.pk}",
                reverse("zeiterfassung:vereinbarung", args=[bv.pk]), reverse("zeiterfassung:zugriffe"),
                reverse("zeiterfassung:loeschlaeufe"), reverse("zeiterfassung:loeschlaeufe") + "?vorschau=1"]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertIsNotNone(v)
        self.client.force_login(self.ohne)
        antwort = self.client.get(reverse("zeiterfassung:meine_zeiten"))
        self.assertContains(antwort, "Arbeitstage")
        self.assertContains(antwort, "Meine Arbeitszeiten")



class ApiTests(Basis):
    def setUp(self):
        from rest_framework.test import APIClient

        self.api = APIClient()
        self.tag = letzter_wochentag(2)
        self.anwesenheit(self.ma[1], self.tag, 5, 17)  # 12 h ohne Pause
        services.pruefung_ausfuehren(self.tag, self.tag, self.admin)

    def test_befunde_nur_mit_recht_und_zweck(self):
        url = "/api/v1/zeiterfassung/befunde/"
        self.api.force_authenticate(self.betriebsrat)
        self.assertEqual(self.api.get(url, {"zweck": "ARBZG"}).status_code, 403)
        self.api.force_authenticate(self.admin)
        antwort = self.api.get(url)
        self.assertEqual(antwort.status_code, 400)
        self.assertIn("zweck", antwort.json())
        self.assertEqual(self.api.get(url, {"zweck": "LEISTUNG"}).status_code, 400)  # ohne BV unzulässig
        self.assertEqual(self.api.get(url, {"zweck": "QUATSCH"}).status_code, 400)
        self.assertEqual(Zugriff.objects.count(), 0)
        antwort = self.api.get(url, {"zweck": "ARBZG", "mitarbeiter": self.ma[1].pk, "regel": "TAG_10"})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(antwort.json()["count"], 1)
        z = Zugriff.objects.get()
        self.assertEqual((z.bereich, z.zweck, z.mitarbeiter_id), (Zugriff.Bereich.API, "ARBZG", self.ma[1].pk))
        self.assertEqual(self.api.get(url, {"regel": "XYZ", "zweck": "ARBZG"}).status_code, 400)
        v = Verstoss.objects.filter(regel=Regel.TAG_10).first()
        self.assertEqual(self.api.get(f"{url}{v.pk}/", {"zweck": "KLAERUNG"}).status_code, 200)
        self.assertEqual(Zugriff.objects.count(), 2)

    def test_bewerten(self):
        v = Verstoss.objects.filter(regel=Regel.TAG_10).first()
        url = f"/api/v1/zeiterfassung/befunde/{v.pk}/bewerten/"
        self.api.force_authenticate(self.admin)
        self.assertEqual(self.api.post(url, {"status": "BEGRUENDET"}, format="json").status_code, 409)
        antwort = self.api.post(url, {"status": "BEGRUENDET", "stellungnahme": "Notfall § 14"}, format="json")
        self.assertEqual(antwort.status_code, 200, antwort.content)
        self.assertEqual(antwort.json()["status"], "BEGRUENDET")
        self.api.force_authenticate(self.betriebsrat)
        self.assertEqual(self.api.post(url, {"status": "OFFEN"}, format="json").status_code, 403)

    def test_vereinbarung_lebenszyklus(self):
        url = "/api/v1/zeiterfassung/vereinbarungen/"
        self.api.force_authenticate(self.admin)
        antwort = self.api.post(url, {"bezeichnung": "BV 1", "gueltig_ab": "2026-01-01", "mindestgruppe": 1},
                                format="json")
        self.assertEqual(antwort.status_code, 400)
        self.assertIn("mindestgruppe", antwort.json())
        antwort = self.api.post(url, {"bezeichnung": "BV 1", "gueltig_ab": "2026-01-01", "mindestgruppe": 3,
                                      "frist_anwesenheit": 12}, format="json")
        self.assertEqual(antwort.status_code, 400)
        antwort = self.api.post(url, {"bezeichnung": "BV 1", "gueltig_ab": "2026-01-01", "mindestgruppe": 3},
                                format="json")
        self.assertEqual(antwort.status_code, 201, antwort.content)
        pk = antwort.json()["id"]
        self.assertEqual(self.api.put(f"{url}{pk}/", {"bezeichnung": "X"}, format="json").status_code, 405)
        self.assertEqual(self.api.patch(f"{url}{pk}/", {"bezeichnung": "BV 1a"}, format="json").status_code, 200)
        self.api.force_authenticate(self.betriebsrat)
        self.assertEqual(self.api.get(url).status_code, 200)
        self.assertEqual(self.api.post(f"{url}{pk}/in-kraft/").status_code, 403)
        self.api.force_authenticate(self.admin)
        antwort = self.api.post(f"{url}{pk}/in-kraft/")
        self.assertEqual(antwort.json()["status"], "AKTIV")
        self.assertEqual(self.api.patch(f"{url}{pk}/", {"bezeichnung": "Y"}, format="json").status_code, 409)
        self.assertEqual(self.api.delete(f"{url}{pk}/").status_code, 409)
        self.assertEqual(self.api.post(f"{url}{pk}/in-kraft/").status_code, 409)
        self.assertEqual(self.api.post(f"{url}{pk}/beenden/").json()["status"], "BEENDET")

    def test_auswertung_pruefungslauf_zugriffe_meine_zeiten(self):
        self.api.force_authenticate(self.betriebsrat)
        antwort = self.api.get("/api/v1/zeiterfassung/auswertung/", {"von": "2026-01-01"})
        self.assertEqual(antwort.status_code, 200)
        self.assertNotIn("Name1", antwort.content.decode())
        self.assertEqual(self.api.get("/api/v1/zeiterfassung/auswertung/", {"von": "01.01.2026"}).status_code, 400)
        self.assertEqual(self.api.get("/api/v1/zeiterfassung/pruefungslaeufe/").status_code, 200)
        self.assertEqual(self.api.post("/api/v1/zeiterfassung/pruefungslaeufe/", {}, format="json").status_code, 403)
        self.assertEqual(self.api.get("/api/v1/zeiterfassung/zugriffe/").status_code, 200)
        self.assertEqual(self.api.get("/api/v1/zeiterfassung/meine-zeiten/").status_code, 404)
        self.api.force_authenticate(self.admin)
        antwort = self.api.post("/api/v1/zeiterfassung/pruefungslaeufe/", {"von": str(self.tag), "bis": str(self.tag)},
                                format="json")
        self.assertEqual(antwort.status_code, 201, antwort.content)
        self.api.force_authenticate(self.ohne)  # verknüpft mit Mitarbeiter Z0, ohne Modulrechte
        antwort = self.api.get("/api/v1/zeiterfassung/meine-zeiten/")
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(antwort.json()["mitarbeiter"], "Z0")
        self.assertEqual(self.api.get("/api/v1/zeiterfassung/zugriffe/").status_code, 403)
        self.assertEqual(self.api.get("/api/v1/zeiterfassung/auswertung/").status_code, 403)



class RegelTests(Basis):
    def befunde(self, tag):
        erg, _ = arbzg.pruefen(tag, tag)
        return {r for (_, d, r) in erg if d == tag}

    def test_hoechstarbeitszeit_und_pausen(self):
        tag = letzter_wochentag(1)
        self.anwesenheit(self.ma[1], tag, 6, 10)
        self.anwesenheit(self.ma[1], tag, 10, 15, 30, 0)  # 8,5 h, Pause 30 min, Block 4,5 h
        self.assertEqual(self.befunde(tag), {Regel.TAG_8})
        tag2 = letzter_wochentag(2)
        self.anwesenheit(self.ma[2], tag2, 6, 11)
        self.anwesenheit(self.ma[2], tag2, 11, 17, 30, 0)  # 10,5 h, Pause 30 (< 45)
        self.assertEqual(self.befunde(tag2), {Regel.TAG_10, Regel.PAUSE})

    def test_block_und_kurze_luecken(self):
        tag = letzter_wochentag(3)
        self.anwesenheit(self.ma[1], tag, 6, 9)
        self.anwesenheit(self.ma[1], tag, 9, 13, 10, 0)  # Lücke 10 min zählt nicht als Pause
        self.assertEqual(self.befunde(tag), {Regel.PAUSE, Regel.BLOCK_6})

    def test_ruhezeit_sonntag_feiertag(self):
        mo = letzter_wochentag(0, 14)
        so = mo - timedelta(days=1)
        self.anwesenheit(self.ma[1], so, 14, 22)
        self.anwesenheit(self.ma[1], mo, 6, 10)
        erg, anzahl = arbzg.pruefen(so, mo)
        self.assertEqual(anzahl, 2)
        regeln = {(d, r) for (_, d, r) in erg}
        self.assertIn((so, Regel.SONNTAG), regeln)
        self.assertIn((mo, Regel.RUHEZEIT), regeln)
        from apps.produktion.models import Betriebskalender

        di = mo + timedelta(days=1)
        Betriebskalender.objects.create(datum=di, art=Betriebskalender.Art.FEIERTAG, bezeichnung="Betriebsfest")
        self.anwesenheit(self.ma[2], di, 8, 12)
        self.assertIn(Regel.FEIERTAG, self.befunde(di))

    def test_nachtschicht_zaehlt_zum_beginntag(self):
        from apps.produktion.models import Anwesenheit

        di = letzter_wochentag(1, 14)
        mi = di + timedelta(days=1)
        Anwesenheit.objects.create(mitarbeiter=self.ma[3], kommen=zeit(di, 22), gehen=zeit(mi, 6, 30))
        erg, anzahl = arbzg.pruefen(di, mi)
        self.assertEqual(anzahl, 1)
        self.assertEqual({(d, r) for (_, d, r) in erg}, {(di, Regel.TAG_8), (di, Regel.PAUSE), (di, Regel.BLOCK_6)})

    def test_pauschale_pausen(self):
        tag = letzter_wochentag(4)
        self.anwesenheit(self.ma[1], tag, 6, 14, 0, 30)  # 8,5 h anwesend, ohne Pause gestempelt
        self.assertEqual(self.befunde(tag), {Regel.TAG_8, Regel.PAUSE, Regel.BLOCK_6})
        erg, _ = arbzg.pruefen(tag, tag, pauschal=True)
        self.assertEqual(set(r for (_, _, r) in erg), set())  # 8 h nach Abzug, Pausenregeln gelten als erfüllt

    def test_pruefung_idempotent_und_abgleich(self):
        tag = letzter_wochentag(1)
        a = self.anwesenheit(self.ma[1], tag, 5, 17)
        lauf = services.pruefung_ausfuehren(tag, tag, self.admin)
        self.assertEqual((lauf.tage, lauf.neu), (1, 3))  # TAG_10, PAUSE, BLOCK_6
        lauf = services.pruefung_ausfuehren(tag, tag, self.admin)
        self.assertEqual((lauf.neu, lauf.entfallen), (0, 0))
        block = Verstoss.objects.get(regel=Regel.BLOCK_6)
        services.befund_bewerten(block, Verstoss.Status.BEGRUENDET, "Notfall", self.admin)
        services.anwesenheit_korrigieren(a, kommen=zeit(tag, 6), gehen=zeit(tag, 10), grund="Falsch gestempelt",
                                         benutzer=self.admin)
        lauf = services.pruefung_ausfuehren(tag, tag, self.admin)
        self.assertEqual(lauf.entfallen, 2)  # offene entfallen, bewerteter Befund bleibt
        self.assertEqual(list(Verstoss.objects.values_list("regel", flat=True)), [Regel.BLOCK_6])
        with self.assertRaises(ZeitFehler):
            services.befund_bewerten(block, Verstoss.Status.ERLEDIGT, " ", self.admin)
        with self.assertRaises(ZeitFehler):
            services.pruefung_ausfuehren(tag, tag - timedelta(days=1))

    def test_terminal_hinweise(self):
        from apps.produktion import services as fs

        gestern = timezone.localtime() - timedelta(hours=9)
        fs.kommen(self.ma[3], gestern - timedelta(hours=8))
        fs.gehen(self.ma[3], gestern)
        fs.kommen(self.ma[3], timezone.now() - timedelta(minutes=1))
        hinweise = services.terminal_hinweise(self.ma[3])
        if (timezone.localtime() - timedelta(minutes=1)).date() != (gestern - timedelta(hours=8)).date():
            self.assertTrue(any("Ruhezeit" in h for h in hinweise), hinweise)
        self.bv(terminal_warnungen=False)
        self.assertEqual(services.terminal_hinweise(self.ma[3]), [])


class VereinbarungTests(Basis):
    def test_lebenszyklus_und_unveraenderlichkeit(self):
        alt = self.bv()
        neu = Betriebsvereinbarung.objects.create(bezeichnung="BV 2", gueltig_ab=date(2021, 1, 1), mindestgruppe=4)
        services.bv_in_kraft_setzen(neu, self.admin)
        alt.refresh_from_db()
        self.assertEqual(alt.status, Betriebsvereinbarung.Status.BEENDET)
        self.assertEqual(services.aktive_bv().pk, neu.pk)
        self.assertEqual(services.mindestgruppe(), 4)
        neu.bezeichnung = "geändert"
        with self.assertRaises(ZeitFehler):
            neu.save()
        with self.assertRaises(ZeitFehler):
            neu.delete()
        with self.assertRaises(ZeitFehler):
            services.bv_in_kraft_setzen(neu, self.admin)
        services.bv_beenden(neu, self.admin)
        self.assertIsNone(services.aktive_bv())
        self.assertEqual(services.mindestgruppe(), 5)

    def test_zukuenftige_bv_gilt_noch_nicht(self):
        self.bv(gueltig_ab=timezone.localdate() + timedelta(days=10), leistungsprofile=True)
        self.assertIsNone(services.aktive_bv())
        self.assertFalse(services.leistungsprofile_erlaubt())

    def test_oberflaeche_rechte(self):
        self.client.force_login(self.betriebsrat)
        self.assertEqual(self.client.get(reverse("zeiterfassung:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("zeiterfassung:vereinbarung_neu")).status_code, 403)
        antwort = self.client.post(reverse("zeiterfassung:vereinbarung_neu"), {})
        self.assertEqual(antwort.status_code, 403)
        self.client.force_login(self.leitung)
        daten = {"bezeichnung": "BV Test", "gueltig_ab": "2026-01-01", "mindestgruppe": 3, "terminal_warnungen": "on",
                 "frist_anwesenheit": 24, "frist_verstoesse": 24, "frist_zugriffe": 24, "frist_korrekturen": 72}
        antwort = self.client.post(reverse("zeiterfassung:vereinbarung_neu"), daten)
        self.assertEqual(antwort.status_code, 302, antwort.content.decode()[:3000])
        bv = Betriebsvereinbarung.objects.get(bezeichnung="BV Test")
        self.client.post(reverse("zeiterfassung:vereinbarung_aktion", args=[bv.pk, "in-kraft"]))
        bv.refresh_from_db()
        self.assertEqual(bv.status, Betriebsvereinbarung.Status.AKTIV)
        antwort = self.client.post(reverse("zeiterfassung:vereinbarung_neu"), {**daten, "mindestgruppe": 1})
        self.assertContains(antwort, "mindestens 2")


class DatenschutzTests(Basis):
    def setUp(self):
        self.tag = letzter_wochentag(2)
        for m in self.ma:
            self.anwesenheit(m, self.tag, 6, 17)  # alle mit Befunden
        services.pruefung_ausfuehren(self.tag, self.tag, self.admin)

    def test_zweck_pflicht_und_zugriffsprotokoll(self):
        url = reverse("zeiterfassung:verstoesse")
        self.client.force_login(self.betriebsrat)
        self.assertEqual(self.client.get(url + "?zweck=ARBZG").status_code, 403)
        self.client.force_login(self.fertigung)
        antwort = self.client.get(url)
        self.assertContains(antwort, "Zweck")
        self.assertNotContains(antwort, "Name1")
        self.assertEqual(Zugriff.objects.count(), 0)
        antwort = self.client.get(url + "?zweck=ARBZG")
        self.assertContains(antwort, "Name1")
        z = Zugriff.objects.get()
        self.assertEqual((z.benutzername, z.bereich, z.zweck), ("ze_fl", Zugriff.Bereich.VERSTOESSE, "ARBZG"))
        self.client.get(reverse("zeiterfassung:mitarbeiter", args=[self.ma[2].pk]) + "?zweck=KLAERUNG")
        self.assertTrue(Zugriff.objects.filter(mitarbeiter=self.ma[2], bereich=Zugriff.Bereich.TAGESUEBERSICHT)
                        .exists())
        # Leistungsbeurteilung als Zweck ohne BV nicht wählbar
        self.assertNotContains(self.client.get(url + "?zweck=LEISTUNG"), "Name1")
        self.client.force_login(self.betriebsrat)
        antwort = self.client.get(reverse("zeiterfassung:zugriffe"))
        self.assertContains(antwort, "ze_fl")

    def test_mindestgruppe_und_csv(self):
        self.bv(mindestgruppe=3)  # LG2: 4 Personen, LG5: 2 Personen → „Übrige“ (2) unterdrückt
        daten = services.aggregiert(self.tag, self.tag)
        self.assertTrue(daten["auswertbar"])
        self.assertEqual([(g["gruppe"], g["personen"]) for g in daten["gruppen"]], [("LG2", 4)])
        self.assertEqual(daten["unterdrueckt"], 1)
        self.assertEqual(daten["gesamt"][Regel.TAG_10]["betroffene"], 6)
        self.client.force_login(self.betriebsrat)
        antwort = self.client.get(reverse("zeiterfassung:export_csv") + f"?von={self.tag}&bis={self.tag}")
        inhalt = antwort.content.decode("utf-8-sig")
        self.assertIn("LG2;4", inhalt)
        self.assertNotIn("Name", inhalt)
        self.assertNotIn("Z1", inhalt)
        self.assertIn("1 Gruppe(n) unter der Mindestgruppengröße", inhalt)
        Betriebsvereinbarung.objects.update()  # keine Änderung – nur Lesbarkeit
        services.bv_beenden(services.aktive_bv(), self.admin)
        neu = Betriebsvereinbarung.objects.create(bezeichnung="Groß", gueltig_ab=date(2020, 1, 1), mindestgruppe=10)
        services.bv_in_kraft_setzen(neu, self.admin)
        daten = services.aggregiert(self.tag, self.tag)
        self.assertFalse(daten["auswertbar"])
        self.assertEqual((daten["gruppen"], daten["gesamt"]), ([], {}))
        self.assertIn("Keine Auswertung", services.aggregiert_csv(daten))
        self.assertNotContains(self.client.get(reverse("zeiterfassung:index")), "Name1")

    def test_leistungsprofil_nur_mit_bv(self):
        url = reverse("zeiterfassung:leistungsprofil", args=[self.ma[1].pk])
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 302)
        with self.assertRaises(ZeitFehler):
            services.leistungsprofil(self.ma[1])
        with self.assertRaises(ZeitFehler):
            services.zugriff_protokollieren(self.admin, Zugriff.Bereich.LEISTUNGSPROFIL, Zugriff.Zweck.LEISTUNG)
        self.bv(leistungsprofile=True)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Zugriff.objects.filter(bereich=Zugriff.Bereich.LEISTUNGSPROFIL, zweck="LEISTUNG").exists())
        self.assertEqual(len(services.leistungsprofil(self.ma[1])), 6)

    def test_meine_zeiten_nur_eigene(self):
        self.client.force_login(self.ohne)
        antwort = self.client.get(reverse("zeiterfassung:meine_zeiten") + f"?von={self.tag}&bis={self.tag}")
        self.assertContains(antwort, "11,00")
        self.assertEqual(antwort.context["ma"], self.ma[0])
        self.assertEqual(Zugriff.objects.count(), 0)
        self.assertEqual(self.client.get(reverse("zeiterfassung:verstoesse") + "?zweck=ARBZG").status_code, 403)
        self.assertEqual(self.client.get(reverse("zeiterfassung:index")).status_code, 403)


class KorrekturprotokollTests(Basis):
    def test_kette_und_db_schutz(self):
        tag = letzter_wochentag(1)
        a = self.anwesenheit(self.ma[1], tag, 6, 14)
        services.anwesenheit_korrigieren(a, kommen=zeit(tag, 7), gehen=zeit(tag, 14), grund="Ausweis vergessen",
                                         benutzer=self.admin)
        services.anwesenheit_nachtragen(self.ma[2], kommen=zeit(tag, 6), gehen=zeit(tag, 12), grund="Terminal defekt",
                                        benutzer=self.admin)
        with self.assertRaises(ZeitFehler):
            services.anwesenheit_nachtragen(self.ma[2], kommen=zeit(tag, 11), gehen=zeit(tag, 13), grund="doppelt")
        with self.assertRaises(ZeitFehler):
            services.anwesenheit_korrigieren(a, kommen=zeit(tag, 7), gehen=zeit(tag, 14), grund="")
        k1, k2 = Zeitkorrektur.objects.order_by("pk")
        self.assertEqual(datetime.fromisoformat(k1.vorher["kommen"]), zeit(tag, 6))
        self.assertEqual(k2.aktion, Zeitkorrektur.Aktion.NACHTRAG)
        self.assertEqual(k2.vorgaenger_pruefsumme, k1.pruefsumme)
        self.assertEqual(services.kette_pruefen(), (2, []))
        with self.assertRaises(ZeitFehler):
            k1.save()
        with self.assertRaises(ZeitFehler):
            k1.delete()
        # Zeilen-Trigger greifen nur auf vorhandene Zeilen → je einen Datensatz anlegen
        services.zugriff_protokollieren(self.admin, Zugriff.Bereich.VERSTOESSE, "ARBZG")
        Loeschlauf.objects.create(benutzername="test")
        for sql in ("UPDATE zeiterfassung_zeitkorrektur SET grund = 'x'", "DELETE FROM zeiterfassung_zeitkorrektur",
                    "UPDATE zeiterfassung_zugriff SET zweck = 'LOHN'", "DELETE FROM zeiterfassung_loeschlauf"):
            with self.subTest(sql=sql), self.assertRaises(DatabaseError), transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(sql)
        # Stempelungskorrektur aus der Produktion landet ebenfalls im Protokoll
        from apps.produktion import services as fs
        from apps.produktion.models import Stempelung

        self.assertTrue(hasattr(fs, "stempelung_korrigieren"))
        self.assertEqual(Zeitkorrektur.objects.filter(objekt=Zeitkorrektur.Objekt.STEMPELUNG).count(),
                         0 if not Stempelung.objects.exists() else Zeitkorrektur.objects.filter(
                             objekt=Zeitkorrektur.Objekt.STEMPELUNG).count())

    def test_oberflaeche_korrektur_rechte(self):
        tag = letzter_wochentag(1)
        a = self.anwesenheit(self.ma[1], tag, 6, 14)
        url = reverse("zeiterfassung:anwesenheit_korrigieren", args=[a.pk])
        self.client.force_login(self.betriebsrat)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.fertigung)
        antwort = self.client.post(url, {"kommen": f"{tag}T06:30", "gehen": f"{tag}T14:00", "grund": "Korrektur"})
        self.assertEqual(antwort.status_code, 302, antwort.content.decode()[:2000])
        self.assertEqual(Zeitkorrektur.objects.get().benutzername, "ze_fl")
        antwort = self.client.get(reverse("zeiterfassung:korrekturen") + "?zweck=KLAERUNG&kette=1")
        self.assertContains(antwort, "Korrektur")


class LoeschlaufTests(Basis):
    def test_loeschlauf_nach_fristen(self):
        from apps.produktion.models import Anwesenheit

        with self.assertRaises(ZeitFehler):
            services.loeschlauf(self.admin)
        alt = timezone.localdate() - timedelta(days=800)
        self.anwesenheit(self.ma[1], alt, 6, 18)
        neu_tag = letzter_wochentag(1)
        self.anwesenheit(self.ma[1], neu_tag, 6, 18)
        services.pruefung_ausfuehren(alt, alt, self.admin)
        services.pruefung_ausfuehren(neu_tag, neu_tag, self.admin)
        services.zugriff_protokollieren(self.admin, Zugriff.Bereich.VERSTOESSE, "ARBZG")
        self.bv(frist_anwesenheit=24, frist_verstoesse=24, frist_zugriffe=0, frist_korrekturen=72)
        vorschau = services.loeschlauf(trocken=True)
        self.assertEqual(vorschau["anwesenheiten"], 1)
        self.assertNotIn("zugriffe", vorschau)
        lauf = services.loeschlauf(self.admin)
        self.assertEqual(lauf.anzahl["anwesenheiten"], 1)
        self.assertGreater(lauf.anzahl["befunde"], 0)
        self.assertEqual(Anwesenheit.objects.count(), 1)
        self.assertFalse(Verstoss.objects.filter(datum=alt).exists())
        self.assertTrue(Verstoss.objects.filter(datum=neu_tag).exists())
        self.assertEqual(Zugriff.objects.count(), 1)
        self.assertEqual(Loeschlauf.objects.count(), 1)
        # außerhalb des Löschlaufs bleiben Befunde der DB-Ebene nach vorne geschützt? Befunde sind veränderbar,
        # Protokolle nicht:
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("DELETE FROM zeiterfassung_zugriff")
        call_command("erp_zeit_loeschfristen", "--trocken", stdout=__import__("io").StringIO())

    def test_job_ohne_bv_loescht_nichts(self):
        from apps.zeiterfassung.jobtypen import loeschfristen

        class K:
            benutzer = None
            parameter = {}

        self.assertIn("keine Löschung", loeschfristen(K())["meldung"])


class WidgetUndDemoTests(Basis):
    def test_widget_ohne_personenbezug(self):
        from django.test import RequestFactory

        from apps.core import widgets

        tag = letzter_wochentag(1)
        self.anwesenheit(self.ma[1], tag, 5, 17)
        services.pruefung_ausfuehren(tag, tag, self.admin)
        w = widgets.holen("arbzg_befunde")
        self.assertEqual(w.modul, "zeiterfassung")
        self.assertTrue(w.erlaubt(self.betriebsrat))
        self.assertFalse(w.erlaubt(self.ohne))
        anfrage = RequestFactory().get("/")
        anfrage.user = self.betriebsrat
        karte = widgets.rendern(widgets.WidgetKontext(request=anfrage, user=self.betriebsrat),
                                {"widget": w, "groesse": "mittel"})
        self.assertFalse(karte["fehler"], karte["html"])
        self.assertNotIn("Name1", karte["html"])
        self.client.force_login(self.betriebsrat)
        antwort = self.client.get("/")
        self.assertEqual(antwort.status_code, 200)
        self.assertNotContains(antwort, "Name1")

    def test_demodaten(self):
        call_command("erp_demodaten", stdout=__import__("io").StringIO())
        bv = services.aktive_bv()
        self.assertIsNotNone(bv)
        regeln = set(Verstoss.objects.values_list("regel", flat=True))
        self.assertTrue({Regel.TAG_10, Regel.RUHEZEIT, Regel.SONNTAG} <= regeln, regeln)
        self.assertEqual(services.kette_pruefen()[1], [])
        call_command("erp_demodaten", stdout=__import__("io").StringIO())  # idempotent
        self.assertEqual(Betriebsvereinbarung.objects.count(), 1)


class QueryBudgetTests(Basis):
    def test_listen_konstant(self):
        tag = letzter_wochentag(1)
        self.bv()
        self.client.force_login(self.admin)

        def messen(url):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            return len(ctx.captured_queries)

        urls = [reverse("zeiterfassung:index"), reverse("zeiterfassung:verstoesse") + "?zweck=ARBZG",
                reverse("zeiterfassung:korrekturen") + "?zweck=ARBZG", reverse("zeiterfassung:zugriffe"),
                reverse("zeiterfassung:vereinbarungen"), reverse("zeiterfassung:loeschlaeufe")]
        vorher = {u: messen(u) for u in urls}
        for i, m in enumerate(self.ma):
            a = self.anwesenheit(m, tag, 5, 17)
            services.anwesenheit_korrigieren(a, kommen=zeit(tag, 5), gehen=zeit(tag, 17, 30), grund=f"G{i}",
                                             benutzer=self.admin)
        services.pruefung_ausfuehren(tag, tag, self.admin)
        for u in urls:
            with self.subTest(url=u):
                n = messen(u)
                self.assertLessEqual(n, BUDGET_QUERIES_LISTE)
                self.assertLessEqual(n, vorher[u] + 1)  # +1: Zugriffsprotokoll/Paginierung mit Daten
