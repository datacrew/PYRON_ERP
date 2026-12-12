"""Tests Preise (P5 E5): Preisfindungsreihenfolge mit allen Ebenen und Prioritäten, Gültigkeitsgrenzen,
Mengenstaffeln, Nettopreisliste, Rabattmatrix-Zellen, Preisherkunft in Angebot/Auftrag/Beleg, festgeschriebene
Belege behalten den Preis, Preisprotokoll mit GoBD-Trigger, Rechte (403), REST-API und Query-Budget."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.stammdaten.models import Artikel, Geschaeftspartner
from apps.vertrieb import services as VS
from apps.vertrieb.models import Kundenpreis

from .models import (Artikelgruppe, ArtikelgruppeZuordnung, Kundengruppe, KundengruppeZuordnung, Preisliste,
                     Preislistenposition, Preisprotokoll, Rabattregel)
from .preisfindung import ZELLEN, preis_ermitteln, preis_finden

D = Decimal
API = "/api/v1/preise"
TAG = date(2026, 6, 15)


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        U = get_user_model()
        cls.admin = U.objects.get(username="admin")

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, password="x", email=f"{name}@example.de")
            if rolle:
                u.groups.add(Rolle.objects.get(name=rolle))
            return u

        cls.pv = benutzer("preis_pv", "Preisverantwortlicher")
        cls.vertrieb = benutzer("preis_vertrieb", "Vertrieb")
        cls.ohne = benutzer("preis_ohne")
        cls.mueller = Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH")
        cls.f5000 = Artikel.objects.get(artikelnummer="F-5000")
        mit_kp = Kundenpreis.objects.values_list("partner_id", flat=True)
        cls.kunde = Geschaeftspartner.objects.filter(ist_kunde=True).exclude(pk__in=[p for p in mit_kp if p]) \
            .order_by("pk").first()
        cls.kunde2 = Geschaeftspartner.objects.filter(ist_kunde=True).exclude(
            pk__in=[p for p in mit_kp if p] + [cls.kunde.pk]).order_by("pk").first()
        cls.artikel = cls.klon("P-1000", D("10.00"))
        cls.artikel2 = cls.klon("P-2000", D("20.00"))
        cls.kg = Kundengruppe.objects.create(code="HANDEL", name="Handel")
        cls.ag = Artikelgruppe.objects.create(code="TEILE", name="Teile")
        KundengruppeZuordnung.objects.create(partner=cls.kunde, gruppe=cls.kg)
        ArtikelgruppeZuordnung.objects.create(artikel=cls.artikel, gruppe=cls.ag)

    @classmethod
    def klon(cls, nummer, preis):
        """Eigener Testartikel (Kopie von F-5000) ohne Kundenpreise aus den Demodaten."""
        a = Artikel.objects.get(artikelnummer="F-5000")
        a.pk = a.id = None
        a._state.adding = True
        a.artikelnummer, a.bezeichnung, a.verkaufspreis, a.aktiv = nummer, f"Testartikel {nummer}", preis, True
        a.save()
        return a

    def liste(self, code, preis, ab=1, artikel=None, **kw):
        pl = Preisliste.objects.create(code=code, name=code, **kw)
        Preislistenposition.objects.create(preisliste=pl, artikel=artikel or self.artikel, ab_menge=ab, preis=preis)
        return pl


# ---------------------------------------------------------------- Preisfindungsreihenfolge

class ReihenfolgeTests(Basis):
    def e(self, menge=1, partner=None, artikel=None, datum=TAG):
        return preis_ermitteln(self.kunde if partner is None else partner, artikel or self.artikel, menge, datum)

    def test_listenpreis_ohne_alles(self):
        e = self.e()
        self.assertEqual((e.preis, e.rabatt_prozent, e.preis_quelle), (self.artikel.verkaufspreis, D(0),
                                                                       "LISTENPREIS"))
        self.assertEqual(e.herkunft, "Listenpreis Artikel")
        self.assertEqual((e.kundengruppe, e.artikelgruppe), (self.kg, self.ag))

    def test_alle_ebenen_in_reihenfolge(self):
        Kundenpreis.objects.create(artikel=self.artikel, ab_menge=1, preis=D("9.00"))
        self.assertEqual(self.e().preis_quelle, "STAFFEL")
        self.liste("ALLE", D("8.00"))
        self.assertEqual((self.e().preis, self.e().preis_quelle), (D("8.00"), "PREISLISTE_ALLE"))
        self.liste("GRP", D("7.00"), kundengruppe=self.kg)
        self.assertEqual((self.e().preis, self.e().preis_quelle), (D("7.00"), "PREISLISTE_GRUPPE"))
        self.liste("KD", D("6.00"), partner=self.kunde)
        self.assertEqual((self.e().preis, self.e().preis_quelle), (D("6.00"), "PREISLISTE_KUNDE"))
        Kundenpreis.objects.create(partner=self.kunde, artikel=self.artikel, ab_menge=1, preis=D("5.00"))
        e = self.e()
        self.assertEqual((e.preis, e.preis_quelle), (D("5.00"), "KUNDENPREIS_KUNDE"))
        self.assertTrue(e.herkunft.startswith("Kundenpreis ab 1"))

    def test_fremde_kunden_und_gruppenlisten_greifen_nicht(self):
        self.liste("FREMD", D("1.00"), partner=self.mueller)
        andere = Kundengruppe.objects.create(code="OEM", name="OEM")
        self.liste("OEM", D("2.00"), kundengruppe=andere)
        self.assertEqual(self.e().preis_quelle, "LISTENPREIS")
        # Kunde ohne Gruppe bekommt keine Gruppenliste
        self.liste("GRP", D("3.00"), kundengruppe=self.kg)
        self.assertEqual(self.e(partner=self.kunde2).preis_quelle, "LISTENPREIS")
        self.assertEqual(self.e().preis, D("3.00"))

    def test_prioritaet_und_neuere_liste(self):
        self.liste("P50", D("8.00"), prioritaet=50)
        self.liste("P10", D("9.00"), prioritaet=10)
        self.assertEqual(self.e().preis, D("9.00"))
        self.liste("P10NEU", D("8.50"), prioritaet=10, gueltig_ab=TAG - timedelta(days=1))
        self.assertEqual(self.e().preis, D("8.50"))
        self.assertIn("Preisliste P10NEU (alle Kunden) ab 1", self.e().herkunft)

    def test_inaktive_liste_wird_ignoriert(self):
        self.liste("AUS", D("1.00"), aktiv=False)
        self.assertEqual(self.e().preis_quelle, "LISTENPREIS")

    def test_staffeln(self):
        pl = self.liste("ST", D("10.00"))
        Preislistenposition.objects.create(preisliste=pl, artikel=self.artikel, ab_menge=10, preis=D("9.00"))
        Preislistenposition.objects.create(preisliste=pl, artikel=self.artikel, ab_menge=100, preis=D("8.00"))
        self.assertEqual([self.e(m).preis for m in (1, D("9.999"), 10, 99, 100, 1000)],
                         [D("10.00"), D("10.00"), D("9.00"), D("9.00"), D("8.00"), D("8.00")])
        self.assertIn("ab 100", self.e(150).herkunft)

    def test_staffel_unter_mindestmenge_faellt_durch(self):
        self.liste("AB10", D("5.00"), ab=10)
        self.assertEqual(self.e(5).preis_quelle, "LISTENPREIS")
        self.assertEqual(self.e(10).preis, D("5.00"))

    def test_gueltigkeitsgrenzen_einschliesslich(self):
        self.liste("ZEIT", D("5.00"), gueltig_ab=date(2026, 1, 1), gueltig_bis=date(2026, 12, 31))
        self.assertEqual(self.e(datum=date(2025, 12, 31)).preis_quelle, "LISTENPREIS")
        self.assertEqual(self.e(datum=date(2026, 1, 1)).preis, D("5.00"))
        self.assertEqual(self.e(datum=date(2026, 12, 31)).preis, D("5.00"))
        self.assertEqual(self.e(datum=date(2027, 1, 1)).preis_quelle, "LISTENPREIS")

    def test_gueltigkeit_kundenpreis_und_rabatt(self):
        Kundenpreis.objects.create(partner=self.kunde, artikel=self.artikel, ab_menge=1, preis=D("4.00"),
                                   gueltig_bis=date(2026, 6, 14))
        Rabattregel.objects.create(artikelgruppe=self.ag, rabatt_prozent=D("7"), gueltig_ab=date(2026, 6, 15))
        e = self.e()
        self.assertEqual((e.preis_quelle, e.rabatt_prozent), ("LISTENPREIS", D("7")))
        e = self.e(datum=date(2026, 6, 14))
        self.assertEqual((e.preis_quelle, e.preis, e.rabatt_prozent), ("KUNDENPREIS_KUNDE", D("4.00"), D("0")))

    def test_kundenpreis_ohne_preis_nimmt_listenpreis_mit_rabatt(self):
        Kundenpreis.objects.create(partner=self.kunde, artikel=self.artikel, ab_menge=1, rabatt_prozent=D("12"))
        Rabattregel.objects.create(partner=self.kunde, rabatt_prozent=D("30"))
        e = self.e()
        self.assertEqual((e.preis, e.rabatt_prozent), (self.artikel.verkaufspreis, D("12")))
        self.assertIn("(Listenpreis)", e.herkunft)
        self.assertIn("Rabatt aus Kundenpreis 12,00 %", e.herkunft)

    def test_nettopreisliste_ohne_rabatt(self):
        self.liste("NETTO", D("5.00"), rabatt_erlaubt=False)
        Rabattregel.objects.create(partner=self.kunde, artikel=self.artikel, rabatt_prozent=D("10"))
        e = self.e()
        self.assertEqual((e.preis, e.rabatt_prozent), (D("5.00"), D("0")))
        self.assertIn("Nettopreisliste", e.herkunft)

    def test_preisliste_plus_rabattmatrix(self):
        self.liste("BRUTTO", D("5.00"), kundengruppe=self.kg)
        Rabattregel.objects.create(kundengruppe=self.kg, artikelgruppe=self.ag, rabatt_prozent=D("4"))
        e = self.e()
        self.assertEqual((e.preis, e.rabatt_prozent), (D("5.00"), D("4")))
        self.assertEqual(e.herkunft, "Preisliste BRUTTO (Kundengruppe HANDEL) ab 1 · Rabattmatrix Kundengruppe "
                                     "HANDEL × Artikelgruppe TEILE: 4,00 %")

    def test_ohne_kunde(self):
        self.liste("GRP", D("3.00"), kundengruppe=self.kg)
        e = preis_ermitteln(None, self.artikel, 1, TAG)
        self.assertEqual((e.preis_quelle, e.kundengruppe), ("LISTENPREIS", None))

    def test_bestehende_schnittstelle(self):
        self.assertEqual(preis_finden(self.kunde, self.artikel, 1, TAG), (self.artikel.verkaufspreis, D("0")))
        self.assertEqual(VS.preis_finden(self.mueller, self.f5000, 1), (D("46.00"), D("0")))
        self.assertEqual(VS.preis_finden(self.mueller, self.f5000, 100), (D("44.50"), D("0")))

    def test_query_budget(self):
        self.liste("GRP", D("3.00"), kundengruppe=self.kg)
        Rabattregel.objects.create(kundengruppe=self.kg, rabatt_prozent=D("1"))
        with CaptureQueriesContext(connection) as ctx:
            self.e()
        self.assertLessEqual(len(ctx.captured_queries), 5)


class RabattmatrixTests(Basis):
    def regel(self, k, a, prozent, **kw):
        felder = {"K": {"partner": self.kunde}, "KG": {"kundengruppe": self.kg}, "*": {}}[k]
        felder.update({"A": {"artikel": self.artikel}, "AG": {"artikelgruppe": self.ag}, "*": {}}[a])
        return Rabattregel.objects.create(rabatt_prozent=prozent, **felder, **kw)

    def r(self, menge=1):
        return preis_ermitteln(self.kunde, self.artikel, menge, TAG).rabatt_prozent

    def test_spezifischste_zelle_gewinnt_in_jeder_kombination(self):
        # Von der unspezifischsten zur spezifischsten Zelle anlegen – jeweils muss die neue Regel gewinnen.
        for i, (k, a) in enumerate(reversed(ZELLEN), start=1):
            self.regel(k, a, D(i))
            self.assertEqual(self.r(), D(i), f"Zelle {k}×{a}")
        self.assertEqual(len(ZELLEN), 8)

    def test_spezifisch_schlaegt_hoeheren_allgemeinen_rabatt(self):
        self.regel("*", "AG", D("20"))
        self.regel("K", "*", D("2"))
        self.assertEqual(self.r(), D("2"))

    def test_staffel_innerhalb_der_zelle(self):
        self.regel("KG", "AG", D("2"))
        self.regel("KG", "AG", D("5"), ab_menge=50)
        self.assertEqual((self.r(49), self.r(50)), (D("2"), D("5")))

    def test_staffel_einer_spezifischeren_zelle_noch_nicht_erreicht(self):
        self.regel("K", "A", D("9"), ab_menge=100)
        self.regel("KG", "*", D("3"))
        self.assertEqual((self.r(10), self.r(100)), (D("3"), D("9")))

    def test_neueste_regel_bei_gleicher_zelle_und_staffel(self):
        self.regel("K", "*", D("2"), gueltig_ab=date(2026, 1, 1))
        self.regel("K", "*", D("3"), gueltig_ab=date(2026, 6, 1))
        self.assertEqual(self.r(), D("3"))

    def test_inaktiv_und_abgelaufen(self):
        self.regel("K", "A", D("9"), aktiv=False)
        self.regel("K", "AG", D("8"), gueltig_bis=date(2026, 6, 14))
        self.regel("*", "AG", D("1"))
        self.assertEqual(self.r(), D("1"))

    def test_fremde_gruppe_greift_nicht(self):
        andere = Artikelgruppe.objects.create(code="X", name="X")
        Rabattregel.objects.create(kundengruppe=self.kg, artikelgruppe=andere, rabatt_prozent=D("9"))
        self.assertEqual(self.r(), D("0"))

    def test_plausibilitaet(self):
        with self.assertRaises(ValidationError):
            Rabattregel(rabatt_prozent=D("5")).full_clean()
        with self.assertRaises(ValidationError):
            Rabattregel(partner=self.kunde, kundengruppe=self.kg, rabatt_prozent=D("5")).full_clean()
        with self.assertRaises(ValidationError):
            Rabattregel(partner=self.kunde, rabatt_prozent=D("101")).full_clean()
        with self.assertRaises(ValidationError):
            Preisliste(code="X", name="X", gueltig_ab=date(2026, 2, 1), gueltig_bis=date(2026, 1, 1)).full_clean()
        with self.assertRaises(Exception), transaction.atomic():
            Preisliste.objects.create(code="Y", name="Y", partner=self.kunde, kundengruppe=self.kg)


# ---------------------------------------------------------------- Belege, Preisherkunft, GoBD

class BelegTests(Basis):
    def test_angebot_auftrag_und_beleg_zeigen_preisherkunft(self):
        self.liste("GRP", D("7.00"), kundengruppe=self.kg)
        Rabattregel.objects.create(kundengruppe=self.kg, rabatt_prozent=D("2"))
        ang = VS.angebot_anlegen(self.kunde, [(self.artikel, 3), (self.artikel2, 1, D("1.23"))], benutzer=self.admin)
        p1, p2 = ang.positionen.order_by("position")
        self.assertEqual((p1.einzelpreis, p1.rabatt_prozent), (D("7.00"), D("2")))
        self.assertIn("Preisliste GRP", p1.preisherkunft)
        self.assertEqual(p2.preisherkunft, VS.MANUELL)
        auftrag = VS.auftrag_aus_angebot(ang, benutzer=self.admin)
        ang.refresh_from_db()
        ap = auftrag.positionen.order_by("position").first()
        self.assertTrue(ap.preisherkunft.startswith(f"aus Angebot {ang.nummer}: Preisliste GRP"))
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("vertrieb:auftrag", args=[auftrag.pk])), "Preisliste GRP")
        self.assertContains(self.client.get(reverse("belege:detail", args=[ang.pk])), "Preisliste GRP")

    def test_auftrag_direkt_und_manuell(self):
        self.liste("ALLE", D("6.00"))
        a = VS.auftrag_anlegen(self.kunde, [{"artikel": self.artikel, "menge": D(1)},
                                            {"artikel": self.artikel, "menge": D(1), "einzelpreis": D("2.00")}],
                               benutzer=self.admin)
        p1, p2 = a.positionen.order_by("position")
        self.assertEqual(p1.einzelpreis, D("6.00"))
        self.assertIn("Preisliste ALLE", p1.preisherkunft)
        self.assertEqual(p2.preisherkunft, VS.MANUELL)

    def test_festgeschriebener_beleg_behaelt_preis(self):
        from apps.belege import services as BS

        pl = self.liste("ALLE", D("6.00"))
        ang = VS.angebot_anlegen(self.kunde, [(self.artikel, 2)], benutzer=self.admin, freigeben=True)
        ang = BS.festschreiben(ang, self.admin)
        pos = pl.positionen.get()
        pos.preis = D("99.00")
        pos.save()
        ang.refresh_from_db()
        p = ang.positionen.get()
        self.assertEqual(p.einzelpreis, D("6.00"))
        with self.assertRaises(DatabaseError), transaction.atomic():
            type(p).objects.filter(pk=p.pk).update(einzelpreis=D("99.00"))
        self.assertEqual(preis_ermitteln(self.kunde, self.artikel, 2).preis, D("99.00"))


class ProtokollTests(Basis):
    def test_anlage_aenderung_loeschung_mit_benutzer(self):
        self.client.force_login(self.pv)
        r = self.client.post(reverse("preise:liste_neu"), {"code": "PL1", "name": "Liste 1", "prioritaet": 100,
                                                           "rabatt_erlaubt": "on", "aktiv": "on"})
        self.assertEqual(r.status_code, 302)
        pl = Preisliste.objects.get(code="PL1")
        r = self.client.post(reverse("preise:liste", args=[pl.pk]), {"artikel": self.artikel.pk, "ab_menge": "1",
                                                                     "preis": "5.00"})
        self.assertEqual(r.status_code, 302)
        pos = pl.positionen.get()
        self.client.post(reverse("preise:position_bearbeiten", args=[pos.pk]),
                         {"artikel": self.artikel.pk, "ab_menge": "1", "preis": "5.50"})
        self.client.post(reverse("preise:position_loeschen", args=[pos.pk]))
        eintraege = list(Preisprotokoll.objects.filter(objekt="Preislistenposition").order_by("pk"))
        self.assertEqual([e.aktion for e in eintraege], ["ANGELEGT", "GEAENDERT", "GELOESCHT"])
        self.assertTrue(all(e.benutzer == self.pv for e in eintraege))
        self.assertEqual(eintraege[1].aenderungen, [("preis", "5", "5.5")])
        self.assertContains(self.client.get(reverse("preise:protokoll")), "Preislistenposition")

    def test_kundenpreis_wird_protokolliert(self):
        kp = Kundenpreis.objects.create(partner=self.kunde, artikel=self.artikel, preis=D("3"))
        kp.preis = D("4")
        kp.save()
        kp.save()  # ohne Änderung kein Eintrag
        self.assertEqual(Preisprotokoll.objects.filter(objekt=Kundenpreis._meta.verbose_name,
                                                       objekt_id=kp.pk).count(), 2)

    def test_trigger_verbietet_aendern_und_loeschen(self):
        if connection.vendor != "postgresql":
            self.skipTest("Trigger nur unter PostgreSQL")
        self.liste("T", D("1"))
        e = Preisprotokoll.objects.first()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Preisprotokoll.objects.filter(pk=e.pk).update(bezug="manipuliert")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Preisprotokoll.objects.filter(pk=e.pk).delete()
        # Benutzerverweis darf geleert werden (ON DELETE SET NULL)
        u = get_user_model().objects.create_user("weg", password="x")
        e2 = Preisprotokoll.objects.create(aktion="ANGELEGT", objekt="Test", benutzer=u)
        u.delete()
        e2.refresh_from_db()
        self.assertIsNone(e2.benutzer)


# ---------------------------------------------------------------- Rechte, Oberfläche, API

class RechteUndSeitenTests(Basis):
    def test_vertrieb_darf_lesen_aber_nicht_pflegen(self):
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.get(reverse("preise:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("preise:liste_neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("preise:rabatt_neu"), {"rabatt_prozent": "5"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("vertrieb:kundenpreise_neu")).status_code, 403)
        self.assertEqual(self.client.get(reverse("vertrieb:kundenpreise_liste")).status_code, 200)
        self.assertFalse(Rabattregel.objects.exists())

    def test_ohne_recht_403(self):
        self.client.force_login(self.ohne)
        self.assertEqual(self.client.get(reverse("preise:index")).status_code, 403)

    def test_preisverantwortlicher_pflegt_rabatt_und_gruppen(self):
        self.client.force_login(self.pv)
        r = self.client.post(reverse("preise:rabatt_neu"), {"kundengruppe": self.kg.pk, "ab_menge": "0",
                                                            "rabatt_prozent": "3", "aktiv": "on"})
        self.assertEqual(r.status_code, 302)
        r = self.client.post(reverse("preise:rabatt_neu"), {"ab_menge": "0", "rabatt_prozent": "3", "aktiv": "on"})
        self.assertEqual(r.status_code, 200)  # Regel ohne Kunden-/Artikelseite abgelehnt
        self.assertEqual(Rabattregel.objects.count(), 1)
        r = self.client.post(reverse("preise:zuordnungen", args=["kunde"]),
                             {"partner": self.kunde2.pk, "gruppe": self.kg.pk})
        self.assertEqual(r.status_code, 302)
        neu = Kundengruppe.objects.create(code="NEU", name="Neu")
        self.client.post(reverse("preise:zuordnungen", args=["kunde"]), {"partner": self.kunde2.pk,
                                                                        "gruppe": neu.pk})
        self.assertEqual(KundengruppeZuordnung.objects.get(partner=self.kunde2).gruppe, neu)
        self.assertEqual(self.client.get("/preise/gruppen/falsch/zuordnungen/").status_code, 404)

    def test_preisauskunft_seite(self):
        self.liste("GRP", D("7.00"), kundengruppe=self.kg)
        self.client.force_login(self.vertrieb)
        r = self.client.get(reverse("preise:index"), {"partner": self.kunde.pk, "artikel": self.artikel.pk,
                                                      "menge": "2", "datum": "15.06.2026"})
        self.assertContains(r, "Preisliste GRP")

    def test_alle_seiten_query_budget(self):
        pl = self.liste("GRP", D("7.00"), kundengruppe=self.kg)
        Rabattregel.objects.create(kundengruppe=self.kg, rabatt_prozent=D("2"))
        call_command("preise_demodaten", verbosity=0, stdout=open("/dev/null", "w"))
        self.client.force_login(self.pv)
        seiten = [reverse("preise:index"), reverse("preise:listen"), reverse("preise:liste", args=[pl.pk]),
                  reverse("preise:liste_neu"), reverse("preise:rabatte"), reverse("preise:rabatt_neu"),
                  reverse("preise:gruppen"), reverse("preise:zuordnungen", args=["kunde"]),
                  reverse("preise:zuordnungen", args=["artikel"]), reverse("preise:gruppe_neu", args=["kunde"]),
                  reverse("preise:protokoll"),
                  reverse("preise:index") + f"?partner={self.kunde.pk}&artikel={self.artikel.pk}&menge=5"]
        for url in seiten:
            with CaptureQueriesContext(connection) as ctx:
                r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertLessEqual(len(ctx.captured_queries), 15, url)

    def test_demodaten_idempotent(self):
        call_command("preise_demodaten", verbosity=0, stdout=open("/dev/null", "w"))
        anzahl = (Preisliste.objects.count(), Preislistenposition.objects.count(), Rabattregel.objects.count())
        call_command("preise_demodaten", verbosity=0, stdout=open("/dev/null", "w"))
        self.assertEqual(anzahl, (Preisliste.objects.count(), Preislistenposition.objects.count(),
                                  Rabattregel.objects.count()))


class ApiTests(Basis):
    def setUp(self):
        self.api = APIClient()

    def test_preisauskunft(self):
        self.liste("GRP", D("7.00"), kundengruppe=self.kg)
        self.api.force_authenticate(self.vertrieb)
        r = self.api.get(f"{API}/auskunft/", {"partner": self.kunde.pk, "artikel": self.artikel.pk, "menge": "3",
                                              "datum": "2026-06-15"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data["preis"], r.data["preis_quelle"], r.data["kundengruppe"]),
                         ("7.0000", "PREISLISTE_GRUPPE", "HANDEL"))
        self.assertEqual(self.api.get(f"{API}/auskunft/", {"artikel": "x"}).status_code, 400)

    def test_pflege_nur_mit_recht(self):
        self.api.force_authenticate(self.vertrieb)
        self.assertEqual(self.api.get(f"{API}/preislisten/").status_code, 200)
        self.assertEqual(self.api.post(f"{API}/preislisten/", {"code": "A", "name": "A"}).status_code, 403)
        self.api.force_authenticate(self.ohne)
        self.assertEqual(self.api.get(f"{API}/preislisten/").status_code, 403)
        self.api.force_authenticate(self.pv)
        r = self.api.post(f"{API}/preislisten/", {"code": "A", "name": "A", "kundengruppe": self.kg.pk},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r2 = self.api.post(f"{API}/positionen/", {"preisliste": r.data["id"], "artikel": self.artikel.pk,
                                                  "ab_menge": "1", "preis": "4.20"}, format="json")
        self.assertEqual(r2.status_code, 201, r2.content)
        r3 = self.api.post(f"{API}/preislisten/", {"code": "B", "name": "B", "gueltig_ab": "2026-02-01",
                                                   "gueltig_bis": "2026-01-01"}, format="json")
        self.assertEqual(r3.status_code, 400)
        r4 = self.api.post(f"{API}/rabattregeln/", {"rabatt_prozent": "5"}, format="json")
        self.assertEqual(r4.status_code, 400)
        self.assertEqual(self.api.get(f"{API}/preislisten/", {"gueltig_am": "2026-06-15"}).data["count"], 1)
        prot = self.api.get(f"{API}/protokoll/", {"objekt": "Preisliste"})
        self.assertEqual(prot.status_code, 200)
        self.assertEqual(prot.data["results"][0]["benutzer"], self.pv.pk)
        self.assertEqual(self.api.delete(f"{API}/protokoll/{prot.data['results'][0]['id']}/").status_code, 405)

    def test_alle_listen_endpunkte(self):
        self.api.force_authenticate(self.pv)
        for ep in ("preislisten", "positionen", "rabattregeln", "kundengruppen", "artikelgruppen",
                   "kundenzuordnungen", "artikelzuordnungen", "protokoll"):
            with CaptureQueriesContext(connection) as ctx:
                r = self.api.get(f"{API}/{ep}/")
            self.assertEqual(r.status_code, 200, ep)
            self.assertLessEqual(len(ctx.captured_queries), 15, ep)
