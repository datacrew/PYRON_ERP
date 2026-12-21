"""Werkzeuge (MCP-„Tools“) der MCP-Schnittstelle – feste, rein lesende Abfragen über das ORM.

Jedes Werkzeug ist eine fest programmierte Abfrage mit streng geprüften Parametern (JSON-Schema, keine
Zusatzfelder, Längen- und Zeichenbeschränkung). Es gibt kein freies SQL und keine vom Client zusammengesetzten
Abfragen. Ein Werkzeug ist für einen Zugang nur nutzbar, wenn

1. die Administration es für den Zugang **ausdrücklich freigegeben** hat,
2. alle Datenbereiche (Datenkategorien), die es liefert, für den Zugang freigegeben sind und
3. der an den Zugang gebundene ERP-Benutzer das Rechte-Modul des Werkzeugs lesen darf.

Die Abfragen verwenden dieselben rechtegeprüften Quellen wie der KI-Assistent (``apps.assistent.quellen``): Über MCP
ist damit nicht mehr sichtbar als in der regulären Oberfläche. Personal-, Finanz-, Dokument-/E-Mail-Inhalte und der
Geschäftspartnerstamm werden von keinem Werkzeug gelesen.
"""
import re
from dataclasses import dataclass, field

from django.db.models import Sum
from django.utils import timezone

from apps.assistent import quellen as Q
from apps.core.permissions import hat_recht
from apps.ki import kategorien as K

NUMMER = r"^[A-Za-z0-9][A-Za-z0-9\-/_.]{0,49}$"
SCHLUESSEL = r"^[a-z0-9_]{1,60}$"
MAX_KENNZAHLEN = 10


class ParameterFehler(ValueError):
    """Ungültige Argumente eines Werkzeugaufrufs (JSON-RPC-Fehler -32602)."""


@dataclass(frozen=True)
class Parameter:
    name: str
    beschreibung: str
    pflicht: bool = False
    max_laenge: int = 50
    min_laenge: int = 1
    muster: str = ""
    auswahl: tuple = ()

    def schema(self):
        s = {"type": "string", "description": self.beschreibung, "minLength": self.min_laenge,
             "maxLength": self.max_laenge}
        if self.muster:
            s["pattern"] = self.muster
        if self.auswahl:
            s["enum"] = list(self.auswahl)
        return s


@dataclass(frozen=True)
class Werkzeug:
    code: str
    titel: str
    beschreibung: str
    modul: str                 # Rechte-Modul (Recht „lesen“ nötig); leer = Hilfe (Sichtbarkeit je Artikel)
    kategorien: tuple          # Datenbereiche, die das Werkzeug liefert – alle müssen freigegeben sein
    funktion: object = None
    parameter: tuple = field(default_factory=tuple)

    def eingabe_schema(self):
        return {"type": "object", "properties": {p.name: p.schema() for p in self.parameter},
                "required": [p.name for p in self.parameter if p.pflicht], "additionalProperties": False}

    def fuer_client(self):
        """Beschreibung für ``tools/list`` (MCP)."""
        return {"name": self.code, "title": self.titel, "description": self.beschreibung,
                "inputSchema": self.eingabe_schema(),
                "annotations": {"title": self.titel, "readOnlyHint": True, "destructiveHint": False,
                                "idempotentHint": True, "openWorldHint": False}}

    def argumente_pruefen(self, argumente):
        """Streng gegen das Schema prüfen → bereinigtes Dict; wirft ``ParameterFehler``."""
        if argumente is None:
            argumente = {}
        if not isinstance(argumente, dict):
            raise ParameterFehler("Die Argumente müssen ein JSON-Objekt sein.")
        bekannt = {p.name: p for p in self.parameter}
        fremd = sorted(set(argumente) - set(bekannt))
        if fremd:
            raise ParameterFehler(f"Unbekannte Argumente: {', '.join(fremd)[:200]}")
        sauber = {}
        for p in self.parameter:
            wert = argumente.get(p.name)
            if wert is None or wert == "":
                if p.pflicht:
                    raise ParameterFehler(f"Argument „{p.name}“ fehlt.")
                continue
            if not isinstance(wert, str):
                raise ParameterFehler(f"Argument „{p.name}“ muss ein Text sein.")
            wert = wert.strip()
            if not p.min_laenge <= len(wert) <= p.max_laenge:
                raise ParameterFehler(f"Argument „{p.name}“: {p.min_laenge} bis {p.max_laenge} Zeichen erlaubt.")
            if p.muster and not re.fullmatch(p.muster, wert):
                raise ParameterFehler(f"Argument „{p.name}“ enthält unzulässige Zeichen.")
            if p.auswahl and wert not in p.auswahl:
                raise ParameterFehler(f"Argument „{p.name}“: erlaubt sind {', '.join(p.auswahl)}.")
            sauber[p.name] = wert
        return sauber

    def berechtigt(self, user):
        return not self.modul or hat_recht(user, self.modul)

    def freigegeben(self, zugang):
        return self.code in (zugang.werkzeuge or []) and set(self.kategorien) <= set(zugang.datenkategorien or [])

    def nutzbar(self, zugang, user):
        return self.freigegeben(zugang) and self.berechtigt(user)


