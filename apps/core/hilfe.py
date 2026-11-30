"""Kontextuelle Hilfe (Feature 16): Hilfeartikel als Markdown-Dateien im Repository (Ordner ``hilfe/``).

Aufbau einer Datei ``hilfe/<slug>.md``::

    ---
    titel: Bestellungen
    modul: einkauf                # leer = für alle angemeldeten Benutzer; mehrere: "fibu, fibu_bank"
    seiten: einkauf:*, belege:neu # URL-Namen (Namespace:Name), * als Platzhalter → Hilfe-Panel dieser Seiten
    stichworte: Lieferant, Bestellvorschlag
    reihenfolge: 20
    ---
    Markdown-Text …

Die Artikel werden einmal je Prozess eingelesen und als HTML vorgehalten (keine Datenbankabfragen; im
Entwicklungsmodus werden geänderte Dateien automatisch neu geladen). Sichtbar ist ein Artikel nur, wenn der
Benutzer mindestens auf eines seiner Module Leserecht hat (inaktive Module sind für alle unsichtbar).
"""
import fnmatch
import logging
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

from . import markdown_lite
from .permissions import rechte_fuer

logger = logging.getLogger("erp.hilfe")

STANDARD_SLUG = "start"


@dataclass
class Artikel:
    slug: str
    titel: str
    module: tuple = ()
    seiten: tuple = ()
    stichworte: tuple = ()
    reihenfolge: int = 100
    text: str = ""
    html: str = ""
    html_panel: str = ""
    klartext: str = ""
    bereich: str = "Allgemein"
    datei: str = ""
    abschnitte: list = field(default_factory=list)

    @property
    def kurz(self):
        """Erster Satz/Anfang als Vorschau."""
        t = self.klartext
        return t if len(t) <= 180 else t[:177].rsplit(" ", 1)[0] + " …"

    def erlaubt(self, user):
        if not self.module:
            return bool(user and user.is_authenticated)
        rechte = rechte_fuer(user)
        return any("lesen" in rechte.get(m, set()) for m in self.module)


def hilfe_ordner():
    return Path(getattr(settings, "ERP_HILFE_PFAD", Path(settings.BASE_DIR) / "hilfe"))


def _liste(wert):
    return tuple(t.strip() for t in wert.split(",") if t.strip())


def datei_lesen(pfad):
    """Eine Hilfedatei einlesen → ``Artikel`` (Kopfbereich zwischen ``---``-Zeilen)."""
    roh = pfad.read_text(encoding="utf-8")
    kopf, text = {}, roh
    if roh.startswith("---"):
        _, kopfteil, text = roh.split("---", 2)
        for zeile in kopfteil.strip().splitlines():
            schluessel, _, wert = zeile.partition(":")
            kopf[schluessel.strip().lower()] = wert.split(" #")[0].strip()
    text = text.strip()
    a = Artikel(
        slug=pfad.stem, titel=kopf.get("titel") or pfad.stem, module=_liste(kopf.get("modul", "")),
        seiten=_liste(kopf.get("seiten", "")), stichworte=_liste(kopf.get("stichworte", "")),
        reihenfolge=int(kopf.get("reihenfolge") or 100), text=text, bereich=kopf.get("bereich") or "Allgemein",
        datei=pfad.name)
    a.html = markdown_lite.umwandeln(text)
    a.html_panel = markdown_lite.umwandeln(text, ueberschrift_versatz=1)
    a.klartext = markdown_lite.nur_text(text)
    a.abschnitte = [z.lstrip("#").strip() for z in text.splitlines() if z.startswith("## ")]
    return a


_SPEICHER = {"stand": None, "artikel": {}}


def _stand(ordner):
    try:
        return tuple(sorted((p.name, p.stat().st_mtime) for p in ordner.glob("*.md")))
    except OSError:
        return ()


def alle():
    """Alle Artikel {slug: Artikel}, sortiert nach Bereich/Reihenfolge/Titel."""
    ordner = hilfe_ordner()
    if _SPEICHER["stand"] is None or settings.DEBUG:
        stand = _stand(ordner)
        if stand != _SPEICHER["stand"]:
            artikel = {}
            for pfad in sorted(ordner.glob("*.md")):
                try:
                    a = datei_lesen(pfad)
                except Exception:  # eine fehlerhafte Datei darf die Hilfe nicht lahmlegen
                    logger.exception("Hilfedatei %s konnte nicht gelesen werden", pfad)
                    continue
                artikel[a.slug] = a
            _SPEICHER.update(stand=stand, artikel=dict(sorted(
                artikel.items(), key=lambda kv: (kv[1].reihenfolge, kv[1].titel))))
    return _SPEICHER["artikel"]


def neu_laden():
    _SPEICHER["stand"] = None


def holen(slug):
    return alle().get(slug)


def sichtbare(user):
    return [a for a in alle().values() if a.erlaubt(user)]


def _treffer_guete(muster, seite):
    """Je genauer das Muster, desto besser: exakt > Teil-Platzhalter > Namespace:* > *."""
    if muster == seite:
        return 1000
    if fnmatch.fnmatchcase(seite, muster):
        return len(muster.replace("*", ""))
    return -1


def fuer_seite(user, seite):
    """Passender, berechtigter Artikel für eine Seite (``namespace:url_name``); sonst der Startartikel."""
    bester, guete = None, -1
    if seite:
        for a in alle().values():
            for muster in a.seiten:
                g = _treffer_guete(muster, seite)
                if g > guete and a.erlaubt(user):
                    bester, guete = a, g
    if bester is None:
        start = holen(STANDARD_SLUG)
        bester = start if start and start.erlaubt(user) else None
    return bester


def suchen(user, begriff):
    """Volltextsuche über Titel, Stichworte und Text der berechtigten Artikel → Liste ``(Artikel, Ausschnitt)``."""
    woerter = [w for w in (begriff or "").lower().split() if w]
    if not woerter:
        return [(a, a.kurz) for a in sichtbare(user)]
    ergebnis = []
    for a in sichtbare(user):
        titel, stich, text = a.titel.lower(), " ".join(a.stichworte).lower(), a.klartext.lower()
        if not all(w in titel or w in stich or w in text for w in woerter):
            continue
        punkte = sum(10 * (w in titel) + 5 * (w in stich) + text.count(w) for w in woerter)
        pos = text.find(woerter[0])
        if pos > 60:
            ausschnitt = "… " + a.klartext[pos - 50: pos + 130].split(" ", 1)[-1] + " …"
        else:
            ausschnitt = a.kurz
        ergebnis.append((punkte, a, ausschnitt))
    ergebnis.sort(key=lambda t: (-t[0], t[1].reihenfolge, t[1].titel))
    return [(a, aus) for _, a, aus in ergebnis]


def seiten_name(request):
    """``namespace:url_name`` der aktuellen Anfrage (für das Hilfe-Panel)."""
    rm = getattr(request, "resolver_match", None)
    return rm.view_name if rm else ""
