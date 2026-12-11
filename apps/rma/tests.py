"""Tests Retouren/RMA (P5 Feature B1)."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db.models import Sum
from django.test import TestCase

from apps.lager.models import Bestand, Bestandsart, Lagerbewegung, Lagerort
from apps.stammdaten.models import Artikel, Geschaeftspartner
from apps.vertrieb import services as VS

from . import services as S
from .models import RMAFehler, Rueckgabe, Rueckgabeposition, Rueckgabeprotokoll

D = Decimal
St = Rueckgabe.Status
E = Rueckgabeposition.Entscheidung


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        User = get_user_model()
        cls.admin = User.objects.get(username="admin")
        cls.vt = User.objects.get(username="vertrieb")
        cls.lg = User.objects.get(username="lager")
        cls.gast = User.objects.get(username="gast")
        cls.mueller = Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH")
        cls.weber = Geschaeftspartner.objects.get(name="Autoteile Weber AG")
        cls.f5000 = Artikel.objects.get(artikelnummer="F-5000")
        cls.f5010 = Artikel.objects.get(artikelnummer="F-5010")
        cls.fl = Lagerort.objects.get(code="FL")

    def bestand(self, artikel, art=Bestandsart.FREI):
        return Bestand.objects.filter(artikel=artikel, lagerort=self.fl, bestandsart=art).aggregate(
            s=Sum("menge"))["s"] or D(0)

    def lieferung(self, partner=None, positionen=None, rechnung=True):
        partner = partner or self.mueller
        positionen = positionen or [(self.f5000, 10), (self.f5010, 2)]
        a = VS.auftrag_anlegen(partner, [{"artikel": art, "menge": m} for art, m in positionen], self.vt)
        a = VS.auftrag_bestaetigen(a, self.vt)
        lf = VS.warenausgang_buchen(VS.lieferung_anlegen(a, benutzer=self.lg), self.lg)
        if rechnung:
            VS.rechnung_erstellen([lf], self.vt)
            lf.refresh_from_db()
        return lf

    def rma(self, lf, mengen=None, grund="DEFEKT", **kw):
        mengen = mengen or {self.f5000: 3}
        pos = {p.auftrag_position.artikel_id: p for p in lf.positionen.select_related("auftrag_position")}
        return S.rueckgabe_anlegen(positionen=[{"lieferposition": pos[a.pk], "menge": m, "grund": grund}
                                               for a, m in mengen.items()], lieferung=lf, benutzer=self.vt, **kw)


class AblaufTests(Basis):
    def test_gutschrift_ablauf(self):
        lf = self.lieferung()
        r = self.rma(lf)
        self.assertEqual(r.status, St.ANGELEGT)
        self.assertTrue(r.nummer.startswith("RMA-"))
        self.assertEqual(r.kunde, self.mueller)
        S.genehmigen(r, self.admin)
        frei = self.bestand(self.f5000)
        S.wareneingang_buchen(r, self.lg)
        self.assertEqual(self.bestand(self.f5000, Bestandsart.GESPERRT), 3)
        pos = r.positionen.get()
        S.befund_erfassen(pos, "Gehäuse gerissen", self.lg)
        S.entscheiden(r, {pos.pk: E.LAGER}, self.admin)
        self.assertEqual(self.bestand(self.f5000), frei + 3)
        r = S.erledigen(r, Rueckgabe.Erledigungsart.GUTSCHRIFT, self.admin)
        self.assertEqual(r.status, St.ERLEDIGT)
        self.assertEqual(r.gutschrift_betrag, r.warenwert)
        from . import pdf
        from pypdf import PdfReader
        import io
        for f in (pdf.rma_beleg_pdf, pdf.retourenschein_pdf):
            daten = f(r)
            text = PdfReader(io.BytesIO(daten)).pages[0].extract_text()
            self.assertIn(r.nummer, text)
        from apps.druck.services import QUELLEN
        self.assertIn("rma_beleg", QUELLEN)
        from apps.workflows.prozesse import holen
        self.assertIsNotNone(holen("rma.genehmigung"))
        self.assertTrue(Lagerbewegung.objects.filter(quelle="rma", quelle_id=r.pk).count() == 2)
        self.assertEqual(r.protokoll.count(), 6)


class OberflaecheTests(Basis):
    def test_seiten(self):
        from django.urls import reverse
        lf = self.lieferung()
        self.client.force_login(self.admin)
        antwort = self.client.post(reverse("rma:neu"), {
            "lieferung": lf.pk, "datum": "2026-12-11", "kunde_referenz": "K-1", "beschreibung": "defekt",
            **{f"menge_{lp.pk}": "1" for lp in lf.positionen.all()},
            **{f"grund_{lp.pk}": "DEFEKT" for lp in lf.positionen.all()}})
        r = Rueckgabe.objects.get()
        self.assertRedirects(antwort, reverse("rma:detail", args=[r.pk]))
        for status in ("ANGELEGT", "GENEHMIGT", "EINGEGANGEN", "GEPRUEFT", "ERLEDIGT"):
            r.refresh_from_db()
            self.assertEqual(r.status, status)
            self.assertEqual(self.client.get(reverse("rma:detail", args=[r.pk])).status_code, 200)
            if status == "ANGELEGT":
                self.client.post(reverse("rma:aktion", args=[r.pk, "genehmigen"]))
            elif status == "GENEHMIGT":
                self.client.post(reverse("rma:wareneingang", args=[r.pk]), {"datum": "2026-12-11"})
            elif status == "EINGEGANGEN":
                for p in r.positionen.all():
                    self.client.post(reverse("rma:befund", args=[r.pk, p.pk]), {"befund": "ok"})
                self.client.post(reverse("rma:entscheiden", args=[r.pk]),
                                 {f"entscheidung_{p.pk}": "LAGER" for p in r.positionen.all()})
            elif status == "GEPRUEFT":
                self.client.post(reverse("rma:erledigen", args=[r.pk]), {"art": "GUTSCHRIFT", "kosten": "12.50"})
        for name in ("rma:index", "rma:neu", "rma:auswertung"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(self.client.get(reverse("rma:neu") + "?lieferschein=" + lf.beleg.nummer).status_code, 200)
        self.assertEqual(self.client.get(reverse("rma:pdf", args=[r.pk, "beleg"]))["Content-Type"], "application/pdf")
        self.assertContains(self.client.get(reverse("vertrieb:lieferschein", args=[lf.pk])), "Retoure anlegen")
        self.assertEqual(self.client.get(reverse("core:hilfe_artikel", args=["rma"])).status_code, 200)


# ---------------------------------------------------------------- Status, Mengen, Gewährleistung

class StatusTests(Basis):
    def test_statusuebergaenge_und_fehler(self):
        lf = self.lieferung()
        r = self.rma(lf)
        for f in (lambda: S.wareneingang_buchen(r, self.lg), lambda: S.entscheiden(r, {}, self.admin),
                  lambda: S.erledigen(r, "GUTSCHRIFT", self.admin)):
            with self.assertRaises(RMAFehler):
                f()
        with self.assertRaisesMessage(RMAFehler, "Ablehnungsgrund"):
            S.ablehnen(r, self.admin, "")
        S.genehmigen(r, self.admin)
        with self.assertRaises(RMAFehler):
            S.genehmigen(r, self.admin)
        with self.assertRaisesMessage(RMAFehler, "Stornogrund"):
            S.stornieren(r, self.admin)
        r = S.stornieren(r, self.admin, "Kunde behält die Ware")
        self.assertEqual(r.status, St.STORNIERT)
        with self.assertRaises(RMAFehler):
            S.stornieren(r, self.admin, "nochmal")
        r2 = self.rma(lf)
        r2 = S.ablehnen(r2, self.admin, "Nutzungsspuren")
        self.assertEqual((r2.status, r2.ablehngrund), (St.ABGELEHNT, "Nutzungsspuren"))
        self.assertEqual([p.aktion for p in r2.protokoll.order_by("pk")], ["ANGELEGT", "ABGELEHNT"])
        self.assertEqual(r2.protokoll.order_by("pk").last().status_vorher, St.ANGELEGT)
        self.assertNotEqual(r.nummer, r2.nummer)
        self.assertFalse(Lagerbewegung.objects.filter(quelle="rma").exists())

    def test_mengenpruefung(self):
        lf = self.lieferung()
        with self.assertRaisesMessage(RMAFehler, "größer als geliefert"):
            self.rma(lf, {self.f5000: 11})
        self.rma(lf, {self.f5000: 7})
        with self.assertRaisesMessage(RMAFehler, "noch retournierbar (3)"):
            self.rma(lf, {self.f5000: 4})
        r = self.rma(lf, {self.f5000: 3})
        S.stornieren(r, self.admin, "Irrtum")  # stornierte Mengen werden wieder frei
        self.rma(lf, {self.f5000: 3})
        with self.assertRaisesMessage(RMAFehler, "größer als 0"):
            self.rma(lf, {self.f5010: 0})
        with self.assertRaisesMessage(RMAFehler, "Rückgabegrund"):
            self.rma(lf, {self.f5010: 1}, grund="GIBTSNICHT")
        with self.assertRaisesMessage(RMAFehler, "Kunde passt nicht"):
            self.rma(lf, {self.f5010: 1}, kunde=self.weber)
        with self.assertRaisesMessage(RMAFehler, "mindestens eine Position"):
            S.rueckgabe_anlegen(positionen=[], kunde=self.mueller)

    def test_gewaehrleistung_kulanz_und_freie_retoure(self):
        from dateutil.relativedelta import relativedelta

        lf = self.lieferung()
        r = self.rma(lf)
        self.assertEqual(r.lieferdatum, lf.lieferdatum)
        self.assertEqual(r.gewaehrleistung_bis, lf.lieferdatum + relativedelta(months=24))
        self.assertFalse(r.kulanz)
        frei = S.rueckgabe_anlegen(kunde=self.weber, benutzer=self.vt, positionen=[
            {"artikel": self.f5010, "menge": 1, "grund": "TRANSPORT", "einzelpreis": "150"}])
        self.assertIsNone(frei.lieferung)
        self.assertIsNone(frei.gewaehrleistung_bis)
        self.assertEqual(frei.warenwert, D("150.00"))
        spaet = self.rma(lf, {self.f5010: 1}, datum=lf.lieferdatum + relativedelta(months=25))
        self.assertTrue(spaet.kulanz)
        self.assertIn("Kulanz", spaet.protokoll.get().text)


# ---------------------------------------------------------------- Lager, Charge, Regress, Erledigungsarten

class LagerTests(Basis):
    def test_entscheidungen_buchen_lager(self):
        lf = self.lieferung(positionen=[(self.f5000, 10), (self.f5010, 4)])
        r = self.rma(lf, {self.f5000: 4, self.f5010: 2})
        S.genehmigen(r, self.admin)
        frei_vorher, frei_10 = self.bestand(self.f5000), self.bestand(self.f5010)
        S.wareneingang_buchen(r, self.lg)
        eing = Lagerbewegung.objects.filter(quelle="rma", quelle_id=r.pk)
        self.assertEqual(eing.count(), 2)
        self.assertTrue(all(b.nach_bestandsart == Bestandsart.GESPERRT for b in eing))
        self.assertEqual(self.bestand(self.f5000), frei_vorher)  # nichts in den freien Bestand
        p5000 = r.positionen.get(artikel=self.f5000)
        p5010 = r.positionen.get(artikel=self.f5010)
        orig = p5000.lieferposition.lagerbewegung
        self.assertEqual(p5000.bewegung_eingang.bewertungspreis, orig.bewertungspreis)
        with self.assertRaisesMessage(RMAFehler, "alle Positionen"):
            S.entscheiden(r, {p5000.pk: E.LAGER}, self.admin)
        S.entscheiden(r, {p5000.pk: E.SPERRLAGER, p5010.pk: E.VERSCHROTTUNG}, self.admin)
        self.assertEqual(self.bestand(self.f5000, Bestandsart.GESPERRT), 4)
        self.assertEqual(self.bestand(self.f5010, Bestandsart.GESPERRT), 0)
        self.assertEqual(self.bestand(self.f5010), frei_10)
        p5010.refresh_from_db()
        self.assertEqual(p5010.bewegung_entscheidung.art, "ABGANG")
        self.assertEqual(Lagerbewegung.objects.filter(quelle="rma", quelle_id=r.pk).count(), 3)
        r = S.erledigen(r, Rueckgabe.Erledigungsart.ERSATZ, self.admin, kosten="25")
        a = r.ersatzauftrag
        self.assertEqual(a.partner, self.mueller)
        self.assertEqual(sorted(p.menge for p in a.positionen.all()), [D(2), D(4)])
        self.assertTrue(all(p.einzelpreis == 0 for p in a.positionen.all()))
        self.assertEqual(r.kosten, D("25.00"))

    def test_charge_regress_lieferant(self):
        from apps.qualitaet.models import Abweichung

        r1000 = Artikel.objects.get(artikelnummer="R-1000")
        rl = Lagerort.objects.get(code="RL")
        a = VS.auftrag_anlegen(self.weber, [{"artikel": r1000, "menge": 5, "einzelpreis": D("12")}], self.vt)
        a = VS.auftrag_bestaetigen(a, self.vt)
        lf = VS.warenausgang_buchen(VS.lieferung_anlegen(a, benutzer=self.lg, lagerort=rl), self.lg)
        lp = lf.positionen.get()
        self.assertIsNotNone(lp.charge)
        with self.assertRaisesMessage(RMAFehler, "chargen-/seriennummernpflichtig"):
            S.rueckgabe_anlegen(kunde=self.weber, positionen=[{"artikel": r1000, "menge": 1, "grund": "QUALITAET"}])
        r = S.rueckgabe_anlegen(lieferung=lf, benutzer=self.vt,
                                positionen=[{"lieferposition": lp, "menge": 2, "grund": "QUALITAET"}])
        pos = r.positionen.get()
        self.assertEqual(pos.charge, lp.charge)
        self.assertEqual(pos.einzelpreis, D("12"))
        S.genehmigen(r, self.admin)
        S.wareneingang_buchen(r, self.lg)
        self.assertEqual(Bestand.objects.get(artikel=r1000, lagerort=self.fl, charge=lp.charge,
                                             bestandsart=Bestandsart.GESPERRT).menge, 2)
        S.befund_erfassen(pos, "Maßabweichung", self.lg)
        S.entscheiden(r, {pos.pk: E.LIEFERANT}, self.admin)
        pos.refresh_from_db()
        self.assertEqual(pos.lieferant, lp.charge.lieferant)
        ab = pos.abweichung
        self.assertIsInstance(ab, Abweichung)
        self.assertEqual((ab.lieferant, ab.charge, ab.menge_betroffen), (lp.charge.lieferant, lp.charge, D(2)))
        self.assertIn(r.nummer, ab.titel)
        self.assertIn("Maßabweichung", ab.beschreibung)
        self.assertEqual(pos.bewegung_entscheidung.charge, lp.charge)
        self.assertEqual(Bestand.objects.filter(artikel=r1000, lagerort=self.fl, charge=lp.charge).aggregate(
            s=Sum("menge"))["s"] or 0, 0)
        self.assertEqual(r.lieferung.rueckgaben.get(), r)

    def test_reparatur_und_ablehnung(self):
        lf = self.lieferung(rechnung=False)
        r = self.rma(lf, {self.f5000: 2, self.f5010: 1})
        S.genehmigen(r, self.admin)
        S.wareneingang_buchen(r, self.lg)
        p1, p2 = r.positionen.order_by("position")
        S.entscheiden(r, {p1.pk: E.NACHARBEIT, p2.pk: E.KUNDE}, self.admin)
        self.assertEqual(self.bestand(self.f5000, Bestandsart.GESPERRT), 2)
        with self.assertRaisesMessage(RMAFehler, "Rechnung"):
            S.erledigen(r, "GUTSCHRIFT", self.admin)
        with self.assertRaisesMessage(RMAFehler, "begründen"):
            S.erledigen(r, "ABLEHNUNG", self.admin)
        with self.assertRaisesMessage(RMAFehler, "negativ"):
            S.erledigen(r, "REPARATUR", self.admin, kosten="-1")
        r = S.erledigen(r, "REPARATUR", self.admin, kosten="40")
        self.assertEqual(self.bestand(self.f5000, Bestandsart.GESPERRT), 0)
        p1.refresh_from_db()
        self.assertEqual(p1.bewegung_erledigung.art, "ABGANG")
        r2 = self.rma(lf, {self.f5000: 1})
        S.genehmigen(r2, self.admin)
        S.wareneingang_buchen(r2, self.lg)
        S.entscheiden(r2, {r2.positionen.get().pk: E.KUNDE}, self.admin)
        r2 = S.erledigen(r2, "ABLEHNUNG", self.admin, "Kein Mangel feststellbar")
        self.assertEqual((r2.status, r2.ablehngrund), (St.ERLEDIGT, "Kein Mangel feststellbar"))


# ---------------------------------------------------------------- Gutschrift, Fibu, GoBD

class GutschriftGoBDTests(Basis):
    def test_gutschrift_belegweg_fibu_hashkette(self):
        from apps.belege import services as belege
        from apps.fibu import services as fibu
        from apps.fibu.models import Buchung

        lf = self.lieferung()
        r = self.rma(lf, {self.f5000: 3, self.f5010: 1})
        S.genehmigen(r, self.admin)
        S.wareneingang_buchen(r, self.lg)
        p1, p2 = r.positionen.order_by("position")
        S.entscheiden(r, {p1.pk: E.LAGER, p2.pk: E.KUNDE}, self.admin)  # KUNDE → nicht gutschreiben
        r = S.erledigen(r, "GUTSCHRIFT", self.admin, "Kulanz")
        gs = r.gutschrift
        self.assertEqual(gs.belegart, "GUTSCHRIFT")
        self.assertEqual(r.rechnung, lf.rechnung)
        self.assertEqual(r.gutschrift_betrag, gs.summe_netto)
        self.assertEqual(gs.summe_netto, p1.wert)
        self.assertEqual([(p.artikel_id, p.menge) for p in gs.positionen.all()], [(self.f5000.pk, D(3))])
        self.assertIsNotNone(gs.pruefsumme)
        self.assertTrue(Buchung.objects.filter(quelle="beleg", quelle_id=str(gs.pk)).exists())
        self.assertEqual(belege.kette_pruefen()[1], [])
        self.assertEqual(fibu.kette_pruefen()[1], [])
        self.assertIn(gs.nummer, r.protokoll.get(aktion="ERLEDIGT").text)

    def test_protokoll_unveraenderbar_und_nie_loeschen(self):
        from django.db import DatabaseError, transaction

        r = self.rma(self.lieferung(rechnung=False))
        p = r.protokoll.get()
        for sql in ("UPDATE rma_rueckgabeprotokoll SET text='x' WHERE id=%s",
                    "DELETE FROM rma_rueckgabeprotokoll WHERE id=%s"):
            with self.subTest(sql), self.assertRaises(DatabaseError), transaction.atomic():
                from django.db import connection
                with connection.cursor() as c:
                    c.execute(sql, [p.pk])
        with self.assertRaises(DatabaseError), transaction.atomic():
            Rueckgabeprotokoll.objects.filter(pk=p.pk).update(text="x")
        with self.assertRaises(RMAFehler):
            r.delete()
        self.assertEqual(Rueckgabeprotokoll.objects.get(pk=p.pk).text, p.text)
        from apps.core.models import Nummernkreis
        self.assertTrue(Nummernkreis.objects.filter(code="RMA").exists())


# ---------------------------------------------------------------- Statistik

class StatistikTests(Basis):
    def test_quoten_gruende_kennzahlen(self):
        lf = self.lieferung(positionen=[(self.f5000, 10), (self.f5010, 4)])
        lf2 = self.lieferung(partner=self.weber, positionen=[(self.f5000, 10)], rechnung=False)
        r1 = self.rma(lf, {self.f5000: 2, self.f5010: 1})
        self.rma(lf2, {self.f5000: 3}, grund="TRANSPORT")
        S.stornieren(self.rma(lf2, {self.f5000: 5}), self.admin, "zählt nicht")
        von, bis = S.standard_zeitraum()
        art = {z["artikelnummer"]: z for z in S.quote_je_artikel(von, bis)}
        g5000 = art["F-5000"]["geliefert"]
        self.assertEqual(art["F-5000"]["retourniert"], 5)
        self.assertEqual(art["F-5000"]["quote"], (D(500) / g5000).quantize(D("0.1")))
        self.assertEqual(art["F-5000"]["rueckgaben"], 2)
        kd = {z["kunde"]: z for z in S.quote_je_kunde(von, bis)}
        self.assertEqual(kd[self.mueller.name]["rueckgaben"], 1)
        self.assertEqual(kd[self.mueller.name]["warenwert"], r1.warenwert)
        self.assertEqual(kd[self.weber.name]["retourniert"], 3)
        gr = {z["code"]: z for z in S.gruende(von, bis)}
        self.assertEqual((gr["DEFEKT"]["positionen"], gr["TRANSPORT"]["positionen"]), (2, 1))
        self.assertEqual(gr["DEFEKT"]["anteil"], D("66.7"))
        k = S.kennzahlen(von, bis)
        self.assertEqual((k["rueckgaben"], k["retourniert"]), (2, 6))
        self.assertEqual(k["offen"], {"ANGELEGT": 2})
        self.assertEqual(S.quote_je_artikel(von, bis, kunde=self.weber)[0]["retourniert"], 3)

    def test_berichte_und_widget(self):
        from django.urls import reverse
        from apps.reporting import registry
        from apps.reporting.filter import bereinigen

        r = self.rma(self.lieferung())
        von, bis = S.standard_zeitraum()
        for code in ("rma.quote_artikel", "rma.quote_kunde", "rma.gruende"):
            b = registry.holen(code)
            werte, fehler = bereinigen(b, {"von": von.isoformat(), "bis": bis.isoformat()})
            self.assertIsNone(fehler)
            self.assertTrue(b.ausfuehren(werte)["zeilen"], code)
        self.client.force_login(self.vt)
        self.assertContains(self.client.get(reverse("core:dashboard_widget", args=["retouren"])), r.nummer)


# ---------------------------------------------------------------- Rechte

class RechteTests(Basis):
    def test_rechte_getrennt(self):
        from django.urls import reverse

        lf = self.lieferung()
        r = self.rma(lf)
        self.client.force_login(self.lg)  # Lagerist: lesen + anlegen (WE/Befund), nicht genehmigen/entscheiden
        self.assertEqual(self.client.post(reverse("rma:aktion", args=[r.pk, "genehmigen"])).status_code, 403)
        S.genehmigen(r, self.admin)
        self.client.post(reverse("rma:wareneingang", args=[r.pk]), {"datum": "2026-12-11"})
        r.refresh_from_db()
        self.assertEqual(r.status, St.EINGEGANGEN)
        pos = r.positionen.get()
        self.assertEqual(self.client.post(reverse("rma:entscheiden", args=[r.pk]),
                                          {f"entscheidung_{pos.pk}": "LAGER"}).status_code, 403)
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("rma:detail", args=[r.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("rma:neu")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("rma:detail", args=[r.pk])), "Entscheidung speichern")
        leitung = get_user_model().objects.get(username="leitung")
        self.client.force_login(leitung)  # Leitung darf entscheiden, aber keinen Antrag anlegen
        self.assertEqual(self.client.get(reverse("rma:neu")).status_code, 403)
        self.client.post(reverse("rma:entscheiden", args=[r.pk]), {f"entscheidung_{pos.pk}": "LAGER"})
        r.refresh_from_db()
        self.assertEqual(r.status, St.GEPRUEFT)
        ohne = get_user_model().objects.create_user("rma_ohne", "o@example.invalid", "geheim12345")
        self.client.force_login(ohne)
        self.assertEqual(self.client.get(reverse("rma:index")).status_code, 403)


# ---------------------------------------------------------------- Druck über A1

class DruckTests(Basis):
    def test_druck_ueber_druckverwaltung(self):
        import tempfile
        from unittest import mock

        from django.test import override_settings
        from apps.druck import services as DS
        from apps.druck.models import Belegart, Drucker, Druckregel
        from apps.druck.tests import FakeAdapter

        fake = FakeAdapter()
        r = self.rma(self.lieferung(rechnung=False))
        d = Drucker.objects.create(name="Retouren", warteschlange="Retouren_Laser")
        Druckregel.objects.create(belegart=Belegart.SONSTIGE, drucker=d)
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp, ERP_DRUCK_SOFORT="ja"), \
                mock.patch("apps.druck.adapter.adapter_holen", return_value=fake):
            for code in ("rma_beleg", "rma_retourenschein"):
                auftrag = DS.quelle_drucken(code, r.pk, self.vt)
                self.assertEqual(auftrag.drucker, d)
                self.assertEqual(auftrag.quelle_id, r.pk)
        self.assertEqual(len(fake.gesendet), 2)
        self.assertTrue(fake.gesendet[0]["daten"].startswith(b"%PDF"))
        self.assertEqual(r.protokoll.filter(aktion="DRUCK").count(), 2)
        with self.assertRaises(Exception):
            DS.quelle_holen("rma_beleg", r.pk, get_user_model().objects.create_user("rma_x", "x@e.invalid", "g12345678"))


# ---------------------------------------------------------------- REST-API und Query-Budget

class ApiTests(Basis):
    def setUp(self):
        from rest_framework.test import APIClient

        self.api = APIClient()

    def test_ablauf_filter_pagination_rechte(self):
        lf = self.lieferung()
        lp = lf.positionen.get(auftrag_position__artikel=self.f5000)
        self.api.force_authenticate(self.vt)
        a = self.api.post("/api/v1/rma/rueckgaben/", {"lieferung": lf.pk, "kunde_referenz": "API-1", "positionen": [
            {"lieferposition": lp.pk, "menge": "2", "grund": "DEFEKT", "fehlerbeschreibung": "klemmt"}]},
            format="json")
        self.assertEqual(a.status_code, 201, a.content)
        rid = a.json()["id"]
        self.assertEqual(a.json()["positionen"][0]["chargennummer"], None)
        zu_viel = self.api.post("/api/v1/rma/rueckgaben/", {"lieferung": lf.pk, "positionen": [
            {"lieferposition": lp.pk, "menge": "99", "grund": "DEFEKT"}]}, format="json")
        self.assertEqual(zu_viel.status_code, 409)
        self.assertIn("fehler", zu_viel.json())
        self.assertEqual(self.api.post(f"/api/v1/rma/rueckgaben/{rid}/genehmigen/").status_code, 403)
        self.assertEqual(self.api.post(f"/api/v1/rma/rueckgaben/{rid}/wareneingang/", {}).status_code, 409)
        self.assertEqual(self.api.delete(f"/api/v1/rma/rueckgaben/{rid}/").status_code, 405)
        self.api.force_authenticate(self.admin)
        self.assertEqual(self.api.post(f"/api/v1/rma/rueckgaben/{rid}/genehmigen/").json()["status"], "GENEHMIGT")
        self.assertEqual(self.api.post(f"/api/v1/rma/rueckgaben/{rid}/wareneingang/", {}).json()["status"],
                         "EINGEGANGEN")
        pid = self.api.get(f"/api/v1/rma/rueckgaben/{rid}/").json()["positionen"][0]["id"]
        self.assertEqual(self.api.post(f"/api/v1/rma/rueckgaben/{rid}/befund/", {"position": pid, "befund": "ok"},
                                       format="json").status_code, 200)
        e = self.api.post(f"/api/v1/rma/rueckgaben/{rid}/entscheiden/",
                          {"entscheidungen": [{"position": pid, "entscheidung": "LAGER"}]}, format="json")
        self.assertEqual(e.json()["status"], "GEPRUEFT")
        e = self.api.post(f"/api/v1/rma/rueckgaben/{rid}/erledigen/", {"art": "GUTSCHRIFT", "kosten": "5"},
                          format="json")
        self.assertEqual(e.status_code, 200, e.content)
        self.assertTrue(e.json()["gutschrift_nummer"])
        self.rma(lf, {self.f5010: 1})
        liste = self.api.get("/api/v1/rma/rueckgaben/?status=ERLEDIGT").json()
        self.assertEqual((liste["count"], liste["results"][0]["id"]), (1, rid))
        self.assertEqual(self.api.get("/api/v1/rma/rueckgaben/?offen=ja").json()["count"], 1)
        self.assertEqual(self.api.get(f"/api/v1/rma/rueckgaben/?artikel={self.f5010.pk}").json()["count"], 1)
        self.assertEqual(self.api.get("/api/v1/rma/rueckgaben/?grund=DEFEKT").json()["count"], 2)
        self.assertEqual(self.api.get("/api/v1/rma/rueckgaben/?q=API-1").json()["count"], 1)
        self.assertEqual(self.api.get("/api/v1/rma/rueckgaben/?status=QUATSCH").status_code, 400)
        self.assertEqual(self.api.get("/api/v1/rma/rueckgaben/?page_size=1").json()["count"], 2)
        self.assertEqual(len(self.api.get("/api/v1/rma/rueckgaben/?page_size=1").json()["results"]), 1)
        prot = self.api.get(f"/api/v1/rma/protokoll/?rueckgabe={rid}").json()
        self.assertEqual(prot["count"], 6)
        self.assertEqual(self.api.post("/api/v1/rma/protokoll/", {}).status_code, 405)
        self.assertEqual(self.api.get("/api/v1/rma/gruende/").json()["count"], 7)
        st = self.api.get("/api/v1/rma/statistik/").json()
        self.assertEqual(st["kennzahlen"]["rueckgaben"], 2)
        self.assertEqual(self.api.get("/api/v1/rma/statistik/?von=2026-12-31&bis=2026-01-01").status_code, 400)
        self.api.force_authenticate(self.gast)
        self.assertEqual(self.api.get("/api/v1/rma/rueckgaben/").status_code, 200)
        self.assertEqual(self.api.post(f"/api/v1/rma/rueckgaben/{rid}/stornieren/", {"grund": "x"}).status_code,
                         403)

    def test_listen_im_budget(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from django.urls import reverse

        from apps.core.performance import BUDGET_QUERIES_LISTE

        lf = self.lieferung(positionen=[(self.f5000, 30), (self.f5010, 6)])
        for _ in range(6):
            r = self.rma(lf, {self.f5000: 2, self.f5010: 1})
        S.genehmigen(r, self.admin)
        self.client.force_login(self.admin)
        self.api.force_authenticate(self.admin)
        for url, client in ((reverse("rma:index"), self.client), (reverse("rma:auswertung"), self.client),
                            (reverse("rma:detail", args=[r.pk]), self.client),
                            ("/api/v1/rma/rueckgaben/", self.api), (f"/api/v1/rma/rueckgaben/{r.pk}/", self.api),
                            ("/api/v1/rma/protokoll/", self.api), ("/api/v1/rma/gruende/", self.api),
                            ("/api/v1/rma/statistik/", self.api)):
            client.get(url)
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                antwort = client.get(url)
            self.assertEqual(antwort.status_code, 200, url)
            self.assertLessEqual(len(ctx), BUDGET_QUERIES_LISTE, f"{url}: {len(ctx)} Queries")
