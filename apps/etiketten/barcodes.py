"""Barcode-Validierung und Vektor-Rendering (SVG in mm) für Code-128, EAN-13, Code-39, DataMatrix und QR-Code.

* Strichcodes über ``python-barcode`` (nur das Strichmuster, gezeichnet wird selbst → exakte mm-Geometrie).
* QR-Code über ``segno``, DataMatrix (ECC 200) über ``ppf-datamatrix`` – beide reines Python, ohne CDN/Systempakete.
* EAN-13: Prüfziffer wird bei 12 Stellen ergänzt, bei 13 Stellen **geprüft** (python-barcode würde eine falsche
  Prüfziffer stillschweigend korrigieren – auf einem Etikett wäre das ein anderer Artikel).
"""
import unicodedata
from xml.sax.saxutils import escape

from .models import EtikettenFehler

SYMBOLOGIEN = {
    "code128": "Code-128",
    "ean13": "EAN-13",
    "code39": "Code-39",
    "datamatrix": "DataMatrix",
    "qr": "QR-Code",
}
LINEAR = {"code128", "ean13", "code39"}
CODE39_ZEICHEN = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ -.$/+%")
MAX_LAENGE = {"code128": 80, "ean13": 13, "code39": 43, "datamatrix": 1500, "qr": 2000}


def ean13_pruefziffer(zwoelf):
    """Prüfziffer (Modulo 10, Gewichte 1/3) zu 12 Ziffern."""
    if len(zwoelf) != 12 or not zwoelf.isdigit():
        raise EtikettenFehler("EAN-13: Für die Prüfziffer werden genau 12 Ziffern benötigt.")
    summe = sum(int(z) * (3 if i % 2 else 1) for i, z in enumerate(zwoelf))
    return str((10 - summe % 10) % 10)


def ean13_normalisieren(wert):
    w = "".join(str(wert).split())
    if not w.isdigit() or len(w) not in (12, 13):
        raise EtikettenFehler(f"EAN-13 „{wert}“: 12 oder 13 Ziffern erwartet.")
    if len(w) == 12:
        return w + ean13_pruefziffer(w)
    soll = ean13_pruefziffer(w[:12])
    if w[12] != soll:
        raise EtikettenFehler(f"EAN-13 „{w}“: Prüfziffer {w[12]} ist falsch (richtig wäre {soll}).")
    return w


