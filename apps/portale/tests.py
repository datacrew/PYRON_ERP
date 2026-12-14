"""Tests Kunden-/Lieferantenportal (P5 E8): Datensatztrennung (Kunde A/B, Lieferant A/B, Rollenwechsel), Trennung
Portal ↔ internes ERP, Sitzungen (Timeout, Sitzungsversion, Session-Fixation), Rate-Limit und Kontosperre,
Einladung/Passwort-Rücksetzung, GoBD (nur archivierte PDFs, Prüfsumme, Trigger), Lieferantenbestätigungen,
interne Verwaltung, REST-API, Hilfe und Query-Budget."""
import time
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.belege.models import Beleg
from apps.einkauf import services as ES
from apps.einkauf.models import BestellPosition, Bestellung
from apps.fibu.models import OffenerPosten
from apps.lager.models import Lagerort
from apps.stammdaten.models import Artikel, Geschaeftspartner
from apps.vertrieb import services as VS

from . import services as S
from .models import Lieferantenbestaetigung, PortalBenutzer, PortalFehler, PortalProtokoll
from .sitzung import SCHLUESSEL_AKTIV, SCHLUESSEL_START

PA = PortalProtokoll.Aktion
PASSWORT = "Portal-Test!2026x"
B = "/api/v1/portale/"


def bestellung_anlegen(lieferant, artikelnummern, benutzer):
    b = Bestellung.objects.create(typ=Bestellung.Typ.BESTELLUNG, lieferant=lieferant,
                                  zahlungsbedingung=lieferant.zahlungsbedingung,
                                  lieferort=Lagerort.objects.get(code="RL"), erstellt_von=benutzer)
    for i, nr in enumerate(artikelnummern, start=1):
        ES.position_vorbelegen(BestellPosition(bestellung=b, position=i * 10,
                                               artikel=Artikel.objects.get(artikelnummer=nr), menge=Decimal("10"),
                                               einzelpreis=Decimal("2.50"), steuersatz=None)).save()
    b.berechne_summen()
    b.save()
    return ES.freigeben(b, benutzer)


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        U = get_user_model()
        cls.admin = U.objects.get(username="admin")
        cls.einkauf = U.objects.get(username="einkauf")
        cls.vertrieb = U.objects.get(username="vertrieb")
        cls.lager = U.objects.get(username="lager")
        cls.produktion = U.objects.get(username="produktion")
        cls.gast = U.objects.get(username="gast")
        cls.kunde_a = Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH")
        cls.kunde_b = Geschaeftspartner.objects.get(name="Autoteile Weber AG")
        cls.lief_a = Geschaeftspartner.objects.get(name="Stahlhandel Schmidt GmbH")
        cls.lief_b = Geschaeftspartner.objects.get(name="Normteile Becker KG")
        f5000 = Artikel.objects.get(artikelnummer="F-5000")
        # Kunde A: Auftrag → AB, Lieferschein, Rechnung (alle festgeschrieben mit Archiv-PDF) + offener Posten
        cls.auftrag_a = VS.auftrag_bestaetigen(VS.auftrag_anlegen(cls.kunde_a, [{"artikel": f5000, "menge": 2}],
                                                                  cls.vertrieb), cls.vertrieb)
        lf = VS.warenausgang_buchen(VS.lieferung_anlegen(cls.auftrag_a, benutzer=cls.lager), cls.lager)
        cls.rechnung_a = VS.rechnung_erstellen([lf], cls.vertrieb)
        cls.auftrag_b = VS.auftrag_bestaetigen(VS.auftrag_anlegen(cls.kunde_b, [{"artikel": f5000, "menge": 1}],
                                                                  cls.vertrieb), cls.vertrieb)
        cls.ab_b = cls.auftrag_b.ab_beleg
        cls.best_a = bestellung_anlegen(cls.lief_a, ["R-1010", "R-1000"], cls.einkauf)
        cls.best_b = bestellung_anlegen(cls.lief_b, ["R-1020"], cls.einkauf)
        cls.pb_ka = cls.portalbenutzer(cls.kunde_a, "ka@kunde-a.example", PortalBenutzer.Rolle.KUNDE_BUCHHALTUNG)
        cls.pb_kb = cls.portalbenutzer(cls.kunde_b, "kb@kunde-b.example", PortalBenutzer.Rolle.KUNDE)
        cls.pb_la = cls.portalbenutzer(cls.lief_a, "la@lief-a.example", PortalBenutzer.Rolle.LIEFERANT)
        cls.pb_lb = cls.portalbenutzer(cls.lief_b, "lb@lief-b.example", PortalBenutzer.Rolle.LIEFERANT)

    @classmethod
    def portalbenutzer(cls, partner, email, rolle):
        pb, _, _ = S.benutzer_anlegen(partner, email, email.split("@")[0], rolle, benutzer=cls.admin, einladen=False)
        return S.passwort_setzen(pb, PASSWORT)

    def portal(self, pb, client=None):
        c = client or Client()
        r = c.post(reverse("portal:anmelden"), {"email": pb.email, "passwort": PASSWORT})
        self.assertEqual(r.status_code, 302, r.content[:500])
        return c

    def verweigert(self):
        return PortalProtokoll.objects.filter(aktion=PA.VERWEIGERT).count()


