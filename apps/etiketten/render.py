"""Rendering von Etiketten: Inhaltsprüfung, Variablenersetzung, SVG (je Etikett), PDF (Rolle/Bogen) und ZPL.

Koordinaten im Vorlagen-JSON in mm (Ursprung links oben), Schriftgrößen in pt. Schema (Version 1)::

    {"schema": 1, "elemente": [
        {"id": "e1", "typ": "text", "x": 3, "y": 3, "b": 94, "h": 7, "text": "{bezeichnung}", "groesse": 12,
         "fett": true, "ausrichtung": "links|mitte|rechts", "drehung": 0|90|180|270},
        {"typ": "barcode", ..., "symbologie": "code128|ean13|code39|datamatrix|qr", "wert": "{artikelnummer}",
         "klartext": true},
        {"typ": "linie", ..., "staerke": 0.3},            # von (x, y) nach (x + b, y + h)
        {"typ": "rahmen", ..., "staerke": 0.3, "radius": 0},
        {"typ": "bild", ..., "src": "data:image/png;base64,…"}]}
"""
import base64
import math
import re
from xml.sax.saxutils import escape, quoteattr

from django.conf import settings

from . import barcodes
from .models import SCHEMA_VERSION, EtikettenFehler

TYPEN = ("text", "barcode", "linie", "rahmen", "bild")
AUSRICHTUNG = ("links", "mitte", "rechts")
DREHUNG = (0, 90, 180, 270)
MAX_ELEMENTE = 150
MAX_BILD_BYTES = 256 * 1024
BILD_RE = re.compile(r"^data:image/(png|jpeg|gif|svg\+xml);base64,[A-Za-z0-9+/=\s]+$")
VARIABLE_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
PT_MM = 25.4 / 72
SCHRIFT = "DejaVu Sans"


# ------------------------------------------------------------------ Inhalt prüfen

def _zahl(e, feld, standard=None, mini=0.0, maxi=1000.0):
    wert = e.get(feld, standard)
    try:
        wert = float(wert)
    except (TypeError, ValueError):
        raise EtikettenFehler(f"Element {e.get('id', '?')}: „{feld}“ muss eine Zahl sein.") from None
    if math.isnan(wert) or not mini <= wert <= maxi:
        raise EtikettenFehler(f"Element {e.get('id', '?')}: „{feld}“ muss zwischen {mini:g} und {maxi:g} liegen.")
    return round(wert, 2)


def inhalt_pruefen(inhalt):
    """Validiert und normalisiert den Vorlageninhalt (unbekannte Felder entfallen) → neues Dict."""
    if not isinstance(inhalt, dict):
        raise EtikettenFehler("Der Vorlageninhalt muss ein JSON-Objekt sein.")
    schema = inhalt.get("schema", SCHEMA_VERSION)
    if schema != SCHEMA_VERSION:
        raise EtikettenFehler(f"Schema-Version {schema} wird nicht unterstützt (erwartet {SCHEMA_VERSION}).")
    elemente = inhalt.get("elemente", [])
    if not isinstance(elemente, list):
        raise EtikettenFehler("„elemente“ muss eine Liste sein.")
    if len(elemente) > MAX_ELEMENTE:
        raise EtikettenFehler(f"Höchstens {MAX_ELEMENTE} Elemente je Vorlage.")
    neu, ids = [], set()
    for nr, e in enumerate(elemente, 1):
        if not isinstance(e, dict):
            raise EtikettenFehler(f"Element {nr} ist kein Objekt.")
        typ = e.get("typ")
        if typ not in TYPEN:
            raise EtikettenFehler(f"Element {nr}: unbekannter Typ „{typ}“.")
        eid = str(e.get("id") or f"e{nr}")[:20]
        while eid in ids:
            eid = f"{eid}_{nr}"
        ids.add(eid)
        n = {"id": eid, "typ": typ, "x": _zahl(e, "x", 0), "y": _zahl(e, "y", 0),
             "b": _zahl(e, "b", 10), "h": _zahl(e, "h", 5 if typ != "linie" else 0)}
        if typ in ("text", "barcode", "bild"):
            if n["b"] <= 0 or n["h"] <= 0:
                raise EtikettenFehler(f"Element {eid}: Breite und Höhe müssen größer als 0 sein.")
            n["drehung"] = int(_zahl(e, "drehung", 0, 0, 270))
            if n["drehung"] not in DREHUNG:
                raise EtikettenFehler(f"Element {eid}: Drehung nur 0, 90, 180 oder 270 Grad.")
        if typ == "text":
            n["text"] = str(e.get("text", ""))[:1000]
            n["groesse"] = _zahl(e, "groesse", 9, 3, 200)
            n["fett"] = bool(e.get("fett", False))
            n["ausrichtung"] = e.get("ausrichtung") if e.get("ausrichtung") in AUSRICHTUNG else "links"
        elif typ == "barcode":
            if e.get("symbologie") not in barcodes.SYMBOLOGIEN:
                raise EtikettenFehler(f"Element {eid}: unbekannter Barcode-Typ „{e.get('symbologie')}“.")
            n["symbologie"] = e["symbologie"]
            n["wert"] = str(e.get("wert", ""))[:2000]
            n["klartext"] = bool(e.get("klartext", True))
        elif typ in ("linie", "rahmen"):
            n["staerke"] = _zahl(e, "staerke", 0.3, 0.05, 10)
            if typ == "rahmen":
                n["radius"] = _zahl(e, "radius", 0, 0, 50)
        elif typ == "bild":
            src = str(e.get("src", ""))
            if not BILD_RE.match(src):
                raise EtikettenFehler(f"Element {eid}: Bild muss als data-URI (PNG, JPEG, GIF oder SVG) vorliegen.")
            if len(src) * 3 // 4 > MAX_BILD_BYTES:
                raise EtikettenFehler(f"Element {eid}: Bild zu groß (höchstens {MAX_BILD_BYTES // 1024} KB).")
            n["src"] = src
        neu.append(n)
    return {"schema": SCHEMA_VERSION, "elemente": neu}