# ------------------------------------------------------------------ Abfragen

def _hilfe(user, args, freigaben):
    return Q.hilfe_quellen(user, args["suchbegriff"])


def _artikel(user, args, freigaben):
    """Artikel zur Nummer; Lagerbestand nur mit Leserecht „lager“ und freigegebenem Datenbereich „Lager“."""
    from apps.stammdaten.models import Artikel

    quellen = []
    for a in Artikel.objects.select_related("einheit").filter(artikelnummer__iexact=args["artikelnummer"])[:1]:
        zeilen = [f"Artikel {a.artikelnummer}: {a.bezeichnung}", f"Artikelart: {a.get_art_display()}",
                  f"Einheit: {a.einheit.code}", f"Aktiv: {'ja' if a.aktiv else 'nein'}"]
        kategorien = [K.ARTIKEL]
        if K.LAGER in freigaben and hat_recht(user, "lager"):
            from apps.lager.models import Bestand

            summe = Bestand.objects.filter(artikel=a).aggregate(s=Sum("menge"))["s"]
            zeilen.append(f"Lagerbestand gesamt (alle Lagerorte): {Q._zahl(summe or 0)} {a.einheit.code}")
            kategorien.append(K.LAGER)
        quellen.append(Q.Quelle("datensatz", "stammdaten", a.artikelnummer, f"Artikel {a.artikelnummer}",
                                "\n".join(zeilen), tuple(kategorien),
                                Q._url(user, "stammdaten", "stammdaten:artikel_bearbeiten", a.pk),
                                datenstand=timezone.now()))
    return quellen


def _fertigungsauftrag(user, args, freigaben):
    return Q._fa_quellen(user, args["nummer"])


def _kundenauftrag(user, args, freigaben):
    return Q._auftrag_quellen(user, args["nummer"])


def _bestellung(user, args, freigaben):
    return Q._bestellung_quellen(user, args["nummer"])


URSACHE_WORT = {"MATERIAL": "material", "KAPAZITAET": "kapazität", "FREIGABE": "freigabe", "TERMIN": "termin"}


def _engpass(user, args, freigaben):
    """Engpassradar: die Auswahl wird aus den geprüften Parametern zusammengesetzt (feste Regeln des Assistenten)."""
    teile = ["engpass"]
    if args.get("linie"):
        teile += ["linie", args["linie"]]
    if args.get("ursache"):
        teile.append(URSACHE_WORT[args["ursache"]])
    return Q.engpass_quellen(user, " ".join(teile))


def _kennzahlen(user, args, freigaben):
    from apps.kennzahlen import registry
    from apps.kennzahlen.filter import KennzahlFilter

    sichtbar = registry.sichtbar(user)
    if args.get("schluessel"):
        sichtbar = [k for k in sichtbar if k.schluessel == args["schluessel"]]
    f = KennzahlFilter.standard(None)
    quellen = []
    for k in sichtbar[:MAX_KENNZAHLEN]:
        e = registry.berechnen(k.schluessel, f, cache=True)
        wert = f"{Q._zahl(e.wert)} {k.einheit}" if e.wert is not None else "kein Wert (nicht ermittelbar)"
        text = "\n".join([f"Kennzahl {k.name} (Schlüssel {k.schluessel}): {wert}", f"Status: {e.status_text}",
                          f"Zeitraum: {Q._d(f.von)} bis {Q._d(f.bis)}", f"Datenbasis: {e.basis} {k.basis_einheit}",
                          f"Formel: {k.formel}"])
        quellen.append(Q.Quelle("kennzahl", "kennzahlen", k.schluessel, f"Kennzahl {k.name}", text, (K.PRODUKTION,),
                                Q._url(user, "kennzahlen", "kennzahlen:index"), datenstand=e.datenstand,
                                datenstand_text="" if e.datenstand else "keine Daten im Zeitraum",
                                hinweise=list(e.hinweise)))
    return quellen


