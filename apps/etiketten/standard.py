"""Mitgelieferte Standardformate und -vorlagen (Datenmigration 0003, idempotent über ``standard_anlegen``).

Koordinaten in mm, Schriftgrößen in pt. Standardformate und -vorlagen sind schreibgeschützt, aber kopierbar.
"""

FORMATE = [
    {"name": "Etikett 100 × 50 mm (Rolle)", "art": "ROLLE", "breite_mm": 100, "hoehe_mm": 50,
     "beschreibung": "Thermo-/Thermotransfer-Rolle, z. B. Zebra GK420/ZD421, Artikel- und Packstücketiketten."},
    {"name": "Etikett 62 × 29 mm (Rolle)", "art": "ROLLE", "breite_mm": 62, "hoehe_mm": 29,
     "beschreibung": "Kleine Rolle, z. B. Brother QL (DK-11209), Lagerplatz- und Seriennummernetiketten."},
    {"name": "A4-Bogen 3 × 7 (70 × 42,3 mm)", "art": "BOGEN", "breite_mm": 70, "hoehe_mm": "42.3",
     "seite_breite_mm": 210, "seite_hoehe_mm": 297, "spalten": 3, "zeilen": 7, "rand_oben_mm": "0.45",
     "rand_links_mm": 0, "beschreibung": "Universal-Etiketten für Laserdrucker (z. B. Avery Zweckform 3652, "
                                          "Herma 4453), 21 Etiketten je Bogen."},
    {"name": "Etikett 100 × 150 mm (Versand)", "art": "ROLLE", "breite_mm": 100, "hoehe_mm": 150,
     "beschreibung": "Versandetikett der Paketdienste (DHL, DPD, UPS, GLS) – Thermodrucker oder Laser-Etikettenbogen."},
]

F100, F62, FA4, F150 = (f["name"] for f in FORMATE[:4])


def _t(x, y, b, h, text, groesse=9, fett=False, ausrichtung="links"):
    return {"typ": "text", "x": x, "y": y, "b": b, "h": h, "text": text, "groesse": groesse, "fett": fett,
            "ausrichtung": ausrichtung, "drehung": 0}


def _bc(x, y, b, h, symbologie, wert, klartext=True):
    return {"typ": "barcode", "x": x, "y": y, "b": b, "h": h, "symbologie": symbologie, "wert": wert,
            "klartext": klartext, "drehung": 0}


def _linie(x, y, b, h=0, staerke=0.3):
    return {"typ": "linie", "x": x, "y": y, "b": b, "h": h, "staerke": staerke}


def _inhalt(*elemente):
    return {"schema": 1, "elemente": [{"id": f"e{i}", **e} for i, e in enumerate(elemente, 1)]}