def variablen_im_inhalt(inhalt):
    namen = set()
    for e in inhalt.get("elemente", []):
        for feld in ("text", "wert"):
            namen.update(VARIABLE_RE.findall(str(e.get(feld, ""))))
    return namen


def ersetzen(text, daten, unbekannt=None):
    """``{variable}`` → Wert; unbekannte Variablen werden leer ersetzt und in ``unbekannt`` gesammelt."""
    def sub(m):
        name = m.group(1)
        if name in daten:
            return str(daten[name] if daten[name] is not None else "")
        if unbekannt is not None:
            unbekannt.add(name)
        return ""

    return VARIABLE_RE.sub(sub, str(text))


# ------------------------------------------------------------------ SVG

def _f(v):
    return f"{v:.3f}".rstrip("0").rstrip(".")


def _drehen(e, inner):
    if not e.get("drehung"):
        return inner
    cx, cy = e["x"] + e["b"] / 2, e["y"] + e["h"] / 2
    return f'<g transform="rotate({e["drehung"]} {_f(cx)} {_f(cy)})">{inner}</g>'


def _text_svg(e, text):
    zeilen = text.split("\n")
    groesse = e["groesse"] * PT_MM
    # Breite grob schätzen (DejaVu Sans ≈ 0,6 em je Zeichen, fett 0,65) und bei Bedarf bis 50 % verkleinern.
    breit = max((len(z) for z in zeilen), default=0) * groesse * (0.65 if e["fett"] else 0.6)
    if breit > e["b"] > 0:
        groesse = max(groesse * e["b"] / breit, groesse * 0.5)
    anker, x = {"links": ("start", e["x"]), "mitte": ("middle", e["x"] + e["b"] / 2),
                "rechts": ("end", e["x"] + e["b"])}[e["ausrichtung"]]
    gewicht = ' font-weight="bold"' if e["fett"] else ""
    teile = [f'<tspan x="{_f(x)}" y="{_f(e["y"] + groesse * (0.85 + i * 1.15))}">{escape(z)}</tspan>'
             for i, z in enumerate(zeilen)]
    return (f'<text font-family="{SCHRIFT}" font-size="{_f(groesse)}"{gewicht} text-anchor="{anker}" '
            f'fill="#000">{"".join(teile)}</text>')


def _fehler_svg(e, text):
    return (f'<g><rect x="{_f(e["x"])}" y="{_f(e["y"])}" width="{_f(e["b"])}" height="{_f(e["h"])}" fill="#fde2e1" '
            f'stroke="#d33" stroke-width="0.2"/><text x="{_f(e["x"] + 0.5)}" y="{_f(e["y"] + 2.2)}" '
            f'font-family="{SCHRIFT}" font-size="1.8" fill="#b00">{escape(text[:80])}</text></g>')