def ascii_text(wert):
    """Umlaute/Akzente für Codes mit ASCII-Zeichensatz umschreiben (Ä→AE, é→e …)."""
    t = str(wert)
    for a, b in (("Ä", "AE"), ("Ö", "OE"), ("Ü", "UE"), ("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii")


def pruefen(symbologie, wert):
    """Prüft/normalisiert den Inhalt → kodierbarer Wert. Fehler als ``EtikettenFehler`` mit verständlichem Text."""
    if symbologie not in SYMBOLOGIEN:
        raise EtikettenFehler(f"Unbekannter Barcode-Typ „{symbologie}“.")
    wert = "" if wert is None else str(wert)
    name = SYMBOLOGIEN[symbologie]
    if not wert.strip():
        raise EtikettenFehler(f"{name}: kein Inhalt (Variable leer?).")
    if len(wert) > MAX_LAENGE[symbologie]:
        raise EtikettenFehler(f"{name}: Inhalt zu lang (höchstens {MAX_LAENGE[symbologie]} Zeichen).")
    if symbologie == "ean13":
        return ean13_normalisieren(wert)
    if symbologie == "code39":
        w = ascii_text(wert).upper()
        falsch = sorted(set(w) - CODE39_ZEICHEN)
        if falsch:
            raise EtikettenFehler(f"Code-39 „{wert}“: unzulässige Zeichen {' '.join(falsch)} "
                                  f"(erlaubt: A–Z, 0–9, Leerzeichen und - . $ / + %).")
        return w
    if symbologie in ("code128", "datamatrix"):
        w = ascii_text(wert)
        if any(ord(c) < 32 or ord(c) > 126 for c in w):
            raise EtikettenFehler(f"{name} „{wert}“: nur druckbare ASCII-Zeichen erlaubt.")
        return w
    return wert  # QR: UTF-8 (segno wählt die Kodierung)


def linear_muster(symbologie, wert):
    """Strichmuster als String aus 0/1 (1 = Strich, ein Zeichen = ein Modul) und Klartext."""
    import barcode
    from barcode.codex import Code39

    w = pruefen(symbologie, wert)
    try:
        if symbologie == "code39":
            code = Code39(w, add_checksum=False)
        elif symbologie == "ean13":
            code = barcode.get("ean13", w[:12])
        else:
            code = barcode.get("code128", w)
        return code.build()[0], (code.get_fullcode() if symbologie == "ean13" else w)
    except Exception as exc:  # noqa: BLE001 – IllegalCharacterError u. a.
        raise EtikettenFehler(f"{SYMBOLOGIEN[symbologie]} „{wert}“: {exc}") from exc


def matrix(symbologie, wert):
    """2D-Code als Liste von Zeilen (0/1), ohne Ruhezone."""
    w = pruefen(symbologie, wert)
    try:
        if symbologie == "qr":
            import segno

            return [list(z) for z in segno.make(w, error="m", micro=False).matrix]
        from ppf.datamatrix import DataMatrix

        return [list(z) for z in DataMatrix(w).matrix]
    except EtikettenFehler:
        raise
    except Exception as exc:  # noqa: BLE001
        raise EtikettenFehler(f"{SYMBOLOGIEN[symbologie]}: {exc}") from exc


def _f(v):
    return f"{v:.3f}".rstrip("0").rstrip(".")


def svg(symbologie, wert, x, y, b, h, klartext=True, schrift="DejaVu Sans"):
    """SVG-Fragment (Gruppe) im mm-Koordinatensystem des Etiketts."""
    teile = []
    if symbologie in LINEAR:
        muster, text = linear_muster(symbologie, wert)
        text_h = min(3.2, h * 0.25) if klartext else 0
        bar_h = max(h - text_h - (0.4 if klartext else 0), 1)
        # Ruhezone innerhalb des Elements (EAN 11/7, sonst je 10 Module) – Scanbarkeit unabhängig von der Lage.
        links, rechts = (11, 7) if symbologie == "ean13" else (10, 10)
        modul = b / (len(muster) + links + rechts)
        x0 = x + links * modul
        i = 0
        while i < len(muster):
            if muster[i] == "1":
                j = i
                while j < len(muster) and muster[j] == "1":
                    j += 1
                teile.append(f'<rect x="{_f(x0 + i * modul)}" y="{_f(y)}" width="{_f((j - i) * modul)}" '
                             f'height="{_f(bar_h)}"/>')
                i = j
            else:
                i += 1
        if klartext:
            teile.append(f'<text x="{_f(x + b / 2)}" y="{_f(y + h - 0.2)}" font-size="{_f(text_h)}" '
                         f'font-family="{schrift}" text-anchor="middle">{escape(text)}</text>')
    else:
        m = matrix(symbologie, wert)
        n = max(len(m), len(m[0]))
        kante = min(b, h)
        modul = kante / n
        for zi, zeile in enumerate(m):
            si = 0
            while si < len(zeile):  # waagerechte Läufe zusammenfassen (weniger Elemente, keine Haarlinien)
                if zeile[si]:
                    sj = si
                    while sj < len(zeile) and zeile[sj]:
                        sj += 1
                    teile.append(f'<rect x="{_f(x + si * modul)}" y="{_f(y + zi * modul)}" '
                                 f'width="{_f((sj - si) * modul)}" height="{_f(modul + 0.01)}"/>')
                    si = sj
                else:
                    si += 1
    return f'<g fill="#000" shape-rendering="crispEdges">{"".join(teile)}</g>'
