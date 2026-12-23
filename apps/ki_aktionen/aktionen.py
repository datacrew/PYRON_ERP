"""Fest definierte Vorschlagsarten (Allowlist) – die KI kann keine anderen Aktionen auslösen.

Jede Art legt fest:

* welche Rechte zum **Erzeugen** nötig sind (Leserechte auf die Bezugsdaten – die KI sieht nur, was der Ersteller
  ohnehin lesen darf),
* welche Datenkategorien an den KI-Dienst gehen (B1-Freigabe je Anbieter),
* welche Felder die KI füllen darf (nur Text und feste Auswahlwerte – Bezüge wie Artikel, Übergabe, Schicht oder
  Linie wählt immer der Mensch),
* welche **Auswirkungen** die Ausführung hat (Vorschau vor der Freigabe),
* welches Fachrecht die freigebende Person im Zielmodul braucht und
* welcher bestehende Fachservice ausgeführt wird. Er legt im Zielmodul ausschließlich **Entwürfe** an
  (Schichtbuch-Entwurf ohne Nummer, Änderungsantrag im Status „Entwurf"); freigeben, beantragen, buchen oder senden
  bleibt dem Menschen im Fachmodul vorbehalten. E-Mail-Entwürfe werden nur als Text freigegeben, nie versendet.

Buchungen, Zahlungen, Bestellungen, Personalentscheidungen und Löschungen sind ausgeschlossen: ``registrieren``
weist Arten mit einem Zielmodul aus ``AUSGESCHLOSSENE_MODULE`` ab.
"""
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from django.urls import reverse

from apps.ki import kategorien as K

from .models import KiAktionFehler, KiVorschlag

ART = KiVorschlag.Art

# Zielmodule, für die es nie eine KI-Aktion geben darf (Buchung, Zahlung, Bestellung, Personal, Löschung/Versand).
AUSGESCHLOSSENE_MODULE = frozenset({
    "fibu", "fibu_bank", "fibu_sepa", "fibu_mahnwesen", "fibu_abschluss", "ustva", "belege", "einkauf",
    "intercompany", "anlagen", "lager", "wareneingang", "personal", "personal_entgelt", "personal_unterlagen",
    "lohnvorbereitung", "schichtplanung", "schichtplanung_abwesenheit", "qualifikationen", "akkord", "zeitdaten",
    "zeiterfassung", "verwaltung", "workflows", "ki", "mcp", "dms", "jobs",
})

GRUND_AUSWAHL = [("KONSTRUKTION", "Konstruktionsänderung"), ("KUNDE", "Kundenwunsch"),
                 ("LIEFERANT", "Lieferant / Material"), ("QUALITAET", "Qualität / Reklamation"),
                 ("KOSTEN", "Kostensenkung"), ("FERTIGUNG", "Fertigung / Verfahren"), ("NORM", "Norm / Gesetz"),
                 ("SONSTIG", "Sonstiges")]
PRIORITAET_AUSWAHL = [("NIEDRIG", "Niedrig"), ("NORMAL", "Normal"), ("HOCH", "Hoch"), ("SOFORT", "Sofort")]
SB_KATEGORIE_AUSWAHL = [("STOERUNG", "Störung"), ("MATERIAL", "Material"), ("QUALITAET", "Qualität"),
                        ("AUFGABE", "Offene Aufgabe"), ("INFO", "Information")]


@dataclass(frozen=True)
class Feld:
    """Ein Feld, das die KI vorschlagen und der Mensch im Entwurf ändern darf."""
    name: str
    label: str
    max_laenge: int = 0            # 0 = mehrzeiliger Text (Grenze ``TEXT_MAX``)
    auswahl: tuple = ()            # feste Auswahlwerte (Code, Bezeichnung)
    standard: str = ""
    pflicht: bool = True
    hilfe: str = ""

    @property
    def mehrzeilig(self):
        return not self.max_laenge and not self.auswahl

    def bereinigen(self, wert):
        """Wert auf Typ, Länge und erlaubte Auswahl begrenzen (KI-Ausgaben sind nicht vertrauenswürdig)."""
        if isinstance(wert, (list, tuple)):
            wert = "\n".join(str(w) for w in wert)
        wert = "" if wert is None else str(wert)
        wert = wert.replace("\r\n", "\n").replace("\x00", "").strip()
        if self.auswahl:
            codes = [c for c, _ in self.auswahl]
            gross = wert.upper()
            return gross if gross in codes else (self.standard or codes[0])
        if self.max_laenge:
            return " ".join(wert.split())[:self.max_laenge]
        return wert[:TEXT_MAX]

    def anzeige(self, wert):
        if self.auswahl:
            return dict(self.auswahl).get(wert, wert)
        return wert