def element_svg(e, daten, streng, hinweise, unbekannt):
    typ = e["typ"]
    if typ == "text":
        return _drehen(e, _text_svg(e, ersetzen(e["text"], daten, unbekannt)))
    if typ == "barcode":
        wert = ersetzen(e["wert"], daten, unbekannt)
        try:
            return _drehen(e, barcodes.svg(e["symbologie"], wert, e["x"], e["y"], e["b"], e["h"], e["klartext"],
                                           SCHRIFT))
        except EtikettenFehler as exc:
            if streng:
                raise
            hinweise.append(str(exc))
            return _fehler_svg(e, str(exc))
    if typ == "linie":
        return (f'<line x1="{_f(e["x"])}" y1="{_f(e["y"])}" x2="{_f(e["x"] + e["b"])}" y2="{_f(e["y"] + e["h"])}" '
                f'stroke="#000" stroke-width="{_f(e["staerke"])}"/>')
    if typ == "rahmen":
        s = e["staerke"]
        return (f'<rect x="{_f(e["x"] + s / 2)}" y="{_f(e["y"] + s / 2)}" width="{_f(max(e["b"] - s, 0.1))}" '
                f'height="{_f(max(e["h"] - s, 0.1))}" rx="{_f(e.get("radius", 0))}" fill="none" stroke="#000" '
                f'stroke-width="{_f(s)}"/>')
    if typ == "bild":
        return _drehen(e, f'<image x="{_f(e["x"])}" y="{_f(e["y"])}" width="{_f(e["b"])}" height="{_f(e["h"])}" '
                          f'preserveAspectRatio="xMidYMid meet" href={quoteattr(e["src"])} '
                          f'xlink:href={quoteattr(e["src"])}/>')
    return ""


def etikett_svg(inhalt, breite, hoehe, daten, streng=False, hinweise=None, unbekannt=None, rahmen=False):
    """Ein Etikett als eigenständiges SVG (Größe in mm). ``streng`` = Barcodefehler als Ausnahme statt Platzhalter."""
    hinweise = [] if hinweise is None else hinweise
    unbekannt = set() if unbekannt is None else unbekannt
    breite, hoehe = float(breite), float(hoehe)
    teile = [element_svg(e, daten, streng, hinweise, unbekannt) for e in inhalt.get("elemente", [])]
    kontur = (f'<rect x="0.1" y="0.1" width="{_f(breite - 0.2)}" height="{_f(hoehe - 0.2)}" rx="1" fill="none" '
              f'stroke="#bbb" stroke-width="0.2"/>' if rahmen else "")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{_f(breite)}mm" height="{_f(hoehe)}mm" viewBox="0 0 {_f(breite)} {_f(hoehe)}">'
            f'<rect width="100%" height="100%" fill="#fff"/>{kontur}{"".join(teile)}</svg>')


# ------------------------------------------------------------------ PDF

def pdf(inhalt, format, datensaetze, startposition=1, streng=True):
    """PDF für Rolle (ein Etikett je Seite) oder Bogen (Raster, ab ``startposition`` = 1-basiert) → bytes."""
    from weasyprint import HTML

    seite_b, seite_h = format.seite
    b, h = float(format.breite_mm), float(format.hoehe_mm)
    je_seite = format.je_seite
    start = (startposition - 1) if format.ist_bogen else 0
    if not 0 <= start < je_seite:
        raise EtikettenFehler(f"Startposition muss zwischen 1 und {je_seite} liegen.")
    seiten, aktuell, platz = [], [], start
    for daten in datensaetze:
        svg = etikett_svg(inhalt, b, h, daten, streng=streng)
        x, y = format.position(platz)
        uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
        aktuell.append(f'<img src="{uri}" style="left:{_f(x)}mm;top:{_f(y)}mm;width:{_f(b)}mm;height:{_f(h)}mm">')
        platz += 1
        if platz >= je_seite:
            seiten.append(aktuell)
            aktuell, platz = [], 0
    if aktuell:
        seiten.append(aktuell)
    html = (f"<html><head><meta charset='utf-8'><style>@page{{size:{_f(seite_b)}mm {_f(seite_h)}mm;margin:0}}"
            f"body{{margin:0}}.s{{position:relative;width:{_f(seite_b)}mm;height:{_f(seite_h)}mm;overflow:hidden;"
            f"page-break-after:always}}.s:last-child{{page-break-after:auto}}img{{position:absolute;display:block}}"
            f"</style></head><body>"
            + "".join(f'<div class="s">{"".join(s)}</div>' for s in seiten) + "</body></html>")
    return HTML(string=html).write_pdf()


# ------------------------------------------------------------------ ZPL

