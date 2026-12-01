"""CSV-Import einer Lieferantenpreisliste in den Lieferantenkatalog (Feature 6).

Format (Defaults):
* Eine Datei = Preisliste **eines** Lieferanten (wird im Dialog gewählt).
* Trennzeichen Semikolon (Komma/Tabulator werden an der Kopfzeile erkannt), Kodierung UTF-8 (mit/ohne BOM),
  ersatzweise Windows-1252. Erste Zeile = Spaltennamen (Groß-/Kleinschreibung egal, Aliase siehe ``SPALTEN``).
* Pflicht: ``artikelnummer`` (unsere Nummer) **oder** ``lieferanten_artikelnummer`` eines bereits vorhandenen
  Katalogeintrags dieses Lieferanten, sowie ``preis``.
* Zahlen im deutschen (1.234,56) oder technischen Format (1234.56); Datum TT.MM.JJJJ oder JJJJ-MM-TT.
* Preisstaffeln: mehrere Zeilen je Artikel mit Spalte ``ab_menge``. Zeile ohne ``ab_menge`` = Grundpreis; fehlt
  sie, gilt der Preis der kleinsten Staffel als Grundpreis. Ist die Spalte ``ab_menge`` vorhanden, werden die
  Staffeln der betroffenen Einträge ersetzt, sonst bleiben sie unverändert.
* Je Artikel und ``gueltig_ab`` entsteht bzw. ändert sich genau ein Eintrag. Ein offener Vorgänger-Eintrag, der
  vor dem neuen ``gueltig_ab`` beginnt, wird automatisch zum Vortag beendet (neue Preisliste ab Stichtag).
* Fehlerhafte Zeilen werden mit Zeilennummer gemeldet; der zugehörige Artikel wird dann komplett übersprungen,
  alle fehlerfreien Artikel werden übernommen.
"""
import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction

from apps.stammdaten.models import Artikel

from . import katalog
from .models import Lieferantenartikel

MAX_BYTES = 10 * 1024 * 1024
MAX_ZEILEN = 50000
SYNC_MAX_ZEILEN = 2000          # darüber wird der Import über die Job-Queue ausgeführt
VORSCHAU_MAX = 200
SPEICHER_ORDNER = "einkauf_import"

SPALTEN = {
    "artikelnummer": ("artikelnummer", "artikel", "artikel_nr", "artnr", "unsere_artikelnummer"),
    "lieferanten_artikelnummer": ("lieferanten_artikelnummer", "lief_artikelnummer", "lief_art_nr", "lief_artnr",
                                  "lieferantenartikelnummer", "bestellnummer"),
    "bezeichnung": ("bezeichnung", "lieferanten_bezeichnung", "text", "artikeltext"),
    "preis": ("preis", "einkaufspreis", "ek", "ek_preis", "nettopreis"),
    "ab_menge": ("ab_menge", "staffel", "staffel_ab", "ab"),
    "waehrung": ("waehrung", "wahrung", "currency"),
    "preiseinheit": ("preiseinheit", "pe", "preis_je"),
    "bestelleinheit": ("bestelleinheit", "einheit", "be"),
    "umrechnungsfaktor": ("umrechnungsfaktor", "faktor", "umrechnung"),
    "mindestmenge": ("mindestmenge", "mindestbestellmenge", "moq", "min_menge"),
    "verpackungseinheit": ("verpackungseinheit", "ve", "bestellintervall", "packungsgroesse"),
    "lieferzeit_tage": ("lieferzeit_tage", "lieferzeit", "wbz"),
    "gueltig_ab": ("gueltig_ab", "gultig_ab", "ab_datum", "gueltig_von"),
    "gueltig_bis": ("gueltig_bis", "gultig_bis", "bis_datum"),
    "hauptlieferant": ("hauptlieferant", "haupt"),
}
FELDER = {"bezeichnung": "lieferanten_bezeichnung", "lieferanten_artikelnummer": "lieferanten_artikelnummer",
          "waehrung": "waehrung", "preiseinheit": "preiseinheit", "bestelleinheit": "bestelleinheit",
          "umrechnungsfaktor": "umrechnungsfaktor", "mindestmenge": "mindestmenge",
          "verpackungseinheit": "verpackungseinheit", "lieferzeit_tage": "lieferzeit_tage",
          "gueltig_bis": "gueltig_bis", "hauptlieferant": "hauptlieferant"}