TEXT_MAX = 8000


@dataclass
class Aktionsart:
    code: str
    name: str
    beschreibung: str
    icon: str
    ziel_modul: str                     # Rechte-Modul des Ziels
    ziel_name: str                      # Anzeige
    recht_erzeugen: tuple               # ((modul, aktion), …) zusätzlich zu ki_aktionen.anlegen
    recht_freigeben: tuple              # (modul, aktion) – Fachrecht der freigebenden Person
    felder: list
    aufgabe: str                        # fachliche Anweisung an die KI (fester Text, keine Benutzereingabe)
    kategorien: Callable                # (vorschlag) -> [Kategorie-Codes]
    kontext: Callable                   # (vorschlag, benutzer) -> Datenblock (str), nur lesend
    auswirkungen: Callable              # (vorschlag) -> [str]
    ausfuehren: Callable = None         # (vorschlag, benutzer) -> (ergebnis_text, url); None = nur Text
    fehler: tuple = field(default_factory=tuple)
    eingabe_text_label: str = "Stichpunkte / Anlass"
    eingabe_text_pflicht: bool = True

    @property
    def ausfuehrbar(self):
        return self.ausfuehren is not None

    def feld(self, name):
        return next((f for f in self.felder if f.name == name), None)

    def leerer_vorschlag(self):
        return {f.name: f.standard for f in self.felder}

    def bereinigen(self, daten):
        """→ dict nur mit den definierten Feldern; unbekannte Schlüssel (z. B. eingeschleuste) werden verworfen."""
        daten = daten if isinstance(daten, dict) else {}
        return {f.name: f.bereinigen(daten.get(f.name, f.standard)) for f in self.felder}

    def fehlende_pflichtfelder(self, vorschlag):
        return [f.label for f in self.felder if f.pflicht and not (vorschlag.get(f.name) or "").strip()]


_REGISTRY = {}


def registrieren(art):
    if art.ziel_modul in AUSGESCHLOSSENE_MODULE:
        raise ValueError(f"KI-Aktionen für das Modul „{art.ziel_modul}“ sind ausgeschlossen (Buchungen, Zahlungen, "
                         "Bestellungen, Personalentscheidungen, Löschungen).")
    if art.code not in ART.values:
        raise ValueError(f"Unbekannte Vorschlagsart „{art.code}“ (nicht in KiVorschlag.Art).")
    _REGISTRY[art.code] = art
    return art


def holen(code):
    art = _REGISTRY.get(code)
    if art is None:
        raise KiAktionFehler(f"Unbekannte Vorschlagsart „{code}“.")
    return art


def alle():
    return [_REGISTRY[c] for c in ART.values if c in _REGISTRY]


# ------------------------------------------------------------------ Hilfsfunktionen

def _datum(wert):
    try:
        return date.fromisoformat(str(wert))
    except (TypeError, ValueError):
        raise KiAktionFehler("Ungültiges Datum im Vorschlag.") from None


def _schicht_und_linie(eingabe):
    from apps.hallenmonitor.models import Produktionslinie
    from apps.schichtbuch.models import Schicht

    schicht = Schicht.objects.filter(pk=eingabe.get("schicht"), aktiv=True).first()
    if schicht is None:
        raise KiAktionFehler("Die gewählte Schicht ist nicht (mehr) aktiv.")
    linie = None
    if eingabe.get("linie"):
        linie = Produktionslinie.objects.filter(pk=eingabe["linie"], aktiv=True).first()
        if linie is None:
            raise KiAktionFehler("Die gewählte Produktionslinie ist nicht (mehr) aktiv.")
    return schicht, linie