VORLAGEN = [
    {"name": "Artikel 100 × 50", "kontext": "ARTIKEL", "format": F100,
     "beschreibung": "Bezeichnung, Artikelnummer als Code-128 und QR-Code.",
     "inhalt": _inhalt(
         _t(3, 3, 94, 7, "{bezeichnung}", 12, True),
         _t(3, 11, 64, 5, "Art.-Nr. {artikelnummer}", 9),
         _bc(3, 18, 64, 20, "code128", "{artikelnummer}"),
         _bc(71, 14, 26, 26, "qr", "{artikelnummer}", False),
         _linie(3, 43, 94),
         _t(3, 44.5, 60, 4, "{firma}", 6),
         _t(60, 44.5, 37, 4, "{datum}", 6, ausrichtung="rechts"))},
    {"name": "Artikel EAN-13 A4-Bogen", "kontext": "ARTIKEL", "format": FA4,
     "beschreibung": "Regaletikett mit EAN-13 (Feld EAN/GTIN des Artikels) für Laser-Bögen 3 × 7.",
     "inhalt": _inhalt(
         _t(3, 3, 64, 9, "{bezeichnung}", 9, True),
         _t(3, 12.5, 64, 4, "Art.-Nr. {artikelnummer}", 7),
         _bc(8, 18, 54, 21, "ean13", "{ean}"))},
    {"name": "Lagerplatz 62 × 29", "kontext": "LAGERPLATZ", "format": F62,
     "beschreibung": "Lagerplatz groß mit Code-128 zum Scannen.",
     "inhalt": _inhalt(
         _t(2, 1.5, 58, 7, "{lagerplatz}", 16, True, "mitte"),
         _bc(4, 9.5, 54, 13, "code128", "{lagerplatz}", False),
         _t(2, 23.5, 58, 4, "{lagerort_bezeichnung} {lagerplatz_bezeichnung}", 6, ausrichtung="mitte"))},
    {"name": "Charge 100 × 50", "kontext": "CHARGE", "format": F100,
     "beschreibung": "Artikel, Charge, MHD und Lieferant mit Code-128 und DataMatrix.",
     "inhalt": _inhalt(
         _t(3, 3, 94, 6, "{bezeichnung}", 11, True),
         _t(3, 10, 64, 4.5, "Art.-Nr. {artikelnummer}", 8),
         _t(3, 15, 64, 4.5, "Charge {charge}", 10, True),
         _t(3, 20, 64, 4.5, "MHD {mhd}", 9),
         _t(3, 25, 64, 4, "Lieferant {lieferant}", 7),
         _bc(3, 31, 64, 16, "code128", "{charge}"),
         _bc(72, 15, 24, 24, "datamatrix", "{artikelnummer};{charge};{mhd}", False))},
    {"name": "Seriennummer 62 × 29", "kontext": "CHARGE", "format": F62,
     "beschreibung": "Seriennummer mit Code-128 und DataMatrix (Typenschild/Gerätekennzeichnung).",
     "inhalt": _inhalt(
         _t(2, 1.5, 58, 4.5, "{bezeichnung}", 7, True),
         _t(2, 6, 40, 4, "SN {seriennummer}", 8, True),
         _bc(2, 11, 40, 15, "code128", "{seriennummer}", True),
         _bc(44, 6, 16, 16, "datamatrix", "{artikelnummer};{seriennummer}", False))},
    {"name": "Wareneingang 100 × 50", "kontext": "WARENEINGANG", "format": F100,
     "beschreibung": "Ein Etikett je Wareneingangsposition: Artikel, Menge, Charge, Lagerplatz, WE-Nummer.",
     "inhalt": _inhalt(
         _t(3, 3, 94, 6, "{bezeichnung}", 11, True),
         _t(3, 10, 64, 4.5, "Art.-Nr. {artikelnummer}", 8),
         _t(3, 15, 64, 4.5, "Menge {menge} {einheit}", 10, True),
         _t(3, 20, 64, 4.5, "Charge {charge}  MHD {mhd}", 8),
         _t(3, 25, 64, 4.5, "Platz {lagerplatz}", 8),
         _bc(3, 31, 64, 14, "code128", "{artikelnummer}"),
         _bc(72, 14, 24, 24, "qr", "{we_nummer}", False),
         _t(68, 40, 29, 4, "{we_nummer}", 7, ausrichtung="mitte"),
         _t(3, 46, 94, 3.5, "{lieferant} · LS {lieferschein_nr} · {datum}", 6))},
    {"name": "Packstück 100 × 50", "kontext": "PACKSTUECK", "format": F100,
     "beschreibung": "Ein Etikett je Packstück des Lieferscheins (1/n): Empfänger, Lieferschein, Code-128.",
     "inhalt": _inhalt(
         _t(3, 2.5, 60, 4, "{firma}", 7),
         _t(65, 2.5, 32, 4, "Packstück {packstueck_nr}/{packstueck_anzahl}", 9, True, "rechts"),
         _linie(3, 7.5, 94),
         _t(3, 9, 94, 6, "{empfaenger_name}", 12, True),
         _t(3, 15.5, 94, 5, "{empfaenger_strasse}", 10),
         _t(3, 21, 94, 5, "{empfaenger_land}-{empfaenger_plz} {empfaenger_ort}", 10, True),
         _bc(3, 29, 64, 17, "code128", "{lieferschein}-{packstueck_nr}"),
         _t(70, 29, 27, 4, "LS {lieferschein}", 8, ausrichtung="rechts"),
         _t(70, 34, 27, 4, "Auftrag {auftragsnummer}", 7, ausrichtung="rechts"),
         _t(70, 39, 27, 4, "{gewicht_kg} kg", 8, ausrichtung="rechts"))},
    {"name": "Zähletikett 100 × 50", "kontext": "INVENTUR", "format": F100,
     "beschreibung": "Inventur-Zähletikett je Zählposition: Platz, Artikel, Charge, Code-128 der Position zum "
                     "Scannen und Feld für die handschriftliche Menge (ohne Buchbestand – Blindzählung).",
     "inhalt": _inhalt(
         _t(3, 2.5, 60, 4, "Inventur {inventur_nummer} · Auftrag {zaehlauftrag}", 7, True),
         _t(65, 2.5, 32, 4, "Platz {lagerplatz}", 9, True, "rechts"),
         _linie(3, 7.5, 94),
         _t(3, 9, 94, 6, "{bezeichnung}", 11, True),
         _t(3, 15.5, 60, 4.5, "Art.-Nr. {artikelnummer}", 8),
         _t(3, 20.5, 60, 4.5, "Charge/SN {charge}", 8),
         _bc(3, 27, 60, 18, "code128", "{position_code}"),
         _t(66, 27, 31, 4, "Gezählt ({einheit}):", 7),
         _linie(66, 40, 31),
         _t(66, 42, 31, 4, "Zeichen:", 7))},
]


