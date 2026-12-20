"""Aufbau und Prüfung der Monitor-Konfiguration (JSON).

```
{
  "aktualisierung_s": 60,          # Aktualisierungsintervall des Hallenmonitors (15 … 3600 s)
  "spalten": 3,                    # Layout: Spalten des Rasters (1 … 4)
  "horizont_tage": 7,              # Filter: Vorschau für nächste Aufträge, Prüfungen, Wartungen (1 … 60 Tage)
  "arbeitsplaetze": [3, 7],        # Filter: Teilmenge der Arbeitsplätze der Linie (leer = alle der Linie)
  "widgets": [                     # Reihenfolge = Anzeige (zeilenweise im Raster)
    {"code": "laufender_auftrag", "breite": 2, "einstellungen": {"anzahl": 2}}
  ]
}
```

``normalisieren()`` liefert immer eine vollständige, gültige Konfiguration und sammelt deutsche Fehlermeldungen;
ungültige Werte werden durch Standardwerte ersetzt. Gespeichert wird nur, wenn keine Fehler vorliegen.
"""
from . import widgets as registry

GRENZEN = {"aktualisierung_s": (15, 3600, 60), "spalten": (1, 4, 3), "horizont_tage": (1, 60, 7)}
GLOBAL_TITEL = {"aktualisierung_s": "Aktualisierungsintervall (Sekunden)", "spalten": "Spalten",
                "horizont_tage": "Vorschauzeitraum (Tage)"}
MAX_WIDGETS = 12

#: Ausgangskonfiguration neuer Monitore ohne Vorlage
STANDARD_WIDGETS = [("laufender_auftrag", 2), ("naechste_auftraege", 1), ("materialhinweise", 1),
                    ("kennzahlen", 2), ("arbeitsanweisungen", 1), ("pruefungen", 1), ("wartung", 2)]


def standard():
    reg = registry.alle()
    return {
        **{k: g[2] for k, g in GRENZEN.items()},
        "arbeitsplaetze": [],
        "widgets": [{"code": c, "breite": b, "einstellungen": reg[c].standard_einstellungen()}
                    for c, b in STANDARD_WIDGETS if c in reg],
    }


def _ganzzahl(roh, name, fehler):
    unten, oben, std = GRENZEN[name]
    try:
        wert = int(roh)
    except (TypeError, ValueError):
        if roh not in (None, ""):
            fehler.append(f"{GLOBAL_TITEL[name]}: „{roh}“ ist keine ganze Zahl.")
        return std
    if not unten <= wert <= oben:
        fehler.append(f"{GLOBAL_TITEL[name]} muss zwischen {unten} und {oben} liegen.")
        return std
    return wert


def normalisieren(roh, linie=None):
    """→ (konfiguration, fehler). ``linie`` begrenzt den Arbeitsplatzfilter auf die Arbeitsplätze der Linie."""
    roh = roh if isinstance(roh, dict) else {}
    fehler = []
    konf = {name: _ganzzahl(roh.get(name, GRENZEN[name][2]), name, fehler) for name in GRENZEN}

    ids = []
    for wert in roh.get("arbeitsplaetze") or []:
        try:
            ids.append(int(wert))
        except (TypeError, ValueError):
            fehler.append(f"Arbeitsplatzfilter: ungültiger Wert „{wert}“.")
    if linie is not None and ids:
        erlaubt = set(linie.arbeitsplaetze.values_list("pk", flat=True))
        fremd = [i for i in ids if i not in erlaubt]
        if fremd:
            fehler.append("Arbeitsplatzfilter: Es sind nur Arbeitsplätze der Produktionslinie erlaubt.")
            ids = [i for i in ids if i in erlaubt]
    konf["arbeitsplaetze"] = sorted(set(ids))

    reg, gesehen, eintraege = registry.alle(), set(), []
    for e in roh.get("widgets") or []:
        code = (e or {}).get("code") if isinstance(e, dict) else None
        if code not in reg:
            fehler.append(f"Unbekanntes Widget „{code}“ wurde entfernt.")
            continue
        if code in gesehen:
            continue
        gesehen.add(code)
        try:
            breite = int(e.get("breite") or reg[code].breite)
        except (TypeError, ValueError):
            breite = reg[code].breite
        breite = max(1, min(breite, konf["spalten"]))
        einstellungen, f = reg[code].einstellungen_normalisieren(e.get("einstellungen"))
        fehler.extend(f)
        eintraege.append({"code": code, "breite": breite, "einstellungen": einstellungen})
    if len(eintraege) > MAX_WIDGETS:
        fehler.append(f"Höchstens {MAX_WIDGETS} Widgets je Monitor.")
        eintraege = eintraege[:MAX_WIDGETS]
    konf["widgets"] = eintraege
    return konf, fehler


def aus_formular(daten):
    """Konfiguration aus den Feldern der Bearbeitungsseite (QueryDict) zusammensetzen (noch ungeprüft).

    Felder: ``aktualisierung_s``, ``spalten``, ``horizont_tage``, ``arbeitsplaetze`` (mehrfach) sowie je Widget
    ``w-<code>-aktiv``, ``w-<code>-position``, ``w-<code>-breite`` und ``w-<code>-p-<parameter>``.
    """
    konf = {name: daten.get(name) for name in GRENZEN}
    konf["arbeitsplaetze"] = daten.getlist("arbeitsplaetze")
    gewaehlt = []
    for i, (code, w) in enumerate(registry.alle().items()):
        if not daten.get(f"w-{code}-aktiv"):
            continue
        try:
            position = float(daten.get(f"w-{code}-position") or 1000 + i)
        except ValueError:
            position = 1000 + i
        einstellungen = {}
        for p in w.parameter:
            feld = f"w-{code}-p-{p.name}"
            if p.typ == "mehrfach":
                einstellungen[p.name] = daten.getlist(feld)
            elif p.typ == "janein":
                einstellungen[p.name] = bool(daten.get(feld))
            else:
                einstellungen[p.name] = daten.get(feld)
        gewaehlt.append((position, i, {"code": code, "breite": daten.get(f"w-{code}-breite"),
                                       "einstellungen": einstellungen}))
    konf["widgets"] = [e for _, _, e in sorted(gewaehlt, key=lambda t: (t[0], t[1]))]
    return konf