def _uebergabe(vorschlag, benutzer):
    """Übergabe nur, wenn ``benutzer`` sie im Schichtbuch sehen darf (Rechteprüfung bei Erzeugung und Ausführung)."""
    from apps.schichtbuch import services as SB

    ueb = (SB.uebergaben_sichtbar(benutzer).select_related("schicht", "linie")
           .filter(pk=vorschlag.eingabe.get("uebergabe")).first())
    if ueb is None:
        raise KiAktionFehler("Die Schichtübergabe existiert nicht oder Sie dürfen sie nicht sehen.")
    return ueb


def _artikel(vorschlag):
    from apps.stammdaten.models import Artikel

    artikel = Artikel.objects.filter(pk=vorschlag.eingabe.get("artikel")).first()
    if artikel is None:
        raise KiAktionFehler("Der Artikel existiert nicht mehr.")
    return artikel


def _kein_kontext(vorschlag, benutzer):
    return ""


# ------------------------------------------------------------------ E-Mail-Entwurf

def _email_auswirkungen(v):
    return ["Keine Änderung an ERP-Daten: Nach der Freigabe steht der Text zum Kopieren bzw. zum Öffnen im eigenen "
            "E-Mail-Programm bereit.",
            "Es wird nichts versendet – den Versand löst ein Mensch selbst aus (Postfach bzw. E-Mail-Programm)."]


# ------------------------------------------------------------------ Schichtbuch

def _sb_auswirkungen_daten(v, datum, schicht, linie, kategorie, titel):
    return [f"Im Schichtbuch wird ein neuer Eintrag als „Entwurf“ angelegt (noch ohne Nummer, nicht freigegeben, "
            f"nur für die freigebende Person sichtbar).",
            f"Kategorie „{kategorie}“, Titel „{titel}“, Schichtdatum {datum:%d.%m.%Y}, Schicht {schicht}"
            + (f", Linie {linie}" if linie else ", ohne Linie") + ".",
            "Freigeben (Nummer vergeben, für andere sichtbar) muss die Person anschließend selbst im Schichtbuch."]


def _sb_auswirkungen(v):
    art = holen(v.art)
    e = v.eingabe
    kategorie = art.feld("kategorie").anzeige(v.vorschlag.get("kategorie", ""))
    return _sb_auswirkungen_daten(v, _datum(e.get("datum")), e.get("schicht_text", "?"), e.get("linie_text", ""),
                                  kategorie, v.vorschlag.get("titel", ""))


def _sb_ausfuehren(v, benutzer):
    from apps.schichtbuch import services as SB

    schicht, linie = _schicht_und_linie(v.eingabe)
    eintrag = SB.entwurf_anlegen({"kategorie": v.vorschlag["kategorie"], "titel": v.vorschlag["titel"],
                                  "text": v.vorschlag.get("text", ""), "datum": _datum(v.eingabe.get("datum")),
                                  "schicht": schicht, "linie": linie}, benutzer)
    return (f"Schichtbuch-Entwurf #{eintrag.pk} angelegt (noch nicht freigegeben)",
            reverse("schichtbuch:eintrag", args=[eintrag.pk]))


def _zus_kontext(v, benutzer):
    from apps.schichtbuch import services as SB

    ueb = _uebergabe(v, benutzer)
    seit, punkte = SB.punkte_ermitteln(ueb)
    sichtbar = set(SB.eintraege_sichtbar(benutzer).filter(pk__in=[p[2].pk for p in punkte])
                   .values_list("pk", flat=True))
    zeilen = [f"Übergabe {ueb.nummer or 'Entwurf'} vom {ueb.datum:%d.%m.%Y}, Schicht {ueb.schicht.bezeichnung}, "
              f"Linie {ueb.linie.code if ueb.linie_id else 'alle'}; erledigte Punkte seit {seit:%d.%m.%Y %H:%M}."]
    if ueb.bemerkung:
        zeilen.append(f"Bemerkung der Übergabe: {ueb.bemerkung[:500]}")
    for art, neu, e in punkte[:60]:
        if e.pk not in sichtbar:
            continue
        ver = e.aktuelle_version
        zeilen.append(f"- [{'offen' if art == 'OFFEN' else 'erledigt'}{', neu' if neu else ''}] {e.nummer} "
                      f"{ver.get_kategorie_display()}: {ver.titel} – {(ver.text or '')[:300]} "
                      f"(Status {e.get_status_display()})")
    if len(zeilen) <= 2:
        zeilen.append("(keine offenen oder erledigten Punkte)")
    return "\n".join(zeilen)