VORLAGEN.append(
    {"name": "Versandetikett 100 × 150", "kontext": "VERSAND", "format": F150,
     "beschreibung": "Paketversand (E1): ein Etikett je Packstück mit Absender, Empfänger, Dienstleister, Produkt, "
                     "Paketnummer als Code-128 und DataMatrix sowie Testhinweis bei Mock/Sandbox.",
     "inhalt": _inhalt(
         _t(3, 3, 60, 4, "Von: {absender_name}", 7, True),
         _t(3, 7, 60, 4, "{absender_strasse}, {absender_land}-{absender_plz} {absender_ort}", 7),
         _t(64, 3, 33, 7, "{dienstleister_code}", 16, True, "rechts"),
         _t(64, 10, 33, 4, "{produkt}", 8, ausrichtung="rechts"),
         _linie(3, 15, 94),
         _t(3, 18, 30, 4, "An:", 8),
         _t(3, 23, 94, 7, "{empfaenger_name}", 14, True),
         _t(3, 31, 94, 5, "{empfaenger_zusatz}", 10),
         _t(3, 37, 94, 6, "{empfaenger_strasse}", 12),
         _t(3, 44, 94, 8, "{empfaenger_land}-{empfaenger_plz} {empfaenger_ort}", 16, True),
         _linie(3, 55, 94),
         _t(3, 58, 60, 5, "Packstück {packstueck_nr}/{packstueck_anzahl} · {gewicht_kg} kg", 10, True),
         _t(3, 64, 60, 4, "LS {lieferschein} · Auftrag {auftragsnummer}", 8),
         _t(3, 69, 60, 4, "{versanddatum} · {sendung}", 7),
         _bc(70, 57, 27, 27, "datamatrix", "{paketnummer}", False),
         _linie(3, 88, 94),
         _bc(6, 92, 88, 32, "code128", "{paketnummer}"),
         _linie(3, 131, 94),
         _t(3, 134, 94, 6, "{testhinweis}", 12, True, "mitte"),
         _t(3, 142, 94, 4, "{dienstleister} – Sendung {sendungsnummer}", 7, ausrichtung="mitte"))})


# ------------------------------------------------------------------ Gefahrgut (P5 E4)

FORMATE.append(
    {"name": "Etikett 100 × 100 mm (Gefahrgut)", "art": "ROLLE", "breite_mm": 100, "hoehe_mm": 100,
     "beschreibung": "Gefahrzettel-/LQ-Kennzeichnung nach ADR 5.2.2.2 bzw. 3.4.7 (Mindestgröße 100 × 100 mm)."})
F100Q = FORMATE[4]["name"]


def _svg_uri(svg):
    import base64

    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


# Raute (auf der Spitze stehendes Quadrat) mit innerer Randlinie wie beim Gefahrzettel (ADR 5.2.2.2.1.1).
RAUTE = _svg_uri('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
                 '<polygon points="50,1.5 98.5,50 50,98.5 1.5,50" fill="#fff" stroke="#000" stroke-width="2.5"/>'
                 '<polygon points="50,8 92,50 50,92 8,50" fill="none" stroke="#000" stroke-width="1"/></svg>')
# LQ-Kennzeichen (ADR 3.4.7.1): Raute, oberer und unterer Teil sowie Rand schwarz, Mitte weiß.
LQ_ZEICHEN = _svg_uri('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
                      '<polygon points="50,1 99,50 50,99 1,50" fill="#fff" stroke="#000" stroke-width="2"/>'
                      '<polygon points="50,1 78,29 22,29" fill="#000"/>'
                      '<polygon points="22,71 78,71 50,99" fill="#000"/></svg>')