def _zpl_text(text):
    """Feldinhalt für ``^FH\\``: Steuerzeichen ^ ~ \\ hexadezimal maskieren."""
    return (str(text).replace("\\", "\\5C").replace("^", "\\5E").replace("~", "\\7E")
            .replace("\r", " ").replace("\n", "\\&"))


def _ori(e):
    return {0: "N", 90: "R", 180: "I", 270: "B"}.get(e.get("drehung", 0), "N")


def zpl_element(e, daten, dots, hinweise, unbekannt):
    x, y, b, h = dots(e["x"]), dots(e["y"]), max(dots(e["b"]), 1), max(dots(e["h"]), 1)
    fo = f"^FO{x},{y}"
    typ = e["typ"]
    if typ == "text":
        text = ersetzen(e["text"], daten, unbekannt)
        hoehe = max(dots(e["groesse"] * PT_MM), 10)
        zeilen = text.count("\n") + 1
        just = {"links": "L", "mitte": "C", "rechts": "R"}[e["ausrichtung"]]
        return f"{fo}^A0{_ori(e)},{hoehe},{hoehe}^FB{b},{zeilen},0,{just},0^FH\\^FD{_zpl_text(text)}^FS"
    if typ == "barcode":
        sym = e["symbologie"]
        wert = barcodes.pruefen(sym, ersetzen(e["wert"], daten, unbekannt))
        o = _ori(e)
        kt = "Y" if e["klartext"] else "N"
        if sym in barcodes.LINEAR:
            muster, _ = barcodes.linear_muster(sym, wert)
            modul = max(1, min(10, b // max(len(muster), 1)))
            bar_h = max(h - (dots(3.2) if e["klartext"] else 0), 10)
            if sym == "code128":
                return f"{fo}^BY{modul},3,{bar_h}^BC{o},{bar_h},{kt},N,N,A^FH\\^FD{_zpl_text(wert)}^FS"
            if sym == "ean13":
                return f"{fo}^BY{modul},3,{bar_h}^BE{o},{bar_h},{kt},N^FD{wert[:12]}^FS"
            return f"{fo}^BY{modul},3,{bar_h}^B3{o},N,{bar_h},{kt},N^FD{wert}^FS"
        m = barcodes.matrix(sym, wert)
        kante = min(b, h)
        modul = max(1, min(10, kante // max(len(m), 1)))
        if sym == "qr":
            return f"{fo}^BQ{o},2,{modul}^FH\\^FDMA,{_zpl_text(wert)}^FS"
        return f"{fo}^BX{o},{modul},200^FH\\^FD{_zpl_text(wert)}^FS"
    if typ == "linie":
        s = max(dots(e["staerke"]), 1)
        if e["h"] == 0 or e["b"] == 0:
            return f"{fo}^GB{max(b, s) if e['b'] else s},{max(h, s) if e['h'] else s},{s}^FS"
        return f"{fo}^GD{b},{h},{s},B,L^FS"
    if typ == "rahmen":
        s = max(dots(e["staerke"]), 1)
        r = min(8, round(e.get("radius", 0) * 8 / max(min(e["b"], e["h"]) / 2, 0.1)))
        return f"{fo}^GB{b},{h},{s},B,{r}^FS"
    if typ == "bild":
        hinweise.append("Bilder/Logos werden im ZPL-Export nicht ausgegeben (nur Text, Barcode, QR, Linien).")
    return ""


def zpl(inhalt, format, datensaetze, dpi=None):
    """ZPL II für Zebra-Drucker: ein ``^XA…^XZ``-Block je Etikett (UTF-8, ``^CI28``) → (Text, Hinweise)."""
    dpi = int(dpi or getattr(settings, "ERP_ETIKETTEN_ZPL_DPI", 203))
    if dpi not in (152, 203, 300, 600):
        raise EtikettenFehler("ZPL-Auflösung muss 152, 203, 300 oder 600 dpi sein.")

    def dots(mm):
        return int(round(float(mm) * dpi / 25.4))

    hinweise, unbekannt, bloecke = [], set(), []
    for daten in datensaetze:
        felder = [zpl_element(e, daten, dots, hinweise, unbekannt) for e in inhalt.get("elemente", [])]
        bloecke.append(f"^XA^CI28^PW{dots(format.breite_mm)}^LL{dots(format.hoehe_mm)}^LH0,0"
                       + "".join(f for f in felder if f) + "^PQ1^XZ")
    if unbekannt:
        hinweise.append("Unbekannte Variablen (leer gedruckt): " + ", ".join(sorted(unbekannt)))
    return "\n".join(bloecke) + "\n", sorted(set(hinweise))
