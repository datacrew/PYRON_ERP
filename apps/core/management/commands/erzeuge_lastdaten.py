"""Lastdaten-Generator für Performance-Messungen (nur Entwicklungs-/Test-Datenbanken!).

Erzeugt realistische Massendaten (Standard laut Feature-Agenda P0/17):
  5.000 Geschäftspartner (mit Adresse), 20.000 Artikel, 100.000 Belege mit 1–6 Positionen,
  500.000 Lagerbewegungen, 200.000 Buchungen (je 2 Zeilen) und offene Posten zu Ausgangsrechnungen.

Alle erzeugten Datensätze tragen das Kennzeichen „LAST-“ (Nummern) bzw. quelle="lastdaten" und können mit
``--aufraeumen`` restlos entfernt werden. Der Lauf ist idempotent: vorhandene Lastdaten werden vor einer
Neuerzeugung automatisch entfernt. Mit ``--faktor`` lässt sich die Menge skalieren (z. B. 0.01 für Tests).

GoBD: Die Schutz-Trigger (Belege, Buchungen, Lagerjournal) werden ausschließlich innerhalb der Transaktion
dieses Befehls und nur für die betroffenen Tabellen abgeschaltet (ALTER TABLE … DISABLE TRIGGER ist
transaktional – bei Fehlern greift der Rollback auch für die Trigger). Echte Daten werden nie verändert:
Gelöscht werden nur Datensätze mit Lastdaten-Kennzeichen. Im Produktivbetrieb (DEBUG=0) verweigert der
Befehl jede Ausführung.
"""
import random
import time
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

KENNUNG = "LAST-"
QUELLE = "lastdaten"
STANDARD = {"partner": 5_000, "artikel": 20_000, "belege": 100_000, "bewegungen": 500_000, "buchungen": 200_000}
BATCH = 5_000

# Tabellen mit GoBD-/Journal-Triggern, die für Massen-Insert und Aufräumen kurz abgeschaltet werden
TRIGGER = {
    "belege_beleg": "belege_beleg_gobd",
    "belege_belegposition": "belege_position_gobd",
    "fibu_buchung": "fibu_buchung_gobd",
    "fibu_buchungszeile": "fibu_zeile_gobd",
    "lager_lagerbewegung": "lager_bewegung_unveraenderlich",
}

FIRMEN = ["Maschinenbau", "Stahlhandel", "Metallbau", "Elektrotechnik", "Antriebstechnik", "Hydraulik",
          "Kunststofftechnik", "Werkzeugbau", "Logistik", "Anlagenbau", "Feinmechanik", "Gießerei"]
NAMEN = ["Müller", "Schmidt", "Schneider", "Fischer", "Weber", "Meyer", "Wagner", "Becker", "Schulz", "Hoffmann",
         "Koch", "Bauer", "Richter", "Klein", "Wolf", "Schröder", "Neumann", "Schwarz", "Zimmermann", "Braun"]
RECHTSFORM = ["GmbH", "GmbH & Co. KG", "AG", "KG", "e. K."]
ORTE = [("80331", "München"), ("70173", "Stuttgart"), ("90402", "Nürnberg"), ("50667", "Köln"),
        ("20095", "Hamburg"), ("10115", "Berlin"), ("04109", "Leipzig"), ("60311", "Frankfurt am Main"),
        ("86150", "Augsburg"), ("93047", "Regensburg"), ("97070", "Würzburg"), ("89073", "Ulm")]
TEILE = ["Welle", "Flansch", "Lagerbock", "Zahnrad", "Gehäuse", "Deckel", "Schraube M8", "Mutter M10",
         "Dichtung", "Profil", "Blech", "Rohr", "Buchse", "Halter", "Platte", "Achse", "Ritzel", "Feder"]
WERKSTOFF = ["S235", "S355", "1.4301", "AlMg3", "C45", "42CrMo4", "PA6", "POM", "CuZn39Pb3"]