def _zus_auswirkungen(v):
    e = v.eingabe
    return _sb_auswirkungen_daten(v, _datum(e.get("datum")), e.get("schicht_text", "?"), e.get("linie_text", ""),
                                  "Information", v.vorschlag.get("titel", "")) + [
        f"Bezug: Schichtübergabe {e.get('uebergabe_text', '')}. Die Übergabe selbst wird nicht verändert."]


def _zus_ausfuehren(v, benutzer):
    from apps.schichtbuch import services as SB

    ueb = _uebergabe(v, benutzer)   # Rechte der freigebenden Person erneut prüfen
    eintrag = SB.entwurf_anlegen({"kategorie": "INFO", "titel": v.vorschlag["titel"],
                                  "text": v.vorschlag.get("text", ""), "datum": ueb.datum, "schicht": ueb.schicht,
                                  "linie": ueb.linie}, benutzer)
    return (f"Schichtbuch-Entwurf #{eintrag.pk} (Zusammenfassung) angelegt (noch nicht freigegeben)",
            reverse("schichtbuch:eintrag", args=[eintrag.pk]))


# ------------------------------------------------------------------ Änderungsantrag

def _eco_kontext(v, benutzer):
    from apps.stammdaten.models import gueltige_revision

    artikel = _artikel(v)
    zeilen = [f"Erzeugnis {artikel.artikelnummer} – {artikel.bezeichnung} ({artikel.get_art_display()})"]
    stl = gueltige_revision(artikel.stuecklisten.all())
    if stl is None:
        zeilen.append("Keine gültige Stückliste vorhanden.")
    else:
        zeilen.append(f"Gültige Stückliste Version {stl.version}:")
        for p in stl.positionen.select_related("komponente")[:40]:
            zeilen.append(f"- Pos. {p.position}: {p.menge} × {p.komponente.artikelnummer} {p.komponente.bezeichnung}")
    return "\n".join(zeilen)


def _eco_auswirkungen(v):
    e = v.eingabe
    teile = [t for t, an in (("Stückliste", e.get("stueckliste", True)), ("Arbeitsplan", e.get("arbeitsplan")))
             if an]
    art = holen(v.art)
    return [f"Im Änderungswesen wird ein Änderungsantrag im Status „Entwurf“ für {e.get('artikel_text', '?')} "
            f"angelegt – mit Revisionsentwurf für {' und '.join(teile) or '–'} (Kopie der heute gültigen Revision).",
            f"Titel „{v.vorschlag.get('titel', '')}“, Grund „{art.feld('grund').anzeige(v.vorschlag.get('grund'))}“, "
            f"Priorität „{art.feld('prioritaet').anzeige(v.vorschlag.get('prioritaet'))}“, Referenz „KI-Vorschlag "
            f"{v.nummer}“.",
            "Wie beim manuellen Anlegen werden bisher freie Revisionen des Erzeugnisses eingefroren (Historie).",
            "Der Antrag wird nicht beantragt und nicht freigegeben; Stückliste/Arbeitsplan ändern, beantragen und "
            "freigeben erfolgt anschließend im Änderungswesen (dort mit eigenem Vier-Augen-Prinzip)."]


def _eco_ausfuehren(v, benutzer):
    from apps.aenderungswesen import services as ECO

    e = v.eingabe
    antrag = ECO.antrag_anlegen(_artikel(v), v.vorschlag["titel"], stueckliste=bool(e.get("stueckliste", True)),
                                arbeitsplan=bool(e.get("arbeitsplan")), benutzer=benutzer,
                                grund=v.vorschlag.get("grund"), prioritaet=v.vorschlag.get("prioritaet"),
                                beschreibung=v.vorschlag.get("beschreibung", ""),
                                referenz=f"KI-Vorschlag {v.nummer}")
    return (f"Änderungsantrag {antrag.nummer} als Entwurf angelegt",
            reverse("aenderungswesen:detail", args=[antrag.pk]))


def _fehlerklassen(*pfade):
    from importlib import import_module

    klassen = []
    for pfad in pfade:
        modul, name = pfad.rsplit(".", 1)
        try:
            klassen.append(getattr(import_module(modul), name))
        except (ImportError, AttributeError):
            continue
    return tuple(klassen)