class ImportFehler(Exception):
    """Datei als Ganzes unbrauchbar (Kodierung, Kopfzeile, Größe)."""


@dataclass
class Gruppe:
    artikel: Artikel
    gueltig_ab: date | None
    zeilen: list = field(default_factory=list)
    werte: dict = field(default_factory=dict)
    grundpreis: Decimal | None = None
    staffeln: dict = field(default_factory=dict)
    fehlerhaft: bool = False
    eintrag: Lieferantenartikel | None = None
    vorgaenger: Lieferantenartikel | None = None

    @property
    def aktion(self):
        return "ändern" if self.eintrag else "neu"

    @property
    def preis(self):
        if self.grundpreis is not None:
            return self.grundpreis
        return self.staffeln[min(self.staffeln)] if self.staffeln else None


@dataclass
class Ergebnis:
    zeilen: int = 0
    gruppen: list = field(default_factory=list)
    fehler: list = field(default_factory=list)       # [(zeile, text)]
    staffeln_ersetzen: bool = False
    neu: int = 0
    geaendert: int = 0
    beendet: int = 0

    @property
    def gueltige(self):
        return [g for g in self.gruppen if not g.fehlerhaft]

    @property
    def uebersprungen(self):
        return sum(1 for g in self.gruppen if g.fehlerhaft)

    def als_dict(self):
        return {"zeilen": self.zeilen, "neu": self.neu, "geaendert": self.geaendert, "beendet": self.beendet,
                "uebersprungen": self.uebersprungen, "fehler": [f"Zeile {z}: {t}" if z else t
                                                               for z, t in self.fehler[:500]]}


# ------------------------------------------------------------------ Einlesen

def dekodieren(inhalt):
    if len(inhalt) > MAX_BYTES:
        raise ImportFehler(f"Die Datei ist größer als {MAX_BYTES // (1024 * 1024)} MB.")
    for kodierung in ("utf-8-sig", "cp1252"):
        try:
            return inhalt.decode(kodierung)
        except UnicodeDecodeError:
            continue
    raise ImportFehler("Die Datei konnte weder als UTF-8 noch als Windows-1252 gelesen werden.")


def _normieren(name):
    n = (name or "").strip().lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        n = n.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", n).strip("_")


def _zuordnung(kopf):
    alias = {a: k for k, liste in SPALTEN.items() for a in liste}
    zuordnung, unbekannt = {}, []
    for i, name in enumerate(kopf):
        k = alias.get(_normieren(name))
        if k and k not in zuordnung:
            zuordnung[k] = i
        elif name.strip():
            unbekannt.append(name.strip())
    return zuordnung, unbekannt


def zahl(text, feld):
    t = (text or "").strip().replace(" ", "").replace("\u00a0", "")
    if t.endswith("€"):
        t = t[:-1]
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        wert = Decimal(t)
    except InvalidOperation:
        raise ValueError(f"„{text.strip()}“ ist keine gültige Zahl ({feld}).") from None
    if not wert.is_finite():
        raise ValueError(f"„{text.strip()}“ ist keine gültige Zahl ({feld}).")
    return wert


def datum(text, feld):
    t = (text or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"„{t}“ ist kein gültiges Datum ({feld}, erwartet TT.MM.JJJJ).")


def wahrheitswert(text, feld):
    t = (text or "").strip().lower()
    if t in ("1", "ja", "j", "x", "wahr", "true", "yes"):
        return True
    if t in ("0", "nein", "n", "falsch", "false", "no", "-"):
        return False
    raise ValueError(f"„{text.strip()}“ – erwartet ja/nein ({feld}).")


def _zeilen(text):
    erste = text.split("\n", 1)[0]
    trenner = max((";", "\t", ","), key=erste.count) if erste else ";"
    if not erste.count(trenner):
        trenner = ";"
    return list(csv.reader(io.StringIO(text), delimiter=trenner))


