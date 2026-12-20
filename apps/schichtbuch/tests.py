"""Tests Schichtübergabebuch (P6 A3): Freigabe/Nummer, Unveränderlichkeit (ORM und Datenbank-Trigger), Korrektur als
neue Version, Verlauf für Status/Zuständigkeit/Lesen, Übergabe offener und erledigter Punkte an die Folgeschicht,
Sichtbarkeit je Linie, Rechte, Verknüpfungen, Nachtschicht, Integritätsprüfung, Datenschutz, Oberfläche und
Abfragebudget."""
import json
from datetime import datetime, time, timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.core.models import Modul
from apps.core.permissions import hat_recht
from apps.core.profile import PROFILE
from apps.core.rechte import modulrechte_setzen
from apps.hallenmonitor.models import Produktionslinie
from apps.instandhaltung import services as ih
from apps.produktion.models import Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz

from . import services
from .models import (Eintrag, EintragVersion, Kategorie, Lesebestaetigung, Linienzuordnung, Schicht,
                     SchichtbuchFehler, Uebergabe, UebergabePunkt, Verlauf)

User = get_user_model()
RECHTE_MA = {"schichtbuch": ["lesen", "anlegen", "aendern"]}


class Basis(TestCase):
    """Demodaten, zwei Linien (L1: DR-1, MP-3, SP-1; L2: EP-63, TS-2, EG-1) und zwei Mitarbeiter je Linie."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.meister = User.objects.get(username="meister")     # Fertigungsleitung → Schichtleitung (alle Linien)
        cls.ap = {a.code: a for a in Arbeitsplatz.objects.all()}
        cls.l1 = Produktionslinie.objects.create(code="L1", bezeichnung="Linie 1")
        cls.l1.arbeitsplaetze.set([cls.ap["DR-1"], cls.ap["MP-3"], cls.ap["SP-1"]])
        cls.l2 = Produktionslinie.objects.create(code="L2", bezeichnung="Linie 2")
        cls.l2.arbeitsplaetze.set([cls.ap["EP-63"], cls.ap["TS-2"], cls.ap["EG-1"]])
        cls.anna = User.objects.create_user("anna", password="x", first_name="Anna", last_name="Eins")
        cls.bert = User.objects.create_user("bert", password="x", first_name="Bert", last_name="Zwei")
        for u, linie in ((cls.anna, cls.l1), (cls.bert, cls.l2)):
            modulrechte_setzen(u, RECHTE_MA)
            Linienzuordnung.objects.create(benutzer=u, linie=linie)
        cls.frueh = Schicht.objects.get(code="F")
        cls.spaet = Schicht.objects.get(code="S")
        cls.nacht = Schicht.objects.get(code="N")
        cls.gestern = timezone.localdate() - timedelta(days=1)

    def setUp(self):
        cache.clear()

    def _daten(self, **kw):
        d = {"kategorie": Kategorie.STOERUNG, "titel": "Hydraulik leckt", "text": "Ölverlust an der Presse",
             "datum": self.gestern, "schicht": self.frueh, "linie": self.l1}
        d.update(kw)
        return d

    def _freigegeben(self, user=None, **kw):
        user = user or self.anna
        eintrag = services.entwurf_anlegen(self._daten(**kw), user)
        services.freigeben(eintrag.versionen.get(), user)
        eintrag.refresh_from_db()
        return eintrag


class EintragTests(Basis):
    def test_entwurf_ohne_nummer_freigabe_vergibt_nummer(self):
        e = services.entwurf_anlegen(self._daten(), self.anna)
        self.assertIsNone(e.nummer)
        self.assertFalse(services.darf_sehen(self.bert, e))
        self.assertFalse(services.darf_sehen(self.meister, e))   # Entwürfe sieht nur der Ersteller
        self.assertTrue(services.darf_sehen(self.anna, e))
        services.freigeben(e.versionen.get(), self.anna)
        e.refresh_from_db()
        self.assertRegex(e.nummer, rf"^SB-{timezone.localdate().year}-\d{{5}}$")
        v = e.aktuelle_version
        self.assertEqual((v.status, v.version), (EintragVersion.Status.FREIGEGEBEN, 1))
        self.assertEqual(v.pruefsumme, v.pruefsumme_berechnen())
        self.assertEqual(list(e.verlauf.values_list("art", flat=True)), [Verlauf.Art.FREIGEGEBEN])

    def test_nur_ersteller_bearbeitet_und_gibt_frei(self):
        e = services.entwurf_anlegen(self._daten(), self.anna)
        with self.assertRaises(SchichtbuchFehler):
            services.freigeben(e.versionen.get(), self.meister)
        with self.assertRaises(SchichtbuchFehler):
            services.entwurf_speichern(e.versionen.get(), self._daten(titel="x"), self.bert)

    def test_information_ist_sofort_erledigt(self):
        e = self._freigegeben(kategorie=Kategorie.INFO, titel="Besuch Kunde 10 Uhr")
        self.assertEqual(e.status, Eintrag.Status.ERLEDIGT)
        self.assertIsNotNone(e.erledigt_am)

    def test_arbeitsplatz_muss_zur_linie_gehoeren(self):
        with self.assertRaises(SchichtbuchFehler):
            services.entwurf_anlegen(self._daten(arbeitsplatz=self.ap["EG-1"]), self.anna)

    def test_freigegebene_version_im_orm_unveraenderlich(self):
        v = self._freigegeben().aktuelle_version
        v.titel = "geändert"
        with self.assertRaises(SchichtbuchFehler):
            v.save()
        with self.assertRaises(SchichtbuchFehler):
            v.delete()
        with self.assertRaises(SchichtbuchFehler):
            services.entwurf_speichern(v, self._daten(titel="neu"), self.anna)

    def test_trigger_sperrt_update_und_delete(self):
        e = self._freigegeben()
        v = e.aktuelle_version
        for sql, args in (("UPDATE schichtbuch_eintragversion SET titel = 'manipuliert' WHERE id = %s", [v.pk]),
                          ("DELETE FROM schichtbuch_eintragversion WHERE id = %s", [v.pk]),
                          ("DELETE FROM schichtbuch_eintrag WHERE id = %s", [e.pk]),
                          ("UPDATE schichtbuch_eintrag SET nummer = 'SB-X' WHERE id = %s", [e.pk]),
                          ("UPDATE schichtbuch_verlauf SET text = 'x' WHERE eintrag_id = %s", [e.pk]),
                          ("DELETE FROM schichtbuch_verlauf WHERE eintrag_id = %s", [e.pk])):
            with self.subTest(sql=sql), self.assertRaises(Exception) as ctx, transaction.atomic():
                with connection.cursor() as c:
                    c.execute(sql, args)
            self.assertRegex(str(ctx.exception), r"unveränderlich|gelöscht")
        v.refresh_from_db()
        self.assertEqual(v.titel, "Hydraulik leckt")

    def test_trigger_prueft_pruefsumme_bei_freigabe(self):
        e = services.entwurf_anlegen(self._daten(), self.anna)
        v = e.versionen.get()
        with self.assertRaises(Exception) as ctx, transaction.atomic():
            with connection.cursor() as c:
                c.execute("UPDATE schichtbuch_eintragversion SET status = 'FREIGEGEBEN', pruefsumme = 'falsch' "
                          "WHERE id = %s", [v.pk])
        self.assertIn("Prüfsumme", str(ctx.exception))

    def test_korrektur_als_neue_version_mit_vorgaenger(self):
        e = self._freigegeben()
        v1 = e.aktuelle_version
        with self.assertRaises(SchichtbuchFehler):
            services.korrektur_anlegen(services.entwurf_anlegen(self._daten(), self.anna), self.anna)
        v2 = services.korrektur_anlegen(e, self.anna, "Tippfehler im Titel")
        self.assertEqual((v2.version, v2.vorgaenger_id, v2.titel), (2, v1.pk, v1.titel))
        with self.assertRaises(SchichtbuchFehler):           # nur ein Korrekturentwurf gleichzeitig
            services.korrektur_anlegen(e, self.anna, "noch einer")
        e.refresh_from_db()
        self.assertEqual(e.aktuelle_version_id, v1.pk)       # bis zur Freigabe bleibt v1 gültig
        services.entwurf_speichern(v2, self._daten(titel="Hydraulikschlauch leckt", korrekturgrund=""), self.anna)
        with self.assertRaises(SchichtbuchFehler):            # Korrekturgrund ist Pflicht
            services.freigeben(v2, self.anna)
        services.entwurf_speichern(v2, {"korrekturgrund": "Titel präzisiert"}, self.anna)
        services.freigeben(v2, self.anna)
        e.refresh_from_db()
        v1.refresh_from_db()
        self.assertEqual((e.aktuelle_version_id, e.nummer.startswith("SB-")), (v2.pk, True))
        self.assertEqual(v1.titel, "Hydraulik leckt")         # Vorgänger unverändert erhalten
        self.assertTrue(v1.ist_freigegeben)
        k = e.verlauf.get(art=Verlauf.Art.KORRIGIERT)
        self.assertEqual((k.alt, k.neu, k.text), ("Version 1", "Version 2", "Titel präzisiert"))

    def test_entwurf_loeschen(self):
        e = services.entwurf_anlegen(self._daten(), self.anna)
        services.entwurf_loeschen(e.versionen.get(), self.anna)
        self.assertFalse(Eintrag.objects.filter(pk=e.pk).exists())
        e = self._freigegeben()
        v2 = services.korrektur_anlegen(e, self.anna, "x")
        services.entwurf_loeschen(v2, self.anna)
        self.assertEqual(e.versionen.count(), 1)


class BearbeitenUndLesenTests(Basis):
    def test_status_und_zustaendigkeit_werden_protokolliert(self):
        e = self._freigegeben()
        services.bearbeiten(e, self.meister, status=Eintrag.Status.IN_ARBEIT, verantwortlich=self.bert,
                            kommentar="Instandhaltung informiert")
        e.refresh_from_db()
        self.assertEqual((e.status, e.verantwortlich_id), (Eintrag.Status.IN_ARBEIT, self.bert.pk))
        s = e.verlauf.get(art=Verlauf.Art.STATUS)
        self.assertEqual((s.alt, s.neu, s.text, s.benutzer_id), ("Offen", "In Bearbeitung",
                                                                 "Instandhaltung informiert", self.meister.pk))
        z = e.verlauf.get(art=Verlauf.Art.ZUSTAENDIG)
        self.assertEqual((z.alt, z.neu), ("", "Bert Zwei"))
        services.bearbeiten(e, self.bert, status=Eintrag.Status.ERLEDIGT)
        e.refresh_from_db()
        self.assertIsNotNone(e.erledigt_am)
        services.bearbeiten(e, self.bert, kommentar="Schlauch getauscht")
        self.assertTrue(e.verlauf.filter(art=Verlauf.Art.KOMMENTAR, text="Schlauch getauscht").exists())
        services.bearbeiten(e, self.meister, verantwortlich=None)
        self.assertEqual(e.verlauf.filter(art=Verlauf.Art.ZUSTAENDIG).last().neu, "niemand")
        with self.assertRaises(SchichtbuchFehler):
            services.bearbeiten(e, self.meister)

    def test_lesebestaetigung(self):
        ohne = self._freigegeben()
        with self.assertRaises(SchichtbuchFehler):
            services.lesen_bestaetigen(ohne, self.anna)
        e = self._freigegeben(user=self.meister, lesebestaetigung=True, linie=None, titel="Neue Prüfanweisung")
        self.assertIn(e, services.ungelesen(self.anna))
        services.lesen_bestaetigen(e, self.anna)
        services.lesen_bestaetigen(e, self.anna)              # idempotent
        self.assertNotIn(e, services.ungelesen(self.anna))
        self.assertIn(e, services.ungelesen(self.bert))
        self.assertEqual(Lesebestaetigung.objects.filter(version=e.aktuelle_version).count(), 1)
        self.assertEqual(e.verlauf.filter(art=Verlauf.Art.GELESEN).count(), 1)
        # nach einer Korrektur ist die neue Version erneut zu lesen
        v2 = services.korrektur_anlegen(e, self.meister, "Ergänzung")
        services.freigeben(v2, self.meister)
        e.refresh_from_db()
        self.assertIn(e, services.ungelesen(self.anna))
        with self.assertRaises(Exception), transaction.atomic():
            with connection.cursor() as c:
                c.execute("DELETE FROM schichtbuch_lesebestaetigung")


class VerknuepfungTests(Basis):
    def test_fertigungsauftrag_und_wartungsauftrag(self):
        fa = Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI).first()
        self.assertIsNotNone(fa)
        wa = ih.auftrag_anlegen(titel="Hydraulik prüfen", arbeitsplatz=self.ap["DR-1"], benutzer=self.meister)
        e = self._freigegeben(fertigungsauftrag=fa, wartungsauftrag=wa, arbeitsplatz=self.ap["DR-1"])
        v = e.aktuelle_version
        self.assertEqual((v.fertigungsauftrag_id, v.wartungsauftrag_id), (fa.pk, wa.pk))
        self.client.force_login(self.anna)
        r = self.client.get(f"/schichtbuch/eintraege/{e.pk}/")
        self.assertContains(r, fa.nummer)
        self.assertContains(r, wa.nummer)
        # Vorbelegung aus dem Fertigungsauftrag
        r = self.client.get(f"/schichtbuch/eintraege/neu/?fa={fa.pk}")
        self.assertContains(r, f'value="{fa.pk}" selected')


class SchichtTests(Basis):
    def test_standardschichten_und_folgeschicht(self):
        self.assertEqual([s.code for s in services.aktive_schichten()], ["F", "S", "N"])
        d = self.gestern
        self.assertEqual(services.folgeschicht(self.frueh, d), (self.spaet, d))
        self.assertEqual(services.folgeschicht(self.spaet, d), (self.nacht, d))
        self.assertEqual(services.folgeschicht(self.nacht, d), (self.frueh, d + timedelta(days=1)))

    def test_nachtschicht_ueber_mitternacht(self):
        tz = timezone.get_current_timezone()
        d = self.gestern
        nach_mitternacht = timezone.make_aware(datetime.combine(d + timedelta(days=1), time(2, 30)), tz)
        self.assertEqual(services.aktuelle_schicht(nach_mitternacht), (self.nacht, d))
        start, ende = self.nacht.zeitraum(d)
        self.assertEqual((ende - start), timedelta(hours=8))
        mittag = timezone.make_aware(datetime.combine(d, time(12, 0)), tz)
        self.assertEqual(services.aktuelle_schicht(mittag), (self.frueh, d))


class UebergabeTests(Basis):
    def test_offene_und_erledigte_punkte_an_folgeschicht(self):
        offen = self._freigegeben(titel="Material MP-3 knapp", kategorie=Kategorie.MATERIAL,
                                  arbeitsplatz=self.ap["MP-3"])
        erledigt = self._freigegeben(titel="Werkzeug gewechselt", kategorie=Kategorie.AUFGABE)
        services.bearbeiten(erledigt, self.anna, status=Eintrag.Status.ERLEDIGT)
        andere_linie = self._freigegeben(user=self.bert, linie=self.l2, titel="L2-Störung")
        u = services.uebergabe_anlegen(self.gestern, self.frueh, self.l1, self.anna, "Ruhige Schicht")
        seit, liste = services.punkte_ermitteln(u)
        self.assertEqual(seit, self.frueh.zeitraum(self.gestern)[0])
        ids = {e.pk: art for art, _, e in liste}
        self.assertEqual(ids, {offen.pk: "OFFEN", erledigt.pk: "ERLEDIGT"})
        self.assertNotIn(andere_linie.pk, ids)
        u = services.uebergabe_abschliessen(u, self.anna)
        self.assertRegex(u.nummer, r"^SU-\d{4}-\d{5}$")
        self.assertEqual((u.folgeschicht, u.folgedatum), (self.spaet, self.gestern))
        self.assertEqual(u.punkte.count(), 2)
        p = u.punkte.get(eintrag=offen)
        self.assertEqual((p.art, p.neu, p.status, p.version_id), ("OFFEN", True, "OFFEN", offen.aktuelle_version_id))
        inhalt = json.loads(u.inhalt)
        self.assertEqual({x["nummer"] for x in inhalt["punkte"]}, {offen.nummer, erledigt.nummer})
        self.assertEqual(services.integritaet_pruefen()[1], [])
        # spätere Statusänderung verändert die festgeschriebene Übergabe nicht
        services.bearbeiten(offen, self.bert, status=Eintrag.Status.ERLEDIGT)
        p.refresh_from_db()
        self.assertEqual(p.status, "OFFEN")
        # Folgeschicht übernimmt; die nächste Übergabe zeigt nur noch seit der letzten Übergabe Erledigtes
        services.uebernahme_bestaetigen(u, self.bert)
        self.assertEqual(u.bestaetigungen.count(), 1)
        u2 = services.uebergabe_anlegen(self.gestern, self.spaet, self.l1, self.anna)
        seit2, liste2 = services.punkte_ermitteln(u2)
        self.assertEqual(seit2, u.abgeschlossen_am)
        self.assertEqual({e.pk: (art, neu) for art, neu, e in liste2}, {offen.pk: ("ERLEDIGT", False)})

    def test_uebergabe_unveraenderlich_und_eindeutig(self):
        self._freigegeben()
        u = services.uebergabe_anlegen(self.gestern, self.frueh, self.l1, self.anna)
        with self.assertRaises(SchichtbuchFehler):
            services.uebergabe_anlegen(self.gestern, self.frueh, self.l1, self.anna)
        services.uebergabe_abschliessen(u, self.anna)
        with self.assertRaises(SchichtbuchFehler):
            services.uebergabe_abschliessen(u, self.anna)
        u.refresh_from_db()
        u.bemerkung = "nachträglich"
        with self.assertRaises(SchichtbuchFehler):
            u.save()
        with self.assertRaises(SchichtbuchFehler):
            u.delete()
        for sql in ("UPDATE schichtbuch_uebergabe SET bemerkung = 'x' WHERE id = %s",
                    "DELETE FROM schichtbuch_uebergabepunkt WHERE uebergabe_id = %s",
                    "UPDATE schichtbuch_uebergabepunkt SET status = 'ERLEDIGT' WHERE uebergabe_id = %s"):
            with self.subTest(sql=sql), self.assertRaises(Exception), transaction.atomic():
                with connection.cursor() as c:
                    c.execute(sql, [u.pk])
        self.assertEqual(UebergabePunkt.objects.filter(uebergabe=u).count(), 1)

    def test_linienuebergreifende_uebergabe(self):
        a = self._freigegeben()
        b = self._freigegeben(user=self.bert, linie=self.l2)
        u = services.uebergabe_anlegen(self.gestern, self.nacht, None, self.meister)
        u = services.uebergabe_abschliessen(u, self.meister)
        self.assertEqual(set(u.punkte.values_list("eintrag_id", flat=True)), {a.pk, b.pk})
        self.assertEqual((u.folgeschicht, u.folgedatum), (self.frueh, self.gestern + timedelta(days=1)))
        # Anna sieht die Übergabe, aber nur die Punkte ihrer Linie
        self.client.force_login(self.anna)
        r = self.client.get(f"/schichtbuch/uebergaben/{u.pk}/")
        self.assertContains(r, a.nummer)
        self.assertNotContains(r, b.nummer)
        self.assertContains(r, "1 Punkt anderer Produktionslinien ausgeblendet")


class SichtbarkeitTests(Basis):
    def test_berechtigte_sehen_nur_relevante_eintraege(self):
        l1 = self._freigegeben(titel="L1-Punkt")
        l1_ap = self._freigegeben(titel="L1 über Arbeitsplatz", linie=None, arbeitsplatz=self.ap["SP-1"])
        l2 = self._freigegeben(user=self.bert, linie=self.l2, titel="L2-Punkt")
        alle = self._freigegeben(user=self.meister, linie=None, titel="Allgemein")
        zugewiesen = self._freigegeben(user=self.bert, linie=self.l2, titel="L2 an Anna")
        services.bearbeiten(zugewiesen, self.meister, verantwortlich=self.anna)
        sicht = set(services.eintraege_sichtbar(self.anna).values_list("pk", flat=True))
        self.assertEqual(sicht, {l1.pk, l1_ap.pk, alle.pk, zugewiesen.pk})
        self.assertNotIn(l2.pk, sicht)
        self.assertEqual(services.eintraege_sichtbar(self.meister).count(), 5)
        self.client.force_login(self.anna)
        self.assertEqual(self.client.get(f"/schichtbuch/eintraege/{l2.pk}/").status_code, 404)
        r = self.client.get("/schichtbuch/?status=")
        self.assertContains(r, l1.nummer)
        self.assertNotContains(r, "L2-Punkt")

    def test_uebergaben_nach_linie(self):
        u1 = services.uebergabe_anlegen(self.gestern, self.frueh, self.l1, self.anna)
        u2 = services.uebergabe_anlegen(self.gestern, self.frueh, self.l2, self.bert)
        self.assertEqual(set(services.uebergaben_sichtbar(self.anna)), {u1})
        self.assertEqual(set(services.uebergaben_sichtbar(self.meister)), {u1, u2})
        self.client.force_login(self.anna)
        self.assertEqual(self.client.get(f"/schichtbuch/uebergaben/{u2.pk}/").status_code, 404)
        r = self.client.get("/schichtbuch/uebergaben/neu/")
        self.assertContains(r, "Linie 1")
        self.assertNotContains(r, "Linie 2")


class RechteTests(Basis):
    def test_modul_und_profile(self):
        m = Modul.objects.get(code="schichtbuch")
        self.assertEqual((m.name, m.url_name), ("Schichtübergabebuch", "schichtbuch:index"))
        self.assertEqual(list(PROFILE["Fertigungsleitung"][1]["schichtbuch"]),
                         ["lesen", "anlegen", "aendern", "freigeben", "loeschen"])
        self.assertNotIn("schichtbuch", PROFILE["Hallenmonitor"][1])
        self.assertNotIn("schichtbuch", PROFILE["Terminal"][1])
        self.assertTrue(hat_recht(self.meister, "schichtbuch", "freigeben"))
        prod = User.objects.get(username="produktion")
        self.assertTrue(hat_recht(prod, "schichtbuch", "anlegen"))
        self.assertFalse(hat_recht(prod, "schichtbuch", "freigeben"))

    def test_ohne_recht_403(self):
        fremd = User.objects.create_user("fremd", password="x")
        self.client.force_login(fremd)
        for url in ("/schichtbuch/", "/schichtbuch/uebergaben/", "/schichtbuch/eintraege/neu/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_nur_lesen_darf_nicht_erfassen_und_nicht_pflegen(self):
        leser = User.objects.create_user("leser", password="x")
        modulrechte_setzen(leser, {"schichtbuch": ["lesen"]})
        self.client.force_login(leser)
        self.assertEqual(self.client.get("/schichtbuch/").status_code, 200)
        self.assertEqual(self.client.get("/schichtbuch/eintraege/neu/").status_code, 403)
        e = self._freigegeben(linie=None)
        self.assertEqual(self.client.post(f"/schichtbuch/eintraege/{e.pk}/bearbeiten/",
                                          {"status": "ERLEDIGT"}).status_code, 403)
        # Schichten/Linienzuordnungen nur mit Recht „freigeben“ (Schichtleitung)
        self.client.force_login(self.anna)
        self.assertEqual(self.client.get("/schichtbuch/schichten/").status_code, 403)
        self.assertEqual(self.client.get("/schichtbuch/linienzuordnungen/neu/").status_code, 403)
        self.client.force_login(self.meister)
        self.assertEqual(self.client.get("/schichtbuch/linienzuordnungen/").status_code, 200)

    def test_keine_auswertung_je_person(self):
        """Datenschutz/Betriebsrat: keine Zähl-, Dauer- oder Ranglisten-Auswertungen je Person."""
        import inspect

        from . import views
        quelle = inspect.getsource(views) + inspect.getsource(services)
        for verboten in ("annotate(", "Count(", "Avg(", "rangliste", "leistung"):
            self.assertNotIn(verboten, quelle)


class OberflaecheTests(Basis):
    def test_erfassen_freigeben_bearbeiten_uebergeben_ueber_oberflaeche(self):
        self.client.force_login(self.anna)
        r = self.client.post("/schichtbuch/eintraege/neu/", {
            "kategorie": "QUALITAET", "titel": "Maßabweichung Los 4711", "text": "", "datum": self.gestern.isoformat(),
            "schicht": self.frueh.pk, "linie": self.l1.pk, "verantwortlich": self.bert.pk, "freigeben": "1"})
        e = Eintrag.objects.get(aktuelle_version__titel="Maßabweichung Los 4711")
        self.assertRedirects(r, f"/schichtbuch/eintraege/{e.pk}/")
        self.assertEqual(e.verantwortlich_id, self.bert.pk)
        self.assertTrue(e.verlauf.filter(art=Verlauf.Art.ZUSTAENDIG, neu="Bert Zwei").exists())
        r = self.client.post(f"/schichtbuch/eintraege/{e.pk}/bearbeiten/",
                             {"status": "IN_ARBEIT", "verantwortlich": self.bert.pk, "kommentar": "QS informiert"})
        self.assertRedirects(r, f"/schichtbuch/eintraege/{e.pk}/")
        r = self.client.post(f"/schichtbuch/eintraege/{e.pk}/korrektur/", {"korrekturgrund": "Losnummer falsch"})
        self.assertRedirects(r, f"/schichtbuch/eintraege/{e.pk}/entwurf/")
        r = self.client.get(f"/schichtbuch/eintraege/{e.pk}/entwurf/")
        self.assertContains(r, "Losnummer falsch")
        self.assertNotContains(r, 'name="verantwortlich"')   # Zuständigkeit nach Freigabe nur über „Bearbeiten“
        r = self.client.post(f"/schichtbuch/eintraege/{e.pk}/entwurf/", {
            "kategorie": "QUALITAET", "titel": "Maßabweichung Los 4712", "text": "", "datum": self.gestern.isoformat(),
            "schicht": self.frueh.pk, "linie": self.l1.pk, "korrekturgrund": "Losnummer falsch", "freigeben": "1"})
        e.refresh_from_db()
        self.assertEqual((e.aktuelle_version.version, e.aktuelle_version.titel), (2, "Maßabweichung Los 4712"))
        r = self.client.post("/schichtbuch/uebergaben/neu/", {"datum": self.gestern.isoformat(),
                                                             "schicht": self.frueh.pk, "linie": self.l1.pk})
        u = Uebergabe.objects.get()
        self.assertRedirects(r, f"/schichtbuch/uebergaben/{u.pk}/")
        self.assertContains(self.client.get(r.url), "Vorschau mit aktuellem Stand")
        self.client.post(f"/schichtbuch/uebergaben/{u.pk}/abschliessen/")
        u.refresh_from_db()
        self.assertTrue(u.ist_abgeschlossen)
        self.client.force_login(self.bert)
        self.assertEqual(self.client.get(f"/schichtbuch/uebergaben/{u.pk}/").status_code, 404)  # andere Linie
        Linienzuordnung.objects.create(benutzer=self.bert, linie=self.l1)
        self.client.post(f"/schichtbuch/uebergaben/{u.pk}/uebernehmen/")
        self.assertTrue(u.bestaetigungen.filter(benutzer=self.bert).exists())

    def test_seiten_erreichbar(self):
        e = self._freigegeben(lesebestaetigung=True)
        u = services.uebergabe_abschliessen(services.uebergabe_anlegen(self.gestern, self.frueh, self.l1, self.anna),
                                            self.anna)
        self.client.force_login(self.meister)
        for url in ("/schichtbuch/", "/schichtbuch/?status=&kategorie=STOERUNG&linie=%d" % self.l1.pk,
                    "/schichtbuch/eintraege/neu/", f"/schichtbuch/eintraege/{e.pk}/", "/schichtbuch/uebergaben/",
                    "/schichtbuch/uebergaben/neu/", f"/schichtbuch/uebergaben/{u.pk}/", "/schichtbuch/schichten/",
                    "/schichtbuch/schichten/neu/", "/schichtbuch/linienzuordnungen/",
                    f"/schichtbuch/schichten/{self.frueh.pk}/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.get("/schichtbuch/")
        self.assertContains(r, "noch nicht gelesen")
        self.client.post(f"/schichtbuch/eintraege/{e.pk}/gelesen/")
        self.assertNotContains(self.client.get("/schichtbuch/"), "noch nicht gelesen")

    def test_abfragebudget_uebersicht(self):
        from apps.core.performance import BUDGET_QUERIES_LISTE
        for i in range(3):
            self._freigegeben(titel=f"Punkt {i}")
        self.client.force_login(self.anna)
        self.client.get("/schichtbuch/")
        with CaptureQueriesContext(connection) as wenig:
            self.client.get("/schichtbuch/")
        for i in range(12):
            self._freigegeben(titel=f"Weiterer Punkt {i}", fertigungsauftrag=None)
        with CaptureQueriesContext(connection) as viel:
            self.client.get("/schichtbuch/")
        self.assertEqual(len(wenig), len(viel))
        self.assertLessEqual(len(viel), BUDGET_QUERIES_LISTE)


class IntegritaetTests(Basis):
    def test_integritaet_und_erp_pruefen(self):
        self._freigegeben()
        services.uebergabe_abschliessen(services.uebergabe_anlegen(self.gestern, self.frueh, self.l1, self.anna),
                                        self.anna)
        self.assertEqual(services.integritaet_pruefen(), (2, []))
        ausgabe = StringIO()
        call_command("erp_pruefen", stdout=ausgabe)
        self.assertIn("Prüfsummen Schichtübergabebuch: 2 geprüft, 0 Fehler", ausgabe.getvalue())
        with connection.cursor() as c:
            c.execute("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal AND tgname LIKE 'schichtbuch_%%'")
            self.assertEqual(len(c.fetchall()), 7)