@contextmanager
def trigger_aus(cursor):
    """Schaltet die GoBD-/Journal-Trigger NUR innerhalb der laufenden Transaktion ab."""
    for tabelle, trigger in TRIGGER.items():
        cursor.execute(f'ALTER TABLE "{tabelle}" DISABLE TRIGGER "{trigger}"')
    yield
    # Django legt FKs als DEFERRABLE an – offene Prüfungen erst abschließen, sonst ist ALTER TABLE gesperrt
    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    for tabelle, trigger in TRIGGER.items():
        cursor.execute(f'ALTER TABLE "{tabelle}" ENABLE TRIGGER "{trigger}"')


class Command(BaseCommand):
    help = ("Erzeugt Massendaten für Performance-Messungen (nur Dev/Test). Kennzeichen „LAST-“, "
            "entfernbar mit --aufraeumen.")

    def add_arguments(self, parser):
        parser.add_argument("--faktor", type=float, default=1.0,
                            help="Skalierung der Standardmengen (1.0 = 100.000 Belege; 0.01 für Schnelltests)")
        parser.add_argument("--aufraeumen", action="store_true", help="Nur vorhandene Lastdaten entfernen")
        parser.add_argument("--seed", type=int, default=17, help="Zufalls-Startwert (reproduzierbare Daten)")

    # ------------------------------------------------------------------ Einstieg
    def handle(self, *args, faktor, aufraeumen, seed, **opts):
        if not settings.DEBUG:
            raise CommandError("Lastdaten sind nur in Entwicklungs-/Testumgebungen erlaubt (DJANGO_DEBUG=1). "
                               "Im Produktivbetrieb wird dieser Befehl nicht ausgeführt.")
        if connection.vendor != "postgresql":
            raise CommandError("Der Lastdaten-Generator benötigt PostgreSQL.")
        if faktor <= 0:
            raise CommandError("--faktor muss größer als 0 sein.")
        start = time.monotonic()
        with transaction.atomic(), connection.cursor() as cur, trigger_aus(cur):
            geloescht = self.aufraeumen(cur)
            if geloescht:
                self.stdout.write(f"Vorhandene Lastdaten entfernt: {geloescht}")
            if not aufraeumen:
                self.rnd = random.Random(seed)
                mengen = {k: max(1, int(v * faktor)) for k, v in STANDARD.items()}
                self.erzeugen(cur, mengen)
        if not aufraeumen:
            with connection.cursor() as cur:
                for tabelle in ("stammdaten_artikel", "stammdaten_geschaeftspartner", "belege_beleg",
                                "belege_belegposition", "lager_lagerbewegung", "fibu_buchung",
                                "fibu_buchungszeile", "fibu_offenerposten"):
                    cur.execute(f'ANALYZE "{tabelle}"')
        self.stdout.write(self.style.SUCCESS(f"Fertig in {time.monotonic() - start:.1f} s."))

    # ------------------------------------------------------------------ Aufräumen
    def aufraeumen(self, cur):
        """Löscht ausschließlich gekennzeichnete Lastdaten (abhängige Tabellen zuerst)."""
        like = KENNUNG + "%"
        schritte = [
            ("offene Posten", "DELETE FROM fibu_offenerposten WHERE belegnr LIKE %s", [like]),
            ("Buchungszeilen", "DELETE FROM fibu_buchungszeile WHERE buchung_id IN "
                               "(SELECT id FROM fibu_buchung WHERE quelle = %s)", [QUELLE]),
            ("Buchungen", "DELETE FROM fibu_buchung WHERE quelle = %s", [QUELLE]),
            ("Lagerbewegungen", "DELETE FROM lager_lagerbewegung WHERE quelle = %s", [QUELLE]),
            ("Belegpositionen", "DELETE FROM belege_belegposition WHERE beleg_id IN "
                                "(SELECT id FROM belege_beleg WHERE nummer LIKE %s)", [like]),
            ("Belege", "DELETE FROM belege_beleg WHERE nummer LIKE %s", [like]),
            ("Adressen", "DELETE FROM stammdaten_adresse WHERE partner_id IN "
                         "(SELECT id FROM stammdaten_geschaeftspartner WHERE nummer LIKE %s)", [like]),
            ("Artikel", "DELETE FROM stammdaten_artikel WHERE artikelnummer LIKE %s", [like]),
            ("Partner", "DELETE FROM stammdaten_geschaeftspartner WHERE nummer LIKE %s", [like]),
            ("Lagerorte", "DELETE FROM lager_lagerort WHERE code LIKE %s", [like]),
        ]
        ergebnis = []
        for name, sql, params in schritte:
            cur.execute(sql, params)
            if cur.rowcount:
                ergebnis.append(f"{cur.rowcount} {name}")
        return ", ".join(ergebnis)

    # ------------------------------------------------------------------ Erzeugen
    def erzeugen(self, cur, mengen):
        from apps.fibu.services import geschaeftsjahr_anlegen
        from apps.lager.models import Lagerort
        from apps.stammdaten.models import Einheit, Konto, Steuersatz

        einheiten = list(Einheit.objects.values_list("pk", flat=True))
        steuersaetze = list(Steuersatz.objects.filter(aktiv=True).values_list("pk", "satz"))
        lagerorte = list(Lagerort.objects.values_list("pk", flat=True))
        if not lagerorte:  # z. B. reine Grunddaten ohne Demodaten: eigenes, gekennzeichnetes Lager anlegen
            lagerorte = [Lagerort.objects.create(code=f"{KENNUNG}HL", bezeichnung="Lastdaten-Hauptlager").pk]
        konten = list(Konto.objects.filter(aktiv=True).values_list("pk", flat=True)[:200])
        if not (einheiten and steuersaetze and lagerorte and konten):
            raise CommandError("Grunddaten fehlen – bitte zuerst „manage.py erp_grunddaten“ ausführen "
                               "(Einheiten, Steuersätze, Lagerorte, Kontenrahmen).")
        heute = date.today()
        self.tage = 730  # Daten über zwei Jahre verteilt
        for jahr in {(heute - timedelta(days=self.tage)).year, heute.year}:
            for j in range(jahr, heute.year + 1):
                geschaeftsjahr_anlegen(j)
        self.heute = heute

        partner = self._partner(mengen["partner"])
        artikel = self._artikel(mengen["artikel"], einheiten, steuersaetze)
        self._belege(cur, mengen["belege"], partner, artikel)
        self._bewegungen(cur, mengen["bewegungen"], artikel, lagerorte)
        self._buchungen(cur, mengen["buchungen"], partner, konten)

    def _datum(self):
        return self.heute - timedelta(days=self.rnd.randint(0, self.tage))

    def _melden(self, text, n):
        self.stdout.write(f"  {f'{n:,}'.replace(',', '.'):>9} {text}")

    def _partner(self, n):
        from apps.stammdaten.models import Adresse, Geschaeftspartner

        objekte = []
        for i in range(1, n + 1):
            name = (f"{self.rnd.choice(NAMEN)} {self.rnd.choice(FIRMEN)} {self.rnd.choice(RECHTSFORM)}")
            kunde = self.rnd.random() < 0.7
            objekte.append(Geschaeftspartner(
                nummer=f"{KENNUNG}{i:06d}", name=name, ist_kunde=kunde, ist_lieferant=not kunde or
                self.rnd.random() < 0.2, email=f"info{i}@lastdaten.invalid", aktiv=self.rnd.random() > 0.05))
        Geschaeftspartner.objects.bulk_create(objekte, batch_size=BATCH)
        ids = list(Geschaeftspartner.objects.filter(nummer__startswith=KENNUNG).values_list("pk", flat=True))
        adressen = []
        for pk in ids:
            plz, ort = self.rnd.choice(ORTE)
            adressen.append(Adresse(partner_id=pk, typ="HAUPT", strasse=f"Industriestraße {self.rnd.randint(1, 200)}",
                                    plz=plz, ort=ort))
        Adresse.objects.bulk_create(adressen, batch_size=BATCH)
        self._melden("Geschäftspartner (mit Adresse)", len(ids))
        return ids

    def _artikel(self, n, einheiten, steuersaetze):
        from apps.stammdaten.models import Artikel

        arten = [a for a, _ in Artikel.Art.choices]
        objekte = []
        for i in range(1, n + 1):
            ek = Decimal(self.rnd.randint(50, 500_000)) / 100
            objekte.append(Artikel(
                artikelnummer=f"{KENNUNG}{i:07d}",
                bezeichnung=f"{self.rnd.choice(TEILE)} {self.rnd.choice(WERKSTOFF)} "
                            f"{self.rnd.randint(5, 400)} mm",
                art=self.rnd.choice(arten), einheit_id=self.rnd.choice(einheiten),
                steuersatz_id=steuersaetze[0][0], einkaufspreis=ek,
                verkaufspreis=(ek * Decimal("1.35")).quantize(Decimal("0.01")),
                ean=f"40{i:011d}", aktiv=self.rnd.random() > 0.03))
        Artikel.objects.bulk_create(objekte, batch_size=BATCH)
        ids = list(Artikel.objects.filter(artikelnummer__startswith=KENNUNG).values("pk", "bezeichnung",
                                                                                     "verkaufspreis"))
        self._melden("Artikel", len(ids))
        return ids

    def _belege(self, cur, n, partner, artikel):
        from apps.belege.models import Beleg, BelegPosition

        arten = ["ANGEBOT"] * 25 + ["AUFTRAG"] * 20 + ["LIEFERSCHEIN"] * 15 + ["RECHNUNG"] * 30 + \
                ["GUTSCHRIFT"] * 2 + ["BESTELLUNG"] * 8
        stati = ["ENTWURF"] * 10 + ["FREIGEGEBEN"] * 30 + ["FESTGESCHRIEBEN"] * 55 + ["STORNIERT"] * 5
        kuerzel = {"ANGEBOT": "AN", "AUFTRAG": "AB", "LIEFERSCHEIN": "LS", "RECHNUNG": "RE", "GUTSCHRIFT": "GS",
                   "BESTELLUNG": "BE"}
        erzeugt = 0
        for block in range(0, n, BATCH):
            belege = []
            for i in range(block + 1, min(n, block + BATCH) + 1):
                art = self.rnd.choice(arten)
                belege.append(Beleg(belegart=art, nummer=f"{KENNUNG}{kuerzel[art]}-{i:07d}",
                                    status=self.rnd.choice(stati), partner_id=self.rnd.choice(partner),
                                    belegdatum=self._datum(), betreff=f"Lastdaten {kuerzel[art]} {i}"))
            Beleg.objects.bulk_create(belege, batch_size=BATCH)
            positionen = []
            for b in belege:
                netto = Decimal(0)
                for p in range(1, self.rnd.randint(1, 6) + 1):
                    a = self.rnd.choice(artikel)
                    menge = Decimal(self.rnd.randint(1, 50))
                    betrag = (menge * a["verkaufspreis"]).quantize(Decimal("0.01"))
                    netto += betrag
                    positionen.append(BelegPosition(beleg_id=b.pk, position=p * 10, artikel_id=a["pk"],
                                                    bezeichnung=a["bezeichnung"], menge=menge, einheit="Stk",
                                                    einzelpreis=a["verkaufspreis"], betrag_netto=betrag))
                b.summe_netto = netto
                b.summe_steuer = (netto * Decimal("0.19")).quantize(Decimal("0.01"))
                b.summe_brutto = b.summe_netto + b.summe_steuer
            BelegPosition.objects.bulk_create(positionen, batch_size=BATCH)
            Beleg.objects.bulk_update(belege, ["summe_netto", "summe_steuer", "summe_brutto"], batch_size=BATCH)
            erzeugt += len(belege)
        # auto_now_add überschreibt erstellt_am – realistisch auf das Belegdatum verteilen
        cur.execute("UPDATE belege_beleg SET erstellt_am = belegdatum + time '08:00' + (id %% 600) * interval '1 minute' "
                    "WHERE nummer LIKE %s", [KENNUNG + "%"])
        self._melden("Belege (mit Positionen)", erzeugt)

    def _bewegungen(self, cur, n, artikel, lagerorte):
        from apps.lager.models import Lagerbewegung

        arten = ["ZUGANG"] * 40 + ["ABGANG"] * 50 + ["UMBUCHUNG"] * 7 + ["INVENTUR"] * 3
        for block in range(0, n, BATCH * 2):
            objekte = []
            for _ in range(block, min(n, block + BATCH * 2)):
                art = self.rnd.choice(arten)
                a = self.rnd.choice(artikel)
                menge = Decimal(self.rnd.randint(1, 200))
                preis = a["verkaufspreis"] / Decimal("1.35")
                ort = self.rnd.choice(lagerorte)
                objekte.append(Lagerbewegung(
                    buchungsdatum=self._datum(), art=art, artikel_id=a["pk"],
                    menge=menge if art != "ABGANG" else -menge,
                    von_lagerort_id=ort if art in ("ABGANG", "UMBUCHUNG") else None,
                    nach_lagerort_id=ort if art in ("ZUGANG", "UMBUCHUNG", "INVENTUR") else None,
                    bewertungspreis=preis.quantize(Decimal("0.0001")),
                    wert=(menge * preis).quantize(Decimal("0.01")),
                    durchschnittspreis_neu=preis.quantize(Decimal("0.0001")), bestand_neu=menge,
                    quelle=QUELLE, beleg_nummer=f"{KENNUNG}LB"))
            Lagerbewegung.objects.bulk_create(objekte, batch_size=BATCH)
        cur.execute("UPDATE lager_lagerbewegung SET zeitpunkt = buchungsdatum + time '06:00' "
                    "+ (id %% 840) * interval '1 minute' WHERE quelle = %s", [QUELLE])
        self._melden("Lagerbewegungen", n)

    def _buchungen(self, cur, n, partner, konten):
        from apps.fibu.models import Buchung, Buchungszeile, OffenerPosten, Periode

        perioden = list(Periode.objects.values_list("pk", "beginn", "ende"))

        def periode(d):
            for pk, beginn, ende in perioden:
                if beginn <= d <= ende:
                    return pk
            raise CommandError(f"Keine Buchungsperiode für {d}.")

        op_konto = konten[0]
        offen_vorhanden = False  # mindestens ein offener Posten, unabhängig vom Zufall (Listen-/Budgettests)
        for block in range(0, n, BATCH):
            buchungen, daten = [], []
            for i in range(block + 1, min(n, block + BATCH) + 1):
                d = self._datum()
                buchungen.append(Buchung(nummer=f"{KENNUNG}{i:07d}", periode_id=periode(d), belegdatum=d,
                                         belegnr=f"{KENNUNG}RE-{i:07d}", text=f"Lastdaten Buchung {i}",
                                         status="FESTGESCHRIEBEN" if self.rnd.random() < 0.7 else "ERFASST",
                                         quelle=QUELLE, quelle_id=str(i)))
            Buchung.objects.bulk_create(buchungen, batch_size=BATCH)
            zeilen, posten = [], []
            for b in buchungen:
                betrag = Decimal(self.rnd.randint(1_000, 2_500_000)) / 100
                soll, haben = self.rnd.sample(konten, 2)
                p = self.rnd.choice(partner)
                zeilen += [Buchungszeile(buchung_id=b.pk, position=1, konto_id=soll, soll=betrag, partner_id=p),
                           Buchungszeile(buchung_id=b.pk, position=2, konto_id=haben, haben=betrag)]
                if self.rnd.random() < 0.1:  # jede zehnte Buchung erzeugt einen offenen Posten
                    bezahlt = self.rnd.random() < 0.6 and offen_vorhanden
                    offen_vorhanden = offen_vorhanden or not bezahlt
                    posten.append(OffenerPosten(
                        art="D", partner_id=p, konto_id=op_konto, buchung_id=b.pk, belegnr=b.belegnr,
                        belegdatum=b.belegdatum, faellig_am=b.belegdatum + timedelta(days=30), betrag=betrag,
                        offen=Decimal(0) if bezahlt else betrag))
            Buchungszeile.objects.bulk_create(zeilen, batch_size=BATCH)
            OffenerPosten.objects.bulk_create(posten, batch_size=BATCH)
        self._melden("Buchungen (je 2 Zeilen, ~10 % mit offenem Posten)", n)