def _zeile_lesen(z, roh, zuordnung):
    """Wandelt eine Rohzeile um → dict oder wirft ``ValueError`` mit deutscher Meldung."""
    def wert(k):
        i = zuordnung.get(k)
        return roh[i].strip() if i is not None and i < len(roh) else ""

    d = {"artikelnummer": wert("artikelnummer"), "lieferanten_artikelnummer": wert("lieferanten_artikelnummer")}
    if not d["artikelnummer"] and not d["lieferanten_artikelnummer"]:
        raise ValueError("Artikelnummer oder Lieferanten-Artikelnummer fehlt.")
    if not wert("preis"):
        raise ValueError("Preis fehlt.")
    d["preis"] = zahl(wert("preis"), "Preis")
    if d["preis"] < 0:
        raise ValueError("Der Preis darf nicht negativ sein.")
    if wert("ab_menge"):
        d["ab_menge"] = zahl(wert("ab_menge"), "Ab Menge")
        if d["ab_menge"] < 0:
            raise ValueError("„Ab Menge“ darf nicht negativ sein.")
        if d["ab_menge"] == 0:
            d.pop("ab_menge")
    for k in ("preiseinheit", "umrechnungsfaktor"):
        if wert(k):
            d[k] = zahl(wert(k), k.capitalize())
            if d[k] <= 0:
                raise ValueError(f"{k.capitalize()} muss größer 0 sein.")
    for k, text in (("mindestmenge", "Mindestmenge"), ("verpackungseinheit", "Verpackungseinheit")):
        if wert(k):
            d[k] = zahl(wert(k), text)
            if d[k] < 0:
                raise ValueError(f"{text} darf nicht negativ sein.")
    if wert("lieferzeit_tage"):
        lz = zahl(wert("lieferzeit_tage"), "Lieferzeit")
        if lz < 0 or lz != lz.to_integral_value():
            raise ValueError("Lieferzeit muss eine ganze Zahl von Tagen ≥ 0 sein.")
        d["lieferzeit_tage"] = int(lz)
    for k, text in (("gueltig_ab", "Gültig ab"), ("gueltig_bis", "Gültig bis")):
        d[k] = datum(wert(k), text) if wert(k) else None
    if d["gueltig_ab"] and d["gueltig_bis"] and d["gueltig_bis"] < d["gueltig_ab"]:
        raise ValueError("„Gültig bis“ liegt vor „Gültig ab“.")
    if wert("waehrung"):
        w = wert("waehrung").upper()
        if len(w) != 3 or not w.isalpha():
            raise ValueError(f"„{wert('waehrung')}“ ist kein gültiger Währungscode (z. B. EUR).")
        d["waehrung"] = w
    if wert("hauptlieferant"):
        d["hauptlieferant"] = wahrheitswert(wert("hauptlieferant"), "Hauptlieferant")
    for k, laenge in (("bezeichnung", 200), ("bestelleinheit", 10), ("lieferanten_artikelnummer", 50)):
        if wert(k):
            if len(wert(k)) > laenge:
                raise ValueError(f"{k.replace('_', ' ').capitalize()} ist länger als {laenge} Zeichen.")
            d[k] = wert(k)
    return d


# ------------------------------------------------------------------ Analyse