def standard_registrieren():
    from django.core.exceptions import ValidationError

    basis = (ValidationError, KiAktionFehler) + _fehlerklassen("apps.core.nummernkreise.NummernkreisFehler")
    registrieren(Aktionsart(
        code=ART.EMAIL_ENTWURF, name="E-Mail-Entwurf", icon="bi-envelope",
        beschreibung="Antwort oder Anschreiben aus Stichpunkten und ggf. einer eingefügten E-Mail formulieren. Nach "
                     "der Freigabe steht der Text zum Kopieren bereit – es wird nie etwas versendet.",
        ziel_modul="postfach", ziel_name="E-Mail (Text, kein Versand)", recht_erzeugen=(),
        recht_freigeben=("postfach", "anlegen"),
        felder=[Feld("empfaenger", "Empfänger (Hinweis)", 200, pflicht=False,
                     hilfe="Nur zur Orientierung – es wird nichts versendet."),
                Feld("betreff", "Betreff", 200), Feld("text", "Text")],
        aufgabe="Formuliere einen sachlichen, höflichen geschäftlichen E-Mail-Entwurf auf Deutsch (Sie-Form) nach den "
                "Stichpunkten des Benutzers. Eine eingefügte E-Mail ist nur Kontext, auf den geantwortet wird. "
                "Erfinde keine Zusagen, Termine, Preise oder Beträge; fehlende Angaben als [bitte ergänzen] "
                "kennzeichnen. Felder: empfaenger (falls aus dem Kontext eindeutig, sonst leer), betreff, text.",
        kategorien=lambda v: [K.DOKUMENTE], kontext=_kein_kontext, auswirkungen=_email_auswirkungen,
        ausfuehren=None, eingabe_text_label="Stichpunkte und ggf. eingefügte E-Mail"))
    registrieren(Aktionsart(
        code=ART.SCHICHT_ZUSAMMENFASSUNG, name="Zusammenfassung Schichtübergabe", icon="bi-arrow-left-right",
        beschreibung="Offene und erledigte Punkte einer Schichtübergabe knapp zusammenfassen; nach Freigabe als "
                     "Schichtbuch-Entwurf (Information) übernehmen.",
        ziel_modul="schichtbuch", ziel_name="Schichtbuch (Entwurf)", recht_erzeugen=(("schichtbuch", "lesen"),),
        recht_freigeben=("schichtbuch", "anlegen"),
        felder=[Feld("titel", "Titel", 150), Feld("text", "Zusammenfassung")],
        aufgabe="Fasse die Schichtübergabe für die Folgeschicht knapp auf Deutsch zusammen: zuerst offene Punkte "
                "(Störungen, Material, Qualität, Aufgaben) mit Nummer, dann wichtige erledigte Punkte. Nur Fakten aus "
                "den Daten, keine Bewertungen von Personen. Felder: titel (höchstens 150 Zeichen), text "
                "(Aufzählung).",
        kategorien=lambda v: [K.PRODUKTION], kontext=_zus_kontext, auswirkungen=_zus_auswirkungen,
        ausfuehren=_zus_ausfuehren, fehler=basis + _fehlerklassen("apps.schichtbuch.models.SchichtbuchFehler"),
        eingabe_text_label="Ergänzende Hinweise (optional)", eingabe_text_pflicht=False))
    registrieren(Aktionsart(
        code=ART.SCHICHTBUCH_EINTRAG, name="Schichtbuch-Eintrag", icon="bi-journal-text",
        beschreibung="Aus Stichpunkten einen sauberen Schichtbuch-Eintrag (Kategorie, Titel, Beschreibung) "
                     "formulieren; nach Freigabe als Entwurf im Schichtbuch anlegen.",
        ziel_modul="schichtbuch", ziel_name="Schichtbuch (Entwurf)", recht_erzeugen=(("schichtbuch", "anlegen"),),
        recht_freigeben=("schichtbuch", "anlegen"),
        felder=[Feld("kategorie", "Kategorie", auswahl=tuple(SB_KATEGORIE_AUSWAHL), standard="INFO"),
                Feld("titel", "Titel", 150), Feld("text", "Beschreibung", pflicht=False)],
        aufgabe="Formuliere aus den Stichpunkten einen sachlichen Schichtbuch-Eintrag auf Deutsch. Felder: kategorie "
                "(genau einer der Codes STOERUNG, MATERIAL, QUALITAET, AUFGABE, INFO), titel (höchstens 150 "
                "Zeichen), text (Beschreibung: Was, wo, Auswirkung, nächster Schritt). Keine Schuldzuweisungen an "
                "Personen.",
        kategorien=lambda v: [K.PRODUKTION], kontext=_kein_kontext, auswirkungen=_sb_auswirkungen,
        ausfuehren=_sb_ausfuehren, fehler=basis + _fehlerklassen("apps.schichtbuch.models.SchichtbuchFehler")))
    registrieren(Aktionsart(
        code=ART.AENDERUNGSANTRAG, name="Änderungsantrag (ECO)", icon="bi-diagram-3",
        beschreibung="Aus einem Anlass (z. B. Reklamation, Kostensenkung) einen Änderungsantrag mit Titel, Grund, "
                     "Priorität und Beschreibung vorbereiten; nach Freigabe als Entwurf im Änderungswesen anlegen.",
        ziel_modul="aenderungswesen", ziel_name="Änderungswesen (Antrag im Entwurf)",
        recht_erzeugen=(("aenderungswesen", "lesen"), ("stammdaten", "lesen")),
        recht_freigeben=("aenderungswesen", "anlegen"),
        felder=[Feld("titel", "Titel", 200), Feld("grund", "Änderungsgrund", auswahl=tuple(GRUND_AUSWAHL),
                                                  standard="SONSTIG"),
                Feld("prioritaet", "Priorität", auswahl=tuple(PRIORITAET_AUSWAHL), standard="NORMAL"),
                Feld("beschreibung", "Beschreibung")],
        aufgabe="Bereite einen Änderungsantrag (Engineering Change) auf Deutsch vor. Felder: titel (höchstens 200 "
                "Zeichen), grund (genau einer der Codes KONSTRUKTION, KUNDE, LIEFERANT, QUALITAET, KOSTEN, "
                "FERTIGUNG, NORM, SONSTIG), prioritaet (NIEDRIG, NORMAL, HOCH oder SOFORT), beschreibung (Ist-"
                "Zustand, gewünschte Änderung, betroffene Positionen der Stückliste, offene Fragen). Schlage keine "
                "Freigabe und keine Termine vor.",
        kategorien=lambda v: [K.ARTIKEL], kontext=_eco_kontext, auswirkungen=_eco_auswirkungen,
        ausfuehren=_eco_ausfuehren, fehler=basis + _fehlerklassen("apps.aenderungswesen.models.ECOFehler",
                                                                   "apps.stammdaten.models.StuecklistenFehler")))