# ------------------------------------------------------------------ Datensatztrennung

class DatensatztrennungTests(Basis):
    def test_kunde_sieht_nur_eigene_belege(self):
        c = self.portal(self.pb_ka)
        eigene = list(S.belege_fuer(self.pb_ka))
        self.assertTrue(eigene)
        self.assertTrue(all(b.partner_id == self.kunde_a.pk for b in eigene))
        self.assertIn(self.rechnung_a.pk, {b.pk for b in eigene})
        r = c.get(reverse("portal:belege"))
        self.assertContains(r, self.rechnung_a.nummer)
        self.assertNotContains(r, self.ab_b.nummer)
        self.assertEqual(c.get(reverse("portal:beleg", args=[self.rechnung_a.pk])).status_code, 200)
        vorher = self.verweigert()
        for name in ("portal:beleg", "portal:beleg_pdf"):
            self.assertEqual(c.get(reverse(name, args=[self.ab_b.pk])).status_code, 404)
        self.assertEqual(c.get(reverse("portal:auftrag", args=[self.auftrag_b.pk])).status_code, 404)
        self.assertEqual(c.get(reverse("portal:beleg", args=[999999])).status_code, 404)
        self.assertEqual(self.verweigert(), vorher + 4)

    def test_kunde_b_sieht_nicht_kunde_a(self):
        c = self.portal(self.pb_kb)
        self.assertEqual(c.get(reverse("portal:beleg", args=[self.rechnung_a.pk])).status_code, 404)
        self.assertEqual(c.get(reverse("portal:auftrag", args=[self.auftrag_a.pk])).status_code, 404)
        self.assertEqual(c.get(reverse("portal:auftrag", args=[self.auftrag_b.pk])).status_code, 200)
        self.assertNotContains(c.get(reverse("portal:auftraege")), self.auftrag_a.nummer)

    def test_nur_festgeschriebene_verkaufsbelege(self):
        self.assertFalse(S.belege_fuer(self.pb_ka).exclude(status__in=S.SICHTBARE_BELEGSTATI).exists())
        self.assertFalse(S.belege_fuer(self.pb_ka).filter(pdf="").exists())
        self.assertFalse(S.belege_fuer(self.pb_la).exists())

    def test_offene_posten_nur_mit_rolle_buchhaltung(self):
        self.assertTrue(OffenerPosten.objects.filter(partner=self.kunde_a).exists())
        c = self.portal(self.pb_ka)
        r = c.get(reverse("portal:offene_posten"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, self.rechnung_a.nummer)
        self.assertTrue(all(o.partner_id == self.kunde_a.pk for o in S.offene_posten_fuer(self.pb_ka)))
        c2 = self.portal(self.pb_kb)  # Rolle KUNDE ohne offene Posten
        self.assertEqual(c2.get(reverse("portal:offene_posten")).status_code, 404)

    def test_lieferant_sieht_nur_eigene_bestellungen(self):
        c = self.portal(self.pb_la)
        r = c.get(reverse("portal:bestellungen"))
        self.assertContains(r, self.best_a.nummer)
        self.assertNotContains(r, self.best_b.nummer)
        self.assertEqual(c.get(reverse("portal:bestellung", args=[self.best_a.pk])).status_code, 200)
        vorher = self.verweigert()
        self.assertEqual(c.get(reverse("portal:bestellung", args=[self.best_b.pk])).status_code, 404)
        r = c.post(reverse("portal:bestellung", args=[self.best_b.pk]), {"art": "BESTAETIGT"})
        self.assertEqual(r.status_code, 404)
        self.assertFalse(Lieferantenbestaetigung.objects.filter(bestellung=self.best_b).exists())
        self.assertEqual(self.verweigert(), vorher + 2)
        with self.assertRaises(PortalFehler):
            S.bestaetigung_erfassen(self.pb_la, self.best_b, "BESTAETIGT")

    def test_bestaetigungen_nur_eigene(self):
        S.bestaetigung_erfassen(self.pb_lb, self.best_b, "BESTAETIGT", auftragsnummer="B-1")
        c = self.portal(self.pb_la)
        self.assertNotContains(c.get(reverse("portal:bestaetigungen")), "B-1")
        self.assertFalse(S.bestaetigungen_fuer(self.pb_la).exists())

    def test_kunde_auf_lieferantenseiten_und_umgekehrt(self):
        c = self.portal(self.pb_ka)
        for url in (reverse("portal:bestellungen"), reverse("portal:bestellung", args=[self.best_a.pk]),
                    reverse("portal:bestaetigungen")):
            self.assertEqual(c.get(url).status_code, 404, url)
        cl = self.portal(self.pb_la)
        for url in (reverse("portal:belege"), reverse("portal:beleg", args=[self.rechnung_a.pk]),
                    reverse("portal:auftraege"), reverse("portal:offene_posten")):
            self.assertEqual(cl.get(url).status_code, 404, url)


# ------------------------------------------------------------------ Trennung Portal ↔ internes ERP

class TrennungTests(Basis):
    def test_portalsitzung_gilt_nicht_intern(self):
        c = self.portal(self.pb_ka)
        self.assertIn("pyron_portal", c.cookies)
        self.assertNotIn("sessionid", c.cookies)
        for url in ("/", reverse("portale:index"), reverse("einkauf:index"), reverse("portale:benutzer")):
            r = c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/anmelden/", r["Location"])
            self.assertNotIn("/portal/", r["Location"])
        self.assertIn(c.get(B + "benutzer/").status_code, (401, 403))
        self.assertIn(c.get("/api/v1/belege/").status_code, (401, 403))

    def test_interne_anmeldung_gilt_nicht_im_portal(self):
        c = Client()
        c.force_login(self.admin)
        self.assertEqual(c.get("/").status_code, 200)
        for url in (reverse("portal:start"), reverse("portal:belege"), reverse("portal:bestellungen")):
            r = c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertTrue(r["Location"].startswith(reverse("portal:anmelden")))

    def test_interne_zugangsdaten_im_portal_ungueltig(self):
        r = Client().post(reverse("portal:anmelden"), {"email": "admin", "passwort": "Admin!2026"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, S.FEHLER_ALLGEMEIN)

    def test_portal_kein_cache_und_cookie_pfad(self):
        c = Client()
        r = c.post(reverse("portal:anmelden"), {"email": self.pb_ka.email, "passwort": PASSWORT})
        self.assertEqual(r.cookies["pyron_portal"]["path"], "/portal/")
        self.assertTrue(r.cookies["pyron_portal"]["httponly"])
        self.assertIn("no-store", c.get(reverse("portal:start"))["Cache-Control"])

    def test_portalrollen_ohne_internes_recht(self):
        # Portalbenutzer sind keine Django-Benutzer: kein Benutzer mit dieser E-Mail und keine Rolle
        self.assertFalse(get_user_model().objects.filter(email__iexact=self.pb_ka.email).exists())
        self.assertFalse(hasattr(self.pb_ka, "groups"))


# ------------------------------------------------------------------ Sitzungen

class SitzungTests(Basis):
    def _sitzung_setzen(self, c, **werte):
        from importlib import import_module
        from django.conf import settings
        s = import_module(settings.SESSION_ENGINE).SessionStore(c.cookies["pyron_portal"].value)
        for k, v in werte.items():
            s[k] = v
        s.save()

    def test_leerlauf_timeout(self):
        c = self.portal(self.pb_ka)
        self.assertEqual(c.get(reverse("portal:start")).status_code, 200)
        self._sitzung_setzen(c, **{SCHLUESSEL_AKTIV: int(time.time()) - 31 * 60})
        r = c.get(reverse("portal:belege"))
        self.assertEqual(r.status_code, 302)
        self.assertIn("abgelaufen=1", r["Location"])
        self.assertTrue(PortalProtokoll.objects.filter(aktion=PA.ABGELAUFEN, portal_benutzer=self.pb_ka).exists())
        self.assertEqual(c.get(reverse("portal:start")).status_code, 302)

    def test_hoechstdauer(self):
        c = self.portal(self.pb_ka)
        self._sitzung_setzen(c, **{SCHLUESSEL_START: int(time.time()) - 9 * 3600})
        self.assertEqual(c.get(reverse("portal:start")).status_code, 302)

    def test_sperre_beendet_sitzung(self):
        c = self.portal(self.pb_la)
        self.assertEqual(c.get(reverse("portal:start")).status_code, 200)
        S.sperren(self.pb_la, "Vertrag beendet", benutzer=self.admin)
        self.assertEqual(c.get(reverse("portal:start")).status_code, 302)
        r = Client().post(reverse("portal:anmelden"), {"email": self.pb_la.email, "passwort": PASSWORT})
        self.assertContains(r, S.FEHLER_ALLGEMEIN)
        S.entsperren(self.pb_la, benutzer=self.admin)
        self.portal(self.pb_la)

    def test_passwortwechsel_beendet_sitzung(self):
        c = self.portal(self.pb_kb)
        S.passwort_setzen(self.pb_kb, "Neues-Passwort!2027")
        self.assertEqual(c.get(reverse("portal:start")).status_code, 302)
        S.passwort_setzen(self.pb_kb, PASSWORT)

    def test_session_fixation_und_abmelden(self):
        c = Client()
        c.get(reverse("portal:anmelden"))
        alt = c.cookies.get("pyron_portal")
        self._vorbelegt = alt.value if alt else None
        self.portal(self.pb_ka, c)
        neu = c.cookies["pyron_portal"].value
        self.assertNotEqual(neu, self._vorbelegt)
        r = c.post(reverse("portal:abmelden"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c.get(reverse("portal:start")).status_code, 302)
        self.assertTrue(PortalProtokoll.objects.filter(aktion=PA.ABMELDUNG, portal_benutzer=self.pb_ka).exists())
        self.assertEqual(c.get(reverse("portal:abmelden")).status_code, 405)

    def test_offene_weiterleitung_verhindert(self):
        r = Client().post(reverse("portal:anmelden") + "?weiter=https://boese.example/",
                          {"email": self.pb_ka.email, "passwort": PASSWORT, "weiter": "https://boese.example/"})
        self.assertEqual(r["Location"], reverse("portal:start"))
        r = Client().post(reverse("portal:anmelden"), {"email": self.pb_ka.email, "passwort": PASSWORT,
                                                       "weiter": "/verwaltung/"})
        self.assertEqual(r["Location"], reverse("portal:start"))
        r = Client().post(reverse("portal:anmelden"), {"email": self.pb_ka.email, "passwort": PASSWORT,
                                                       "weiter": reverse("portal:belege")})
        self.assertEqual(r["Location"], reverse("portal:belege"))


# ------------------------------------------------------------------ Rate-Limit / Sperre / Token

class AnmeldungTests(Basis):
    def falsch(self, email, ip="10.0.0.1", client=None):
        return (client or Client()).post(reverse("portal:anmelden"), {"email": email, "passwort": "falsch"},
                                         REMOTE_ADDR=ip)

    @override_settings(ERP_PORTAL_MAX_FEHLVERSUCHE=3, ERP_PORTAL_MAX_FEHLVERSUCHE_IP=100)
    def test_kontosperre_nach_fehlversuchen(self):
        for _ in range(3):
            self.assertEqual(self.falsch(self.pb_kb.email).status_code, 200)
        self.pb_kb.refresh_from_db()
        self.assertTrue(self.pb_kb.automatisch_gesperrt)
        self.assertTrue(PortalProtokoll.objects.filter(aktion=PA.AUTO_SPERRE, portal_benutzer=self.pb_kb).exists())
        r = Client().post(reverse("portal:anmelden"), {"email": self.pb_kb.email, "passwort": PASSWORT},
                          REMOTE_ADDR="10.0.0.2")
        self.assertEqual(r.status_code, 429)
        self.assertContains(r, "vorübergehend gesperrt", status_code=429)
        # nach Ablauf der Sperre wieder möglich
        PortalBenutzer.objects.filter(pk=self.pb_kb.pk).update(gesperrt_bis=timezone.now() - timedelta(minutes=1))
        self.portal(self.pb_kb)
        self.pb_kb.refresh_from_db()
        self.assertEqual(self.pb_kb.fehlversuche, 0)

    @override_settings(ERP_PORTAL_MAX_FEHLVERSUCHE_IP=4, ERP_PORTAL_MAX_FEHLVERSUCHE=100)
    def test_rate_limit_je_ip(self):
        for i in range(4):
            self.assertEqual(self.falsch(f"unbekannt{i}@x.example", ip="10.9.9.9").status_code, 200)
        r = Client().post(reverse("portal:anmelden"), {"email": self.pb_ka.email, "passwort": PASSWORT},
                          REMOTE_ADDR="10.9.9.9")
        self.assertEqual(r.status_code, 429)
        self.assertTrue(PortalProtokoll.objects.filter(aktion=PA.BLOCKIERT, ip="10.9.9.9").exists())
        # andere IP nicht betroffen
        r = Client().post(reverse("portal:anmelden"), {"email": self.pb_ka.email, "passwort": PASSWORT},
                          REMOTE_ADDR="10.9.9.8")
        self.assertEqual(r.status_code, 302)
        # Passwort-vergessen unterliegt demselben Limit
        mail.outbox = []
        Client().post(reverse("portal:passwort_vergessen"), {"email": self.pb_ka.email}, REMOTE_ADDR="10.9.9.9")
        self.assertEqual(len(mail.outbox), 0)

    def test_unbekannt_und_falsch_gleiche_meldung(self):
        a = self.falsch("gibtsnicht@x.example")
        b = self.falsch(self.pb_ka.email)
        self.assertContains(a, S.FEHLER_ALLGEMEIN)
        self.assertContains(b, S.FEHLER_ALLGEMEIN)

    def test_einladung_und_passwort_setzen(self):
        mail.outbox = []
        pb, link, versendet = S.benutzer_anlegen(self.kunde_b, "Neu@Kunde-B.example", "Neu", "KUNDE",
                                                 benutzer=self.admin)
        self.assertTrue(versendet)
        self.assertEqual(pb.email, "neu@kunde-b.example")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(link, mail.outbox[0].body)
        token = link.rstrip("/").rsplit("/", 1)[-1]
        self.assertNotIn(token, pb.token_hash)
        self.assertEqual(len(pb.token_hash), 64)
        pfad = reverse("portal:passwort", args=[token])
        self.assertEqual(Client().get(pfad).status_code, 200)
        r = Client().post(pfad, {"passwort": "kurz", "wiederholung": "kurz"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(PortalBenutzer.objects.get(pk=pb.pk).hat_passwort)
        r = Client().post(pfad, {"passwort": PASSWORT, "wiederholung": PASSWORT})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Client().get(pfad).status_code, 404)  # Einmal-Token verbraucht
        self.portal(PortalBenutzer.objects.get(pk=pb.pk))

    def test_token_abgelaufen_und_ungueltig(self):
        link, _ = S.einladung_senden(self.pb_kb, benutzer=self.admin)
        token = link.rstrip("/").rsplit("/", 1)[-1]
        PortalBenutzer.objects.filter(pk=self.pb_kb.pk).update(token_ablauf=timezone.now() - timedelta(minutes=1))
        self.assertEqual(Client().get(reverse("portal:passwort", args=[token])).status_code, 404)
        self.assertEqual(Client().get(reverse("portal:passwort", args=["x" * 43])).status_code, 404)

    def test_passwort_vergessen_ohne_enumeration(self):
        mail.outbox = []
        r1 = Client().post(reverse("portal:passwort_vergessen"), {"email": self.pb_ka.email})
        r2 = Client().post(reverse("portal:passwort_vergessen"), {"email": "nicht@da.example"})
        self.assertEqual(r1.status_code, r2.status_code)
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(PortalProtokoll.objects.filter(aktion=PA.RESET_ANGEFORDERT, portal_benutzer=self.pb_ka)
                        .exists())

    def test_ungesichertes_passwort_abgelehnt(self):
        self.assertTrue(S.passwort_pruefen("ka-12345678", self.pb_ka))
        self.assertTrue(S.passwort_pruefen("123"))
        self.assertFalse(S.passwort_pruefen("Sehr-sicheres!Pw2026"))


# ------------------------------------------------------------------ GoBD / Belege / Protokoll

class GoBDTests(Basis):
    def test_pdf_download_aus_archiv_unveraendert(self):
        c = self.portal(self.pb_ka)
        vorher = Beleg.objects.filter(pk=self.rechnung_a.pk).values()[0]
        r = c.get(reverse("portal:beleg_pdf", args=[self.rechnung_a.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        with self.rechnung_a.pdf.open("rb") as f:
            self.assertEqual(r.content, f.read())
        self.assertEqual(Beleg.objects.filter(pk=self.rechnung_a.pk).values()[0], vorher)
        e = PortalProtokoll.objects.filter(aktion=PA.DOWNLOAD, portal_benutzer=self.pb_ka).latest("pk")
        self.assertIn(self.rechnung_a.nummer, e.objekt)
        self.assertEqual(e.partner_id, self.kunde_a.pk)

    def test_manipuliertes_pdf_wird_nicht_ausgeliefert(self):
        c = self.portal(self.pb_ka)
        pfad = self.rechnung_a.pdf.path
        with open(pfad, "rb") as f:
            original = f.read()
        try:
            with open(pfad, "wb") as f:
                f.write(original + b"%manipuliert")
            r = c.get(reverse("portal:beleg_pdf", args=[self.rechnung_a.pk]))
            self.assertEqual(r.status_code, 409)
            self.assertTrue(PortalProtokoll.objects.filter(aktion=PA.VERWEIGERT, objekt__startswith="PDF").exists())
        finally:
            with open(pfad, "wb") as f:
                f.write(original)

    def test_ansichten_und_anmeldungen_protokolliert(self):
        c = self.portal(self.pb_ka)
        c.get(reverse("portal:beleg", args=[self.rechnung_a.pk]))
        aktionen = set(PortalProtokoll.objects.filter(portal_benutzer=self.pb_ka).values_list("aktion", flat=True))
        self.assertTrue({PA.ANMELDUNG, PA.ANSICHT, PA.PASSWORT, PA.ANGELEGT} <= aktionen)

    def test_trigger_protokoll_unveraenderlich(self):
        e = PortalProtokoll.objects.filter(portal_benutzer=self.pb_ka).first()
        for sql in ("UPDATE portale_portalprotokoll SET text = 'x' WHERE id = %s",
                    "DELETE FROM portale_portalprotokoll WHERE id = %s"):
            with self.subTest(sql), self.assertRaises(DatabaseError), transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(sql, [e.pk])

    def test_trigger_portalbenutzer_nicht_loeschbar(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("DELETE FROM portale_portalbenutzer WHERE id = %s", [self.pb_kb.pk])

    def test_trigger_lieferantenbestaetigung(self):
        lb = S.bestaetigung_erfassen(self.pb_la, self.best_a, "BESTAETIGT", auftragsnummer="AB-1")
        for sql in ("UPDATE portale_lieferantenbestaetigung SET bemerkung = 'x' WHERE id = %s",
                    "UPDATE portale_lieferantenbestaetigung SET status = 'UEBERNOMMEN' WHERE id = %s",
                    "DELETE FROM portale_lieferantenbestaetigung WHERE id = %s"):
            with self.subTest(sql), self.assertRaises(DatabaseError), transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(sql, [lb.pk])
        S.bestaetigung_verwerfen(lb, self.einkauf, "Doppelt")
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("UPDATE portale_lieferantenbestaetigung SET bearbeitung_text = 'y' WHERE id = %s",
                            [lb.pk])


# ------------------------------------------------------------------ Lieferantenbestätigungen

class BestaetigungTests(Basis):
    def test_erfassen_aendert_bestellung_nicht_uebernahme_setzt_termine(self):
        pos = list(self.best_a.positionen.order_by("position"))
        vorher = list(BestellPosition.objects.filter(bestellung=self.best_a).values("pk", "liefertermin", "menge"))
        b_vorher = Bestellung.objects.filter(pk=self.best_a.pk).values("status", "ihre_referenz", "summe_netto")[0]
        heute = timezone.localdate()
        c = self.portal(self.pb_la)
        r = c.post(reverse("portal:bestellung", args=[self.best_a.pk]), {
            "art": "TERMIN", "liefertermin": (heute + timedelta(days=20)).isoformat(), "auftragsnummer": "AB-77",
            f"termin_{pos[0].pk}": (heute + timedelta(days=10)).isoformat(), "bemerkung": "Teil 1 früher"})
        self.assertEqual(r.status_code, 302, r.content[:800])
        lb = Lieferantenbestaetigung.objects.get(bestellung=self.best_a)
        self.assertTrue(lb.nummer.startswith("LB-"))
        self.assertEqual(lb.status, Lieferantenbestaetigung.Status.NEU)
        self.assertEqual(list(BestellPosition.objects.filter(bestellung=self.best_a)
                              .values("pk", "liefertermin", "menge")), vorher)
        self.assertEqual(Bestellung.objects.filter(pk=self.best_a.pk)
                         .values("status", "ihre_referenz", "summe_netto")[0], b_vorher)
        self.assertTrue(PortalProtokoll.objects.filter(aktion=PA.BESTAETIGUNG, portal_benutzer=self.pb_la).exists())
        # intern übernehmen (Recht freigeben)
        self.client.force_login(self.einkauf)
        r = self.client.post(reverse("portale:bestaetigung_detail", args=[lb.pk]), {"aktion": "uebernehmen"})
        self.assertEqual(r.status_code, 302)
        lb.refresh_from_db()
        self.assertEqual(lb.status, Lieferantenbestaetigung.Status.UEBERNOMMEN)
        pos[0].refresh_from_db()
        pos[1].refresh_from_db()
        self.assertEqual(pos[0].liefertermin, heute + timedelta(days=10))
        self.assertEqual(pos[1].liefertermin, heute + timedelta(days=20))
        self.assertEqual(Bestellung.objects.get(pk=self.best_a.pk).ihre_referenz, "AB-77")
        with self.assertRaises(PortalFehler):
            S.bestaetigung_uebernehmen(lb, self.einkauf)

    def test_validierung(self):
        gestern = timezone.localdate() - timedelta(days=1)
        with self.assertRaisesMessage(PortalFehler, "Vergangenheit"):
            S.bestaetigung_erfassen(self.pb_la, self.best_a, "TERMIN", liefertermin=gestern)
        with self.assertRaisesMessage(PortalFehler, "abweichenden Liefertermin"):
            S.bestaetigung_erfassen(self.pb_la, self.best_a, "TERMIN")
        with self.assertRaisesMessage(PortalFehler, "begründen"):
            S.bestaetigung_erfassen(self.pb_la, self.best_a, "ABGELEHNT")
        lb = S.bestaetigung_erfassen(self.pb_la, self.best_a, "ABGELEHNT", bemerkung="Material fehlt")
        with self.assertRaisesMessage(PortalFehler, "Ablehnung"):
            S.bestaetigung_uebernehmen(lb, self.einkauf)
        with self.assertRaisesMessage(PortalFehler, "Vermerk"):
            S.bestaetigung_verwerfen(lb, self.einkauf, "")

    def test_stornierte_bestellung_nicht_bestaetigbar(self):
        b = bestellung_anlegen(self.lief_a, ["R-1010"], self.einkauf)
        ES.stornieren(b, self.einkauf, grund="Test")
        b.refresh_from_db()
        with self.assertRaisesMessage(PortalFehler, "keine Bestätigung"):
            S.bestaetigung_erfassen(self.pb_la, b, "BESTAETIGT")
        c = self.portal(self.pb_la)
        self.assertEqual(c.post(reverse("portal:bestellung", args=[b.pk]), {"art": "BESTAETIGT"}).status_code, 400)

    def test_uebernehmen_ohne_recht_verboten(self):
        lb = S.bestaetigung_erfassen(self.pb_la, self.best_a, "BESTAETIGT")
        self.client.force_login(self.vertrieb)  # Vertrieb: lesen/anlegen/ändern, aber nicht freigeben
        r = self.client.post(reverse("portale:bestaetigung_detail", args=[lb.pk]), {"aktion": "uebernehmen"})
        self.assertEqual(r.status_code, 403)
        lb.refresh_from_db()
        self.assertEqual(lb.status, "NEU")


# ------------------------------------------------------------------ Interne Verwaltung

class VerwaltungTests(Basis):
    def test_seiten_und_rechte(self):
        self.client.force_login(self.admin)
        urls = [reverse("portale:index"), reverse("portale:benutzer"), reverse("portale:benutzer_neu"),
                reverse("portale:benutzer_detail", args=[self.pb_ka.pk]),
                reverse("portale:benutzer_bearbeiten", args=[self.pb_ka.pk]),
                reverse("portale:bestaetigungen"), reverse("portale:protokoll"),
                reverse("portale:protokoll") + "?aktion=ANMELDUNG", reverse("portale:benutzer") + "?status=alle"]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.force_login(self.produktion)  # Produktion ohne Modul portale
        self.assertEqual(self.client.get(reverse("portale:index")).status_code, 403)
        self.client.force_login(self.gast)  # Nur Lesen
        self.assertEqual(self.client.get(reverse("portale:benutzer")).status_code, 200)
        self.assertEqual(self.client.get(reverse("portale:benutzer_neu")).status_code, 403)
        r = self.client.post(reverse("portale:benutzer_aktion", args=[self.pb_ka.pk, "sperren"]), {"grund": "x"})
        self.assertEqual(r.status_code, 403)

    def test_anlegen_sperren_entsperren_deaktivieren(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("portale:benutzer_neu"), {
            "partner": self.lief_b.pk, "email": "neu@lief-b.example", "name": "Neu", "rolle": "LIEFERANT",
            "einladen": "on"})
        pb = PortalBenutzer.objects.get(email="neu@lief-b.example")
        self.assertRedirects(r, reverse("portale:benutzer_detail", args=[pb.pk]))
        self.assertEqual(pb.erstellt_von, self.admin)
        r = self.client.post(reverse("portale:benutzer_neu"), {
            "partner": self.lief_b.pk, "email": "x@lief-b.example", "name": "X", "rolle": "KUNDE"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "kein Kunde")
        aktion = lambda a, **d: self.client.post(reverse("portale:benutzer_aktion", args=[pb.pk, a]), d)
        aktion("sperren", grund="Test")
        pb.refresh_from_db()
        self.assertTrue(pb.gesperrt)
        aktion("entsperren")
        pb.refresh_from_db()
        self.assertFalse(pb.gesperrt)
        aktion("deaktivieren")
        pb.refresh_from_db()
        self.assertFalse(pb.aktiv)
        self.assertEqual(aktion("unbekannt").status_code, 403)
        self.assertEqual(self.client.get(reverse("portale:benutzer_aktion", args=[pb.pk, "sperren"])).status_code,
                         405)
        self.assertEqual(set(pb.protokoll.values_list("aktion", flat=True)),
                         {PA.ANGELEGT, PA.EINGELADEN, PA.GESPERRT, PA.ENTSPERRT, PA.DEAKTIVIERT})

    def test_rollenwechsel_kunde_lieferant_verboten(self):
        with self.assertRaisesMessage(PortalFehler, "kein Lieferant"):
            S.benutzer_aendern(self.pb_ka, rolle="LIEFERANT")
        # Partner, der Kunde und Lieferant zugleich ist: Rollenwechsel trotzdem verboten
        Geschaeftspartner.objects.filter(pk=self.kunde_a.pk).update(ist_lieferant=True)
        with self.assertRaisesMessage(PortalFehler, "Wechsel"):
            S.benutzer_aendern(self.pb_ka, rolle="LIEFERANT")
        pb = S.benutzer_aendern(self.pb_ka, rolle="KUNDE")
        self.assertEqual(pb.rolle, "KUNDE")
        self.assertGreater(pb.sitzungs_version, self.pb_ka.sitzungs_version)

    def test_email_eindeutig(self):
        with self.assertRaisesMessage(PortalFehler, "existiert bereits"):
            S.benutzer_anlegen(self.kunde_a, "KA@kunde-a.example", "Dup", "KUNDE")

    def test_dashboard_hinweise(self):
        from django.test import RequestFactory
        from .views import dashboard_hinweise
        S.bestaetigung_erfassen(self.pb_la, self.best_a, "BESTAETIGT")
        req = RequestFactory().get("/")
        req.user = self.einkauf
        self.assertTrue(any("Lieferantenbestätigung" in h["text"] for h in dashboard_hinweise(req)))
        req.user = self.produktion
        self.assertEqual(dashboard_hinweise(req), [])


# ------------------------------------------------------------------ REST-API

class APITests(Basis):
    def setUp(self):
        self.api = APIClient()

    def test_benutzer_lebenszyklus(self):
        self.api.force_authenticate(self.einkauf)
        r = self.api.post(B + "benutzer/", {"partner": self.lief_b.pk, "email": "api@lief-b.example",
                                            "name": "API", "rolle": "LIEFERANT", "einladen": False}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["benutzer"]["id"]
        self.assertNotIn("passwort", r.json()["benutzer"])
        self.assertNotIn("token_hash", r.json()["benutzer"])
        self.assertEqual(self.api.post(B + "benutzer/", {"partner": self.lief_b.pk, "email": "api@lief-b.example",
                                                         "name": "API", "rolle": "LIEFERANT"},
                                       format="json").status_code, 409)
        r = self.api.patch(f"{B}benutzer/{pk}/", {"name": "API 2"}, format="json")
        self.assertEqual(r.json()["name"], "API 2")
        r = self.api.post(f"{B}benutzer/{pk}/einladen/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["versendet"])
        self.assertIsNone(r.json()["link"])
        self.assertEqual(self.api.post(f"{B}benutzer/{pk}/sperren/", {"grund": "x"}, format="json")
                         .json()["status_text"], "Gesperrt")
        self.assertFalse(self.api.post(f"{B}benutzer/{pk}/entsperren/").json()["gesperrt"])
        self.assertEqual(self.api.post(f"{B}benutzer/{pk}/deaktivieren/").status_code, 403)  # Einkauf: kein D
        self.api.force_authenticate(self.admin)
        self.assertEqual(self.api.delete(f"{B}benutzer/{pk}/").status_code, 405)  # nicht löschbar
        self.api.force_authenticate(self.einkauf)
        self.assertEqual(self.api.get(B + "benutzer/?rolle=XX").status_code, 400)
        self.assertEqual(self.api.get(B + "benutzer/?rolle=LIEFERANT").json()["count"], 3)

    def test_bestaetigungen_und_protokoll(self):
        lb = S.bestaetigung_erfassen(self.pb_la, self.best_a, "BESTAETIGT",
                                     liefertermin=timezone.localdate() + timedelta(days=5))
        self.api.force_authenticate(self.vertrieb)
        self.assertEqual(self.api.get(B + "bestaetigungen/?status=NEU").json()["count"], 1)
        self.assertEqual(self.api.post(f"{B}bestaetigungen/{lb.pk}/uebernehmen/").status_code, 403)
        self.api.force_authenticate(self.einkauf)
        r = self.api.post(f"{B}bestaetigungen/{lb.pk}/uebernehmen/", {"grund": "ok"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["geaenderte_positionen"], 2)
        self.assertEqual(self.api.post(f"{B}bestaetigungen/{lb.pk}/verwerfen/", {"grund": "x"},
                                       format="json").status_code, 409)
        r = self.api.get(B + "protokoll/?aktion=LB_UEBERN")
        self.assertEqual(r.json()["count"], 1)
        self.api.force_authenticate(self.admin)
        self.assertEqual(self.api.delete(f"{B}protokoll/{r.json()['results'][0]['id']}/").status_code, 405)
        k = self.api.get(B + "kennzahlen/").json()
        self.assertEqual(k["lieferanten"], 2)
        self.assertEqual(k["kunden"], 2)

    def test_ohne_recht(self):
        self.api.force_authenticate(self.produktion)
        for url in ("benutzer/", "bestaetigungen/", "protokoll/", "kennzahlen/"):
            self.assertEqual(self.api.get(B + url).status_code, 403, url)
        self.api.force_authenticate(None)
        self.assertIn(self.api.get(B + "benutzer/").status_code, (401, 403))


# ------------------------------------------------------------------ Hilfe / Query-Budget

class HilfeUndBudgetTests(Basis):
    def test_hilfe(self):
        from apps.core import hilfe
        hilfe.neu_laden()
        for seite in ("portale:index", "portale:benutzer", "portale:bestaetigungen", "portale:protokoll"):
            self.assertEqual(hilfe.fuer_seite(self.einkauf, seite).slug, "portale", seite)
        self.assertNotIn("portale", {x.slug for x in hilfe.sichtbare(self.produktion)})
        self.client.force_login(self.einkauf)
        self.assertEqual(self.client.get(reverse("core:hilfe_artikel", args=["portale"])).status_code, 200)

    def test_query_budget(self):
        for i in range(12):
            S.bestaetigung_erfassen(self.pb_la, self.best_a, "BESTAETIGT", auftragsnummer=f"Q-{i}")
        pruefen = []
        intern = Client()
        intern.force_login(self.admin)
        api = APIClient()
        api.force_authenticate(self.admin)
        lb = Lieferantenbestaetigung.objects.first()
        for url in (reverse("portale:index"), reverse("portale:benutzer"), reverse("portale:bestaetigungen"),
                    reverse("portale:protokoll"), reverse("portale:benutzer_detail", args=[self.pb_la.pk]),
                    reverse("portale:bestaetigung_detail", args=[lb.pk])):
            pruefen.append((intern, url))
        for url in ("benutzer/", "bestaetigungen/", "protokoll/", "kennzahlen/"):
            pruefen.append((api, B + url))
        ka, la = self.portal(self.pb_ka), self.portal(self.pb_la)
        for url in (reverse("portal:start"), reverse("portal:belege"), reverse("portal:auftraege"),
                    reverse("portal:offene_posten"), reverse("portal:beleg", args=[self.rechnung_a.pk]),
                    reverse("portal:auftrag", args=[self.auftrag_a.pk])):
            pruefen.append((ka, url))
        for url in (reverse("portal:start"), reverse("portal:bestellungen"), reverse("portal:bestaetigungen"),
                    reverse("portal:bestellung", args=[self.best_a.pk])):
            pruefen.append((la, url))
        for client, url in pruefen:
            client.get(url)  # Caches aufwärmen
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, f"{url}: {len(ctx)} Queries")

