"""Quellen der Benachrichtigungszentrale (P6 D3).

Jede Quelle liest Handlungsbedarf **live aus ihrem Fachmodul** und liefert für einen Benutzer eine Liste von
``Hinweis``-Objekten. Es gibt keine eigene Datenhaltung der Vorgänge: Ist ein Vorgang im Fachmodul erledigt, meldet
die Quelle ihn nicht mehr und der Abgleich kennzeichnet die Benachrichtigung als erledigt.

Berechtigung
============
Eine Quelle wird für einen Benutzer nur ausgewertet, wenn er das Recht ``recht`` im Quellmodul ``modul`` hat.
Quellen ohne Modul (Freigaben, eigene Qualifikationen) sind persönlich: sie liefern ausschließlich Vorgänge, für die
der Benutzer selbst zuständig ist (Genehmiger inkl. Vertretung/Eskalation bzw. eigener Mitarbeiterdatensatz).

Teure Berechnungen, die für alle Benutzer gleich sind (z. B. Fehlteile aller Fertigungsaufträge), werden je
Abgleichlauf nur einmal ausgeführt (``Lauf.einmal``).

Neue Quelle: Funktion ``f(lauf, benutzer) -> list[Hinweis]`` mit ``@quelle(...)`` registrieren.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Optional

from django.db.models import F, Q
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from apps.core.permissions import hat_recht

# Kategorien in der Oberfläche (Filter)
KATEGORIEN = {
    "fehlteile": ("Fehlteile & Material", "bi-box-seam"),
    "freigaben": ("Freigaben", "bi-check2-square"),
    "wartung": ("Wartung & Instandhaltung", "bi-wrench-adjustable"),
    "qualifikationen": ("Qualifikationen", "bi-mortarboard"),
    "fristen": ("Vertragsfristen", "bi-calendar-event"),
    "schichtbuch": ("Schichtbuch", "bi-journal-text"),
}

FEHLTEIL_VORLAUF_TAGE = 14   # Fertigungsaufträge mit Endtermin in den nächsten 14 Tagen (oder ohne Termin)
WARTUNG_VORLAUF_TAGE = 7     # Wartungsaufträge fällig in den nächsten 7 Tagen (zugewiesene immer)
MAX_FA_FEHLTEILE = 100       # höchstens so viele Fertigungsaufträge je Lauf auf Fehlteile prüfen


@dataclass
class Hinweis:
    schluessel: str
    titel: str
    text: str = ""
    url: str = ""
    stufe: str = "info"
    zustaendig_id: Optional[int] = None
    zustaendig_text: str = ""
    faellig_am: Optional[date] = None
    persoenlich: bool = False      # immer dem Benutzer zugewiesen (Freigaben, eigene Qualifikationen, Schichtbuch)


@dataclass
class Quelle:
    code: str
    titel: str
    kategorie: str
    ermitteln: Callable
    modul: str = ""
    recht: str = "lesen"
    beschreibung: str = ""

    def erlaubt(self, benutzer):
        return not self.modul or hat_recht(benutzer, self.modul, self.recht)

    @property
    def kategorie_text(self):
        return KATEGORIEN.get(self.kategorie, (self.kategorie, ""))[0]


@dataclass
class Lauf:
    """Gemeinsamer Kontext eines Abgleichlaufs (Stichtag, Zwischenergebnisse für alle Benutzer)."""
    heute: date = field(default_factory=timezone.localdate)
    _cache: dict = field(default_factory=dict)

    def einmal(self, schluessel, berechnen):
        if schluessel not in self._cache:
            self._cache[schluessel] = berechnen()
        return self._cache[schluessel]


QUELLEN = {}


def quelle(code, titel, kategorie, modul="", recht="lesen", beschreibung=""):
    def deco(fn):
        QUELLEN[code] = Quelle(code=code, titel=titel, kategorie=kategorie, ermitteln=fn, modul=modul, recht=recht,
                               beschreibung=beschreibung)
        return fn

    return deco


def _url(name, *args, query=""):
    try:
        return reverse(name, args=args) + (f"?{query}" if query else "")
    except NoReverseMatch:
        return ""


def name(benutzer):
    if benutzer is None:
        return ""
    return benutzer.get_full_name() or benutzer.username


def _datum(wert):
    return f"{wert:%d.%m.%Y}" if wert else "–"


def _zahl(wert):
    return f"{wert:f}".rstrip("0").rstrip(".") if wert is not None else "–"


def _zugewiesen(obj_benutzer, leer="nicht zugewiesen"):
    return (obj_benutzer.pk if obj_benutzer else None), (name(obj_benutzer) or leer)


# ------------------------------------------------------------------ Freigaben (Workflows)

@quelle("freigaben", "Freigaben", "freigaben",
        beschreibung="Freigabestufen (Bestellungen, Eingangsrechnungen, Investitionen …), die auf Ihre Entscheidung "
                     "warten – direkt, als Vertretung oder nach Eskalation (wie „Meine Freigaben“).")
def freigaben(lauf, benutzer):
    from apps.workflows import services
    from apps.workflows.models import Genehmigerart

    jetzt = timezone.now()
    ergebnis = []
    for s in services.meine_aufgaben(benutzer)[:200]:
        if s.art == Genehmigerart.BENUTZER and s.benutzer_id:
            wer = name(s.benutzer) if s.benutzer_id != benutzer.pk else "Sie"
        elif s.art == Genehmigerart.GRUPPE and s.gruppe_id:
            wer = f"Gruppe {s.gruppe.name}"
        else:
            wer = f"Freigaberecht {s.modul}" if s.modul else "Genehmiger"
        if s.eskaliert_am:
            wer += " · eskaliert"
        ueberfaellig = bool(s.faellig_am and s.faellig_am < jetzt)
        ergebnis.append(Hinweis(
            schluessel=f"freigabe:{s.pk}", titel=f"Freigabe {s.instanz.nummer}: {s.name}",
            text=f"{s.instanz.prozess_text} – {s.instanz.objekt_text}"[:500],
            url=_url("workflows:vorgang", s.instanz_id), stufe="danger" if ueberfaellig or s.eskaliert_am else "warning",
            zustaendig_id=benutzer.pk, zustaendig_text=wer,
            faellig_am=timezone.localdate(s.faellig_am) if s.faellig_am else None, persoenlich=True))
    return ergebnis


# ------------------------------------------------------------------ Fehlteile

def _fehlteile_auftraege(lauf):
    from apps.produktion import services
    from apps.produktion.models import Fertigungsauftrag

    auftraege = (Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI)
                 .filter(Q(termin__isnull=True) | Q(termin__lte=lauf.heute + timedelta(days=FEHLTEIL_VORLAUF_TAGE)))
                 .select_related("artikel", "erstellt_von").prefetch_related("materialien")
                 .order_by(F("termin").asc(nulls_last=True), "nummer")[:MAX_FA_FEHLTEILE])
    ergebnis = []
    for fa in auftraege:
        zeilen = services.fehlteile(fa, nur_fehlend=True)
        if not zeilen:
            continue
        erste = zeilen[0]
        mehr = f" und {len(zeilen) - 1} weitere" if len(zeilen) > 1 else ""
        dringend = fa.termin is not None and fa.termin <= lauf.heute + timedelta(days=2)
        zid, ztext = _zugewiesen(fa.erstellt_von, "Fertigungssteuerung")
        ergebnis.append(Hinweis(
            schluessel=f"fehlteil_fa:{fa.pk}", titel=f"Fehlteile {fa.nummer} ({fa.artikel.artikelnummer})",
            text=(f"Es fehlt {erste['artikel'].artikelnummer} {erste['artikel'].bezeichnung} "
                  f"(Fehlmenge {_zahl(erste['fehlmenge'])}){mehr} – Endtermin {_datum(fa.termin)}")[:500],
            url=_url("produktion:detail", fa.pk), stufe="danger" if dringend else "warning",
            zustaendig_id=zid, zustaendig_text=f"Auftrag angelegt von {ztext}" if zid else ztext,
            faellig_am=fa.termin))
    return ergebnis


@quelle("fehlteile_auftraege", "Fehlteile in Fertigungsaufträgen", "fehlteile", modul="produktion",
        beschreibung=f"Freigegebene Fertigungsaufträge mit Endtermin in den nächsten {FEHLTEIL_VORLAUF_TAGE} Tagen, "
                     "deren Material nicht durch frei verfügbaren Lagerbestand gedeckt ist.")
def fehlteile_auftraege(lauf, benutzer):
    return lauf.einmal("fehlteile_auftraege", lambda: _fehlteile_auftraege(lauf))


def _fehlbestand_bereitstellung(lauf):
    from apps.materialbereitstellung.services import fehlteiluebersicht

    ergebnis = []
    for g in fehlteiluebersicht():
        if not g["fehlbestand"]:
            continue
        liste = g["liste"]
        n = sum(1 for z in g["zeilen"] if z["fehlbestand"] > 0)
        zid, ztext = _zugewiesen(liste.erstellt_von, "Lager / Bereitstellung")
        ergebnis.append(Hinweis(
            schluessel=f"fehlteil_bl:{liste.pk}", titel=f"Fehlbestand Bereitstellliste {liste.nummer}",
            text=(f"{liste.fertigungsauftrag.nummer}: {n} Position(en) ohne ausreichenden Lagerbestand – Bedarf "
                  f"{_datum(liste.bedarfstermin)}"),
            url=_url("materialbereitstellung:liste", liste.pk),
            stufe="danger" if liste.bedarfstermin and liste.bedarfstermin <= lauf.heute else "warning",
            zustaendig_id=zid, zustaendig_text=f"Liste angelegt von {ztext}" if zid else ztext,
            faellig_am=liste.bedarfstermin))
    return ergebnis


@quelle("fehlteile_bereitstellung", "Fehlbestand in Bereitstelllisten", "fehlteile", modul="materialbereitstellung",
        beschreibung="Aktive Bereitstelllisten, deren offene Positionen nicht aus dem freien Lagerbestand gedeckt "
                     "werden können (echter Fehlbestand).")
def fehlteile_bereitstellung(lauf, benutzer):
    return lauf.einmal("fehlteile_bereitstellung", lambda: _fehlbestand_bereitstellung(lauf))


def _mindestbestand(lauf):
    from apps.lager.services import unterschreitungen

    ergebnis = []
    for u in unterschreitungen():
        if not u["kritisch"]:
            continue
        a, ld = u["artikel"], u["lagerdaten"]
        einheit = getattr(a.einheit, "code", "") or ""
        ergebnis.append(Hinweis(
            schluessel=f"mindestbestand:{a.pk}", titel=f"Unter Mindestbestand: {a.artikelnummer}",
            text=f"{a.bezeichnung}: frei {_zahl(u['frei'])} {einheit}, Mindestbestand {_zahl(ld.mindestbestand)}"[:500],
            url=_url("lager:artikel", a.pk), stufe="warning", zustaendig_text="Lager / Einkauf"))
    return ergebnis


@quelle("mindestbestand", "Unterschreitung Mindestbestand", "fehlteile", modul="lager",
        beschreibung="Artikel, deren frei verfügbarer Bestand unter dem Mindestbestand liegt (drohende Fehlteile).")
def mindestbestand(lauf, benutzer):
    return lauf.einmal("mindestbestand", lambda: _mindestbestand(lauf))


# ------------------------------------------------------------------ Instandhaltung, Werkzeuge, Prüfmittel

def _wartungsauftraege(lauf):
    from apps.instandhaltung.models import Prioritaet, Wartungsauftrag

    grenze = lauf.heute + timedelta(days=WARTUNG_VORLAUF_TAGE)
    qs = (Wartungsauftrag.objects.filter(status__in=Wartungsauftrag.OFFENE_STATI)
          .filter(Q(faellig_am__lte=grenze) | Q(zustaendig__isnull=False) | Q(prioritaet=Prioritaet.STILLSTAND))
          .select_related("zustaendig", "arbeitsplatz", "anlage", "werkzeug").order_by("faellig_am", "nummer"))
    ergebnis = []
    for wa in qs:
        if (wa.faellig_am and wa.faellig_am < lauf.heute) or wa.prioritaet == Prioritaet.STILLSTAND:
            stufe = "danger"
        elif wa.faellig_am and wa.faellig_am <= grenze:
            stufe = "warning"
        else:
            stufe = "info"
        zid, ztext = _zugewiesen(wa.zustaendig)
        h = Hinweis(schluessel=f"wartung:{wa.pk}", titel=f"Wartungsauftrag {wa.nummer}: {wa.titel}"[:200],
                    text=f"{wa.objekt_text} – {wa.get_status_display()}, fällig {_datum(wa.faellig_am)}"[:500],
                    url=_url("instandhaltung:auftrag_detail", wa.pk), stufe=stufe, zustaendig_id=zid,
                    zustaendig_text=ztext, faellig_am=wa.faellig_am)
        ergebnis.append((h, bool(wa.faellig_am and wa.faellig_am <= grenze) or stufe == "danger"))
    return ergebnis


@quelle("wartung", "Wartungsaufträge", "wartung", modul="instandhaltung",
        beschreibung=f"Offene Wartungsaufträge, die überfällig oder in den nächsten {WARTUNG_VORLAUF_TAGE} Tagen "
                     "fällig sind; Ihnen zugewiesene Aufträge immer.")
def wartung(lauf, benutzer):
    return [h for h, faellig in lauf.einmal("wartung", lambda: _wartungsauftraege(lauf))
            if faellig or h.zustaendig_id == benutzer.pk]


def _stoerungen(lauf):
    from apps.instandhaltung.models import Prioritaet, Stoermeldung

    ergebnis = []
    for s in (Stoermeldung.objects.filter(status=Stoermeldung.Status.NEU)
              .select_related("gemeldet_von", "arbeitsplatz", "anlage", "werkzeug").order_by("-gemeldet_am")[:200]):
        dringend = s.stillstand or s.prioritaet in (Prioritaet.HOCH, Prioritaet.STILLSTAND)
        von = name(s.gemeldet_von)
        ergebnis.append(Hinweis(
            schluessel=f"stoerung:{s.pk}", titel=f"Störmeldung {s.nummer}" + (" – Maschine steht" if s.stillstand else ""),
            text=f"{s.objekt_text}: {s.beschreibung}"[:500], url=_url("instandhaltung:stoermeldungen"),
            stufe="danger" if dringend else "warning",
            zustaendig_text="noch nicht übernommen" + (f" (gemeldet von {von})" if von else ""),
            faellig_am=timezone.localdate(s.gemeldet_am)))
    return ergebnis


@quelle("stoerungen", "Neue Störmeldungen", "wartung", modul="instandhaltung", recht="aendern",
        beschreibung="Störmeldungen, die noch niemand übernommen hat (für Benutzer, die Störmeldungen bearbeiten "
                     "dürfen).")
def stoerungen(lauf, benutzer):
    return lauf.einmal("stoerungen", lambda: _stoerungen(lauf))


def _werkzeuge(lauf):
    from apps.werkzeuge.models import Werkzeug
    from apps.werkzeuge.services import wartungsinfo

    werkzeuge = list(Werkzeug.objects.filter(status=Werkzeug.Status.AKTIV).order_by("nummer"))
    info = wartungsinfo(werkzeuge, heute=lauf.heute)
    ergebnis = []
    for w in werkzeuge:
        i = info[w.pk]
        if not (i.frist_ueberschritten or i.standmenge_erreicht or i.frist_bald):
            continue
        texte = [t for t in i.hinweise if "offene" not in t]
        ergebnis.append(Hinweis(
            schluessel=f"werkzeug:{w.pk}", titel=f"Werkzeug {w.nummer}: {w.bezeichnung}"[:200],
            text=(", ".join(texte) + (f" – nächste Frist {_datum(i.naechste_frist)}" if i.naechste_frist else ""))[:500],
            url=_url("werkzeuge:detail", w.pk), stufe="danger" if i.ampel == "rot" else "warning",
            zustaendig_text="Instandhaltung (Wartungsplan)", faellig_am=i.naechste_frist))
    return ergebnis


@quelle("werkzeuge", "Werkzeuge: Prüffrist und Standzeit", "wartung", modul="werkzeuge",
        beschreibung="Aktive Werkzeuge und Vorrichtungen mit überschrittener oder bald fälliger Prüf-/Wartungsfrist "
                     "bzw. erreichter Standmenge (aus der Instandhaltung gelesen).")
def werkzeuge(lauf, benutzer):
    return lauf.einmal("werkzeuge", lambda: _werkzeuge(lauf))


def _pruefmittel(lauf):
    from apps.pruefmittel.models import Pruefmittel

    qs = (Pruefmittel.objects.filter(status__in=[Pruefmittel.Status.AKTIV, Pruefmittel.Status.GESPERRT])
          .filter(Q(naechste_faelligkeit__isnull=True) | Q(naechste_faelligkeit__lte=lauf.heute + timedelta(days=366))
                  | Q(status=Pruefmittel.Status.GESPERRT))
          .select_related("verantwortlich").order_by("naechste_faelligkeit", "nummer"))
    ergebnis = []
    for p in qs:
        ampel = p.ampel(lauf.heute)
        if ampel not in ("ueberfaellig", "bald", "gesperrt"):
            continue
        text = {"ueberfaellig": f"Kalibrierung überfällig (fällig {_datum(p.naechste_faelligkeit)})",
                "bald": f"Kalibrierung fällig am {_datum(p.naechste_faelligkeit)}",
                "gesperrt": f"Gesperrt{': ' + p.sperrgrund if p.sperrgrund else ''}"}[ampel]
        zid, ztext = _zugewiesen(p.verantwortlich)
        ergebnis.append(Hinweis(
            schluessel=f"pruefmittel:{p.pk}", titel=f"Prüfmittel {p.nummer}: {p.bezeichnung}"[:200], text=text[:500],
            url=_url("pruefmittel:detail", p.pk), stufe="warning" if ampel == "bald" else "danger",
            zustaendig_id=zid, zustaendig_text=ztext, faellig_am=p.naechste_faelligkeit))
    return ergebnis


@quelle("pruefmittel", "Prüfmittel: Kalibrierung", "wartung", modul="pruefmittel",
        beschreibung="Prüfmittel mit überfälliger oder bald fälliger Kalibrierung sowie gesperrte Prüfmittel.")
def pruefmittel(lauf, benutzer):
    return lauf.einmal("pruefmittel", lambda: _pruefmittel(lauf))


# ------------------------------------------------------------------ Qualifikationen (personenbezogen)

def _qualifikationsfristen(lauf):
    from apps.qualifikationen import services
    from apps.qualifikationen.services import ABGELAUFEN

    ergebnis = []
    for e in services.fristen(stichtag=lauf.heute):
        ma, q = e["ma"], e["qualifikation"]
        abgelaufen = e["code"] == ABGELAUFEN
        text = (f"abgelaufen seit {_datum(e['bis'] + timedelta(days=1))}" if abgelaufen
                else f"läuft am {_datum(e['bis'])} ab")
        if e.get("geplant"):
            text += " – Schulung geplant"
        ergebnis.append((ma, q, abgelaufen, text, e["bis"]))
    return ergebnis


@quelle("qualifikationen", "Qualifikationen: Fristen", "qualifikationen", modul="qualifikationen",
        beschreibung="Ablaufende und abgelaufene Qualifikationsnachweise aktiver Mitarbeitender (Vorlauf je "
                     "Qualifikation). Nur mit Recht „Qualifikationen“ – personenbezogene Daten.")
def qualifikationen(lauf, benutzer):
    return [Hinweis(schluessel=f"qualifikation:{ma.pk}:{q.pk}", titel=f"{q.bezeichnung}: {ma.vorname} {ma.nachname}"[:200],
                    text=text, url=_url("qualifikationen:mitarbeiter", ma.pk),
                    stufe="danger" if abgelaufen else "warning", zustaendig_text="Personal / Vorgesetzte",
                    zustaendig_id=benutzer.pk if ma.benutzer_id == benutzer.pk else None, faellig_am=bis)
            for ma, q, abgelaufen, text, bis in lauf.einmal("qualifikationen", lambda: _qualifikationsfristen(lauf))]


@quelle("qualifikationen_eigen", "Meine Qualifikationen", "qualifikationen",
        beschreibung="Eigene ablaufende oder abgelaufene Nachweise (nur, wenn Ihr Benutzer mit einem Mitarbeiter "
                     "verknüpft ist) – ohne Modulrecht, wie „Meine Qualifikationen“.")
def qualifikationen_eigen(lauf, benutzer):
    return [Hinweis(schluessel=f"qualifikation_eigen:{q.pk}", titel=f"Meine Qualifikation: {q.bezeichnung}"[:200],
                    text=text, url=_url("qualifikationen:meine"), stufe="danger" if abgelaufen else "warning",
                    zustaendig_id=benutzer.pk, zustaendig_text="Sie", faellig_am=bis, persoenlich=True)
            for ma, q, abgelaufen, text, bis in lauf.einmal("qualifikationen", lambda: _qualifikationsfristen(lauf))
            if ma.benutzer_id == benutzer.pk]


# ------------------------------------------------------------------ Verträge

def _vertragsfristen(lauf):
    from apps.vertraege.models import Vertrag, Vertragsfrist

    laufend = [Vertrag.Status.ENTWURF, Vertrag.Status.AKTIV, Vertrag.Status.GEKUENDIGT]
    ergebnis = []
    for f in (Vertragsfrist.objects.filter(erledigt=False, erinnern_ab__lte=lauf.heute, vertrag__status__in=laufend)
              .select_related("vertrag", "vertrag__verantwortlich").order_by("datum", "pk")):
        v = f.vertrag
        zid, ztext = _zugewiesen(v.verantwortlich)
        ergebnis.append(Hinweis(
            schluessel=f"vertragsfrist:{f.pk}", titel=f"Vertragsfrist {v.nummer}: {f.bezeichnung}"[:200],
            text=f"{v.titel} – {f.get_art_display()} am {_datum(f.datum)}"[:500], url=_url("vertraege:detail", v.pk),
            stufe="danger" if f.datum < lauf.heute else "warning", zustaendig_id=zid, zustaendig_text=ztext,
            faellig_am=f.datum))
    return ergebnis


@quelle("vertraege", "Vertragsfristen", "fristen", modul="vertraege",
        beschreibung="Offene Kündigungs-, Verlängerungs- und Wiedervorlagefristen im Erinnerungszeitraum bzw. "
                     "überfällig.")
def vertraege(lauf, benutzer):
    return lauf.einmal("vertraege", lambda: _vertragsfristen(lauf))


# ------------------------------------------------------------------ Schichtbuch

@quelle("schichtbuch", "Schichtbuch: mir zugewiesen", "schichtbuch", modul="schichtbuch",
        beschreibung="Freigegebene Schichtbuch-Einträge, für die Sie zuständig sind und die noch nicht erledigt sind.")
def schichtbuch(lauf, benutzer):
    from apps.schichtbuch.models import Eintrag

    ergebnis = []
    for e in (Eintrag.objects.filter(verantwortlich=benutzer, aktuelle_version__isnull=False)
              .exclude(status=Eintrag.Status.ERLEDIGT).select_related("aktuelle_version").order_by("-pk")[:200]):
        v = e.aktuelle_version
        ergebnis.append(Hinweis(
            schluessel=f"schichtbuch:{e.pk}", titel=f"Schichtbuch {e.nummer}: {v.titel}"[:200],
            text=f"{v.get_kategorie_display()} vom {_datum(v.datum)} – {e.get_status_display()}",
            url=_url("schichtbuch:eintrag", e.pk), stufe="warning" if e.status == Eintrag.Status.OFFEN else "info",
            zustaendig_id=benutzer.pk, zustaendig_text="Sie", faellig_am=v.datum, persoenlich=True))
    return ergebnis