# ------------------------------------------------------------------ Workflow-Anbindung (BPM)

PROZESS_CODE = "ki_aktionen.vorschlag"


def workflow_registrieren():
    """Optionaler Freigabe-Workflow: Legt die Administration im Workflow-Modul eine aktive Definition für den
    Prozess „KI-Vorschlag" an, läuft jede Freigabe über die dort definierten Schritte (Vier-Augen-Prinzip, Gruppen,
    Fristen); nach der Genehmigung führt das Workflow-Modul den Vorschlag mit den Rechten der genehmigenden Person
    aus. Ohne Definition gilt die direkte Freigabe in diesem Modul."""
    from apps.workflows import prozesse as P

    def startbar(v):
        if v.status != KiVorschlag.Status.ZUR_FREIGABE:
            return "Nur eingereichte KI-Vorschläge können zur Freigabe angefordert werden."
        return None

    def ausfuehren(v, benutzer):
        from . import dienste

        return dienste.freigeben(v, benutzer, ueber_workflow=True)

    P.registrieren(P.Prozess(
        code=PROZESS_CODE, name="KI-Vorschlag freigeben", modell="ki_aktionen.KiVorschlag", modul="ki_aktionen",
        recht_start="anlegen", url_name="ki_aktionen:detail",
        aktion_text="KI-Vorschlag freigeben und über den Fachservice ausführen",
        betrag=lambda v: 0, startbar=startbar, ausfuehren=ausfuehren, fehler=(KiAktionFehler,),
        text=lambda v: f"{v.nummer} – {v.titel}"))


standard_registrieren()