def analysieren(text, lieferant):
    """Liest und prüft die Datei vollständig, ohne zu speichern → ``Ergebnis``."""
    zeilen = _zeilen(text)
    while zeilen and not any(c.strip() for c in zeilen[-1]):
        zeilen.pop()
    if not zeilen:
        raise ImportFehler("Die Datei ist leer.")
    zuordnung, _unbekannt = _zuordnung(zeilen[0])
    if "preis" not in zuordnung or not ({"artikelnummer", "lieferanten_artikelnummer"} & zuordnung.keys()):
        raise ImportFehler("Kopfzeile unvollständig: benötigt werden die Spalten „artikelnummer“ (oder "
                           "„lieferanten_artikelnummer“) und „preis“. Gefunden: "
                           + ", ".join(c.strip() for c in zeilen[0] if c.strip()) + ".")
    daten = zeilen[1:]
    if len(daten) > MAX_ZEILEN:
        raise ImportFehler(f"Die Datei hat mehr als {MAX_ZEILEN} Datenzeilen.")
    erg = Ergebnis(zeilen=0, staffeln_ersetzen="ab_menge" in zuordnung)

    gelesen = []
    for nr, roh in enumerate(daten, start=2):
        if not any(c.strip() for c in roh):
            continue
        erg.zeilen += 1
        try:
            gelesen.append((nr, _zeile_lesen(nr, roh, zuordnung)))
        except ValueError as exc:
            erg.fehler.append((nr, str(exc)))
            gelesen.append((nr, None))

    nummern = {d["artikelnummer"] for _, d in gelesen if d and d["artikelnummer"]}
    artikel = {a.artikelnummer: a for a in Artikel.objects.filter(artikelnummer__in=nummern)}
    vorhandene = list(Lieferantenartikel.objects.filter(lieferant=lieferant).select_related("artikel"))
    nach_lief_nr = {}
    for e in vorhandene:
        if e.lieferanten_artikelnummer:
            nach_lief_nr.setdefault(e.lieferanten_artikelnummer, e.artikel)
    nach_schluessel = {(e.artikel_id, e.gueltig_ab): e for e in vorhandene}

    gruppen, fehlerhafte_artikel = {}, set()
    for nr, d in gelesen:
        if d is None:
            continue
        a = artikel.get(d["artikelnummer"]) if d["artikelnummer"] else nach_lief_nr.get(d["lieferanten_artikelnummer"])
        if a is None:
            if d["artikelnummer"]:
                erg.fehler.append((nr, f"Artikel „{d['artikelnummer']}“ nicht gefunden."))
            else:
                erg.fehler.append((nr, f"Lieferanten-Artikelnummer „{d['lieferanten_artikelnummer']}“ ist bei "
                                       f"diesem Lieferanten nicht bekannt – bitte Spalte „artikelnummer“ angeben."))
            continue
        schluessel = (a.pk, d["gueltig_ab"])
        g = gruppen.setdefault(schluessel, Gruppe(artikel=a, gueltig_ab=d["gueltig_ab"]))
        g.zeilen.append(nr)
        if "ab_menge" in d:
            if d["ab_menge"] in g.staffeln:
                erg.fehler.append((nr, f"Staffel „ab {d['ab_menge']}“ für {a.artikelnummer} ist doppelt."))
                g.fehlerhaft = True
            g.staffeln[d["ab_menge"]] = d["preis"]
        else:
            if g.grundpreis is not None:
                erg.fehler.append((nr, f"Grundpreis für {a.artikelnummer} ist doppelt (Spalte „ab_menge“ leer)."))
                g.fehlerhaft = True
            g.grundpreis = d["preis"]
        for k, modellfeld in FELDER.items():
            if k in d and d[k] is not None and modellfeld not in g.werte:
                g.werte[modellfeld] = d[k]

    # Zeilenfehler eines Artikels → ganzen Artikel überspringen
    fehler_zeilen = {z for z, _ in erg.fehler}
    for nr, d in gelesen:
        if nr in fehler_zeilen and d is not None:
            a = artikel.get(d["artikelnummer"]) if d["artikelnummer"] else nach_lief_nr.get(
                d["lieferanten_artikelnummer"])
            if a:
                fehlerhafte_artikel.add(a.pk)
    je_artikel = {}
    for e in vorhandene:
        je_artikel.setdefault(e.artikel_id, []).append(e)
    for (artikel_id, ab), g in gruppen.items():
        if artikel_id in fehlerhafte_artikel:
            g.fehlerhaft = True
        g.eintrag = nach_schluessel.get((artikel_id, ab))
        if g.fehlerhaft:
            continue
        bis = g.werte.get("gueltig_bis", g.eintrag.gueltig_bis if g.eintrag else None)
        probe = Lieferantenartikel(lieferant=lieferant, artikel=g.artikel, gueltig_ab=ab, gueltig_bis=bis)
        if ab and bis and bis < ab:
            erg.fehler.append((g.zeilen[0], f"{g.artikel.artikelnummer}: „Gültig bis“ liegt vor „Gültig ab“."))
            g.fehlerhaft = True
            continue
        andere = [w for w in je_artikel.get(artikel_id, []) if w is not g.eintrag and _ueberlappt(w, probe)]
        in_datei = [x for (aid, x_ab), x in gruppen.items() if aid == artikel_id and x is not g and _ueberlappt(
            Lieferantenartikel(gueltig_ab=x_ab, gueltig_bis=x.werte.get("gueltig_bis")), probe)]
        if in_datei:
            erg.fehler.append((g.zeilen[0], f"{g.artikel.artikelnummer}: mehrere sich überschneidende "
                                            f"Gültigkeitszeiträume in der Datei – bitte „gueltig_bis“ angeben."))
            g.fehlerhaft = True
            continue
        if (len(andere) == 1 and isinstance(andere[0], Lieferantenartikel) and andere[0].pk and ab
                and (andere[0].gueltig_ab is None or andere[0].gueltig_ab < ab)):
            g.vorgaenger = andere[0]
        elif andere:
            erg.fehler.append((g.zeilen[0], f"{g.artikel.artikelnummer}: Gültigkeitszeitraum überschneidet sich mit "
                                            f"einem vorhandenen Eintrag – bitte „gueltig_ab“ angeben oder den "
                                            f"vorhandenen Eintrag anpassen."))
            g.fehlerhaft = True
    erg.gruppen = list(gruppen.values())
    erg.fehler.sort(key=lambda f: f[0])
    return erg