VORLAGEN += [
    {"name": "Gefahrzettel/UN-Kennzeichnung 100 × 100", "kontext": "GEFAHRGUT", "format": F100Q,
     "beschreibung": "Versandstück-Kennzeichnung (ADR 5.2.1/5.2.2): Rautenangabe mit Muster der Hauptgefahr, "
                     "UN-Nummer groß (≥ 12 mm), Benennung, Nebengefahren, Umwelthinweis. Ersetzt keine farbigen "
                     "Gefahrzettel – bei einfarbigen Druckern vorgedruckte Gefahrzettel verwenden.",
     "inhalt": _inhalt(
         {"typ": "bild", "x": 25, "y": 1.5, "b": 50, "h": 50, "src": RAUTE, "drehung": 0},
         _t(30, 37, 40, 8, "{gefahrzettel_haupt}", 20, True, "mitte"),
         _t(30, 17, 40, 6, "{lq}", 14, True, "mitte"),
         _t(3, 54, 94, 16, "{un_text}", 40, True, "mitte"),
         _t(3, 72, 94, 6, "{benennung}", 10, True, "mitte"),
         _t(3, 79, 94, 5, "{technische_benennung}", 8, ausrichtung="mitte"),
         _t(3, 85, 94, 5, "Gefahrzettel {gefahrzettel}   {umweltgefaehrdend}", 8, ausrichtung="mitte"),
         _linie(3, 91, 94),
         _t(3, 92.5, 60, 4, "{artikelnummer} {bezeichnung}", 6),
         _t(60, 92.5, 37, 4, "{firma}", 6, ausrichtung="rechts"))},
    {"name": "LQ-Kennzeichen 100 × 100", "kontext": "GEFAHRGUT", "format": F100Q,
     "beschreibung": "Kennzeichen für begrenzte Mengen (LQ) nach ADR 3.4.7.1 – Raute mit schwarzem oberen und "
                     "unteren Teil (Mindestmaß 100 × 100 mm, bei kleinen Versandstücken 50 × 50 mm zulässig).",
     "inhalt": _inhalt({"typ": "bild", "x": 2, "y": 2, "b": 96, "h": 96, "src": LQ_ZEICHEN, "drehung": 0})},
    {"name": "UN-Kennzeichnung 100 × 50", "kontext": "GEFAHRGUT", "format": F100,
     "beschreibung": "Kompakte UN-Kennzeichnung für die Standardrolle 100 × 50: UN-Nummer, Benennung, Muster, "
                     "Verpackungsgruppe, Tunnelcode und Code-128 der Artikelnummer.",
     "inhalt": _inhalt(
         _t(3, 2, 60, 14, "{un_text}", 34, True),
         _t(64, 3, 33, 6, "Klasse {gefahrzettel}", 10, True, "rechts"),
         _t(64, 10, 33, 5, "{lq}", 10, True, "rechts"),
         _t(3, 17, 94, 5, "{benennung}", 9, True),
         _t(3, 22.5, 94, 4.5, "{befoerderungstext}", 7),
         _t(3, 27.5, 94, 4.5, "{umweltgefaehrdend}", 7, True),
         _bc(3, 33, 60, 13, "code128", "{artikelnummer}"),
         _t(66, 40, 31, 4, "{firma}", 6, ausrichtung="rechts"))},
]


def standard_anlegen(apps=None):
    """Legt fehlende Standardformate und -vorlagen an (mit Version 1). Bestehende bleiben unverändert."""
    from decimal import Decimal

    if apps is None:
        from .models import Etikettenformat, Etikettenvorlage, VorlagenVersion
    else:
        Etikettenformat = apps.get_model("etiketten", "Etikettenformat")
        Etikettenvorlage = apps.get_model("etiketten", "Etikettenvorlage")
        VorlagenVersion = apps.get_model("etiketten", "VorlagenVersion")
    from .models import inhalt_pruefsumme

    formate = {}
    for f in FORMATE:
        werte = {k: (Decimal(str(v)) if k.endswith("_mm") else v) for k, v in f.items() if k != "name"}
        formate[f["name"]], _ = Etikettenformat.objects.get_or_create(name=f["name"],
                                                                       defaults={**werte, "standard": True})
    for v in VORLAGEN:
        if Etikettenvorlage.objects.filter(name=v["name"]).exists():
            continue
        vorlage = Etikettenvorlage.objects.create(name=v["name"], beschreibung=v["beschreibung"],
                                                  kontext=v["kontext"], format=formate[v["format"]],
                                                  inhalt=v["inhalt"], version=1, standard=True)
        VorlagenVersion.objects.create(vorlage=vorlage, version=1, schema_version=1, inhalt=v["inhalt"],
                                       format_name=v["format"], pruefsumme=inhalt_pruefsumme(v["inhalt"]),
                                       kommentar="Mitgelieferte Standardvorlage")