# ------------------------------------------------------------------ Verzeichnis

WERKZEUGE = [
    Werkzeug("hilfe_suchen", "Hilfe durchsuchen",
             "Sucht in der ERP-Hilfe (Bedienungsanleitung) nach einem Begriff und liefert die passendsten "
             "Abschnitte – nur Hilfeartikel, die der Benutzer sehen darf. Enthält keine Geschäftsdaten.",
             "", (K.HILFE,), _hilfe,
             (Parameter("suchbegriff", "Suchbegriff oder kurze Frage, z. B. „Retoure anlegen“", True, 200, 2),)),
    Werkzeug("artikel_abrufen", "Artikel abrufen",
             "Liefert Stammdaten eines Artikels zur exakten Artikelnummer (Bezeichnung, Art, Einheit, aktiv); mit "
             "freigegebenem Datenbereich „Lager“ zusätzlich den Gesamtbestand.",
             "stammdaten", (K.ARTIKEL,), _artikel,
             (Parameter("artikelnummer", "Exakte Artikelnummer", True, 50, 1, NUMMER),)),
    Werkzeug("fertigungsauftrag_abrufen", "Fertigungsauftrag abrufen",
             "Liefert Status, Menge, gemeldete Gutmenge und Termine eines Fertigungsauftrags zur exakten Nummer.",
             "produktion", (K.PRODUKTION, K.ARTIKEL), _fertigungsauftrag,
             (Parameter("nummer", "Exakte Nummer des Fertigungsauftrags", True, 50, 1, NUMMER),)),
    Werkzeug("kundenauftrag_abrufen", "Kundenauftrag abrufen",
             "Liefert Status, Termine und Positionen (Artikel, Menge, geliefert, Liefertermin) eines "
             "Kundenauftrags zur exakten Nummer; enthält den Kundennamen.",
             "vertrieb", (K.BELEGE, K.ARTIKEL), _kundenauftrag,
             (Parameter("nummer", "Exakte Nummer des Kundenauftrags", True, 50, 1, NUMMER),)),
    Werkzeug("bestellung_abrufen", "Bestellung abrufen",
             "Liefert Status, Datum, Liefertermin und Nettosumme einer Bestellung zur exakten Nummer; enthält den "
             "Lieferantennamen.",
             "einkauf", (K.BELEGE,), _bestellung,
             (Parameter("nummer", "Exakte Nummer der Bestellung", True, 50, 1, NUMMER),)),
    Werkzeug("engpassradar_abfragen", "Engpassradar abfragen",
             "Liefert gefährdete Fertigungsaufträge aus dem Engpassradar mit Befunden und Datenstand, optional "
             "eingeschränkt auf eine Produktionslinie (Code) und eine Ursache.",
             "engpassradar", (K.PRODUKTION, K.LAGER), _engpass,
             (Parameter("linie", "Code der Produktionslinie, z. B. L1 (leer = alle Linien)", False, 30, 1, NUMMER),
              Parameter("ursache", "Ursache: MATERIAL, KAPAZITAET, FREIGABE oder TERMIN (leer = alle)", False, 10, 1,
                        auswahl=tuple(URSACHE_WORT)))),
    Werkzeug("kennzahlen_abfragen", "Produktionskennzahlen abfragen",
             "Liefert Produktionskennzahlen (Wert, Status, Zeitraum, Datenbasis, Formel, Datenstand), die der "
             "Benutzer sehen darf – alle oder eine bestimmte über ihren Schlüssel.",
             "kennzahlen", (K.PRODUKTION,), _kennzahlen,
             (Parameter("schluessel", "Schlüssel der Kennzahl (leer = alle sichtbaren)", False, 60, 1, SCHLUESSEL),)),
]

NACH_CODE = {w.code: w for w in WERKZEUGE}
AUSWAHL = [(w.code, w.titel) for w in WERKZEUGE]


def nutzbare(zugang, user):
    """Werkzeuge, die der Client sehen und aufrufen darf (Freigabe ∧ Datenbereiche ∧ Benutzerrecht)."""
    return [w for w in WERKZEUGE if w.nutzbar(zugang, user)]