def _ueberlappt(a, b):
    return ((a.gueltig_ab is None or b.gueltig_bis is None or a.gueltig_ab <= b.gueltig_bis)
            and (a.gueltig_bis is None or b.gueltig_ab is None or a.gueltig_bis >= b.gueltig_ab))


# ------------------------------------------------------------------ Übernahme

@transaction.atomic
def importieren(text, lieferant, fortschritt=None):
    """Analysiert und übernimmt alle fehlerfreien Artikel → ``Ergebnis``."""
    erg = analysieren(text, lieferant)
    gueltige = erg.gueltige
    for i, g in enumerate(gueltige, start=1):
        if g.vorgaenger:
            Lieferantenartikel.objects.filter(pk=g.vorgaenger.pk).update(gueltig_bis=g.gueltig_ab - timedelta(days=1))
            erg.beendet += 1
        e = g.eintrag or Lieferantenartikel(lieferant=lieferant, artikel=g.artikel, gueltig_ab=g.gueltig_ab)
        for k, v in g.werte.items():
            setattr(e, k, v)
        e.einkaufspreis = g.preis
        neu = e.pk is None
        e.save()
        katalog.hauptlieferant_setzen(e)
        if erg.staffeln_ersetzen:
            katalog.staffeln_setzen(e, list(g.staffeln.items()))
        if neu:
            erg.neu += 1
        else:
            erg.geaendert += 1
        if fortschritt and i % 200 == 0:
            fortschritt(int(i * 100 / len(gueltige)), f"{i} von {len(gueltige)} Artikeln übernommen")
    return erg


def fehlerbericht_csv(erg):
    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";")
    w.writerow(["Zeile", "Fehler"])
    for z, t in erg.fehler:
        w.writerow([z or "", t])
    return puffer.getvalue().encode("utf-8-sig")


# ------------------------------------------------------------------ Zwischenablage für Vorschau → Übernahme

def ablegen(text, benutzer):
    """Legt den Dateiinhalt für die Bestätigung ab (Dateispeicher, von allen Workern lesbar) → Kennung."""
    kennung = f"{benutzer.pk}-{uuid.uuid4().hex}"
    default_storage.save(f"{SPEICHER_ORDNER}/{kennung}.csv", ContentFile(text.encode("utf-8")))
    return kennung


def _pfad(kennung, benutzer):
    if not re.fullmatch(r"\d+-[0-9a-f]{32}", kennung or "") or not kennung.startswith(f"{benutzer.pk}-"):
        raise ImportFehler("Die Importdatei ist nicht mehr vorhanden – bitte erneut hochladen.")
    return f"{SPEICHER_ORDNER}/{kennung}.csv"


def holen(kennung, benutzer):
    pfad = _pfad(kennung, benutzer)
    if not default_storage.exists(pfad):
        raise ImportFehler("Die Importdatei ist nicht mehr vorhanden – bitte erneut hochladen.")
    with default_storage.open(pfad) as f:
        return f.read().decode("utf-8"), pfad


def entfernen(pfad):
    if pfad and default_storage.exists(pfad):
        default_storage.delete(pfad)


def zaehle_zeilen(text):
    return max(sum(1 for z in text.splitlines() if z.strip()) - 1, 0)

