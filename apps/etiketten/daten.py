"""Datenquellen-Resolver je Kontext: Quelldatensätze → Variablen je Etikett.

Jeder Resolver liefert eine Liste von Dicts (ein Dict = ein Etikett). Ein Wareneingang ergibt ein Etikett je
Position, eine Lieferung ein Etikett je Packstück (1/n). Leserechte auf die Quelle werden geprüft; Quellen werden
nur gelesen (GoBD). ``VARIABLEN`` ist der Katalog für Designer, Hilfe und API.
"""
from decimal import Decimal

from django.utils import timezone

from apps.core.permissions import hat_recht

from .models import EtikettenFehler, Kontext

ALLGEMEIN = {"firma": "Firmenname (Mandant)", "datum": "Druckdatum", "uhrzeit": "Druckuhrzeit"}
ARTIKEL = {"artikelnummer": "Artikelnummer", "bezeichnung": "Artikelbezeichnung", "beschreibung": "Beschreibung",
           "ean": "EAN/GTIN", "einheit": "Einheit", "gewicht_kg": "Gewicht (kg)", "menge": "Menge (frei)"}
CHARGE = {"charge": "Chargen-/Seriennummer", "seriennummer": "Seriennummer (nur Seriennummern)", "mhd": "MHD",
          "herstelldatum": "Herstelldatum", "lieferant": "Lieferant", "lieferantencharge": "Lieferantencharge"}
LAGERPLATZ = {"lagerplatz": "Lagerplatz (Code)", "lagerplatz_bezeichnung": "Lagerplatz-Bezeichnung",
              "lagerort": "Lagerort (Code)", "lagerort_bezeichnung": "Lagerort-Bezeichnung"}
WARENEINGANG = {"we_nummer": "Wareneingangsnummer", "we_datum": "Datum des Wareneingangs",
                "lieferschein_nr": "Lieferschein-Nr. des Lieferanten"}
PACKSTUECK = {"packstueck_nr": "Packstück-Nr.", "packstueck_anzahl": "Anzahl Packstücke",
              "empfaenger_name": "Empfänger", "empfaenger_strasse": "Straße", "empfaenger_plz": "PLZ",
              "empfaenger_ort": "Ort", "empfaenger_land": "Land", "lieferschein": "Lieferscheinnummer",
              "auftragsnummer": "Auftragsnummer", "lieferdatum": "Lieferdatum", "gewicht_kg": "Gewicht (kg)"}
INVENTUR = {"inventur_nummer": "Inventurnummer", "zaehlauftrag": "Zählauftrag (Nr. und Bezeichnung)",
            "lagerort": "Lagerort (Code)", "lagerplatz": "Lagerplatz (Code)", "zone": "Zone",
            "position_code": "Barcode-Inhalt der Zählposition (INVP-…)"}
VERSAND = {"sendung": "Sendungsnummer intern (SEND-…)", "sendungsnummer": "Sendungsnummer des Dienstleisters",
           "paketnummer": "Paketnummer (Sendungsverfolgung je Packstück)", "dienstleister": "Versanddienstleister",
           "dienstleister_code": "Kürzel des Dienstleisters", "produkt": "Produkt",
           "packstueck_nr": "Packstück-Nr.", "packstueck_anzahl": "Anzahl Packstücke",
           "gewicht_kg": "Gewicht des Packstücks (kg)", "masse": "Maße (L × B × H)", "inhalt": "Inhalt",
           "empfaenger_name": "Empfänger", "empfaenger_zusatz": "Adresszusatz", "empfaenger_strasse": "Straße",
           "empfaenger_plz": "PLZ", "empfaenger_ort": "Ort", "empfaenger_land": "Land",
           "absender_name": "Absender", "absender_strasse": "Absender Straße", "absender_plz": "Absender PLZ",
           "absender_ort": "Absender Ort", "absender_land": "Absender Land", "lieferschein": "Lieferscheinnummer",
           "auftragsnummer": "Auftragsnummer", "versanddatum": "Versanddatum",
           "testhinweis": "Hinweis „MUSTER – keine gültige Sendung“ bei Mock/Sandbox"}

GEFAHRGUT = {"un_nummer": "UN-Nummer (4-stellig)", "un_text": "UN-Kennzeichnung, z. B. „UN 1203“",
             "benennung": "Offizielle Benennung", "technische_benennung": "Technische Benennung (N.A.G.)",
             "klasse": "Klasse/Unterklasse", "nebengefahren": "Nebengefahren",
             "gefahrzettel": "Gefahrzettel-Muster, z. B. „8 (6.1)“", "gefahrzettel_haupt": "Muster Hauptgefahr",
             "gefahrzettel_neben": "Muster Nebengefahren", "verpackungsgruppe": "Verpackungsgruppe",
             "tunnelcode": "Tunnelbeschränkungscode", "befoerderungskategorie": "Beförderungskategorie",
             "befoerderungstext": "Eintrag Beförderungspapier (UN, Benennung, Muster, VG, Tunnel)",
             "umweltgefaehrdend": "„UMWELTGEFÄHRDEND“ oder leer", "lq": "„LQ“ bei begrenzter Menge, sonst leer",
             "eq_code": "EQ-Code"}

VARIABLEN = {
    Kontext.ARTIKEL: {**ARTIKEL, **ALLGEMEIN},
    Kontext.LAGERPLATZ: {**LAGERPLATZ, **ALLGEMEIN},
    Kontext.CHARGE: {**ARTIKEL, **CHARGE, **ALLGEMEIN},
    Kontext.WARENEINGANG: {**ARTIKEL, **CHARGE, "lagerplatz": "Lagerplatz (Code)", **WARENEINGANG, **ALLGEMEIN},
    Kontext.PACKSTUECK: {**PACKSTUECK, **ALLGEMEIN},
    Kontext.INVENTUR: {**ARTIKEL, "charge": "Chargen-/Seriennummer", **INVENTUR, **ALLGEMEIN},
    Kontext.VERSAND: {**VERSAND, **ALLGEMEIN},
    Kontext.GEFAHRGUT: {**ARTIKEL, **GEFAHRGUT, **ALLGEMEIN},
    Kontext.FREI: dict(ALLGEMEIN),
}

BEISPIEL = {
    "firma": "Musterfirma GmbH", "artikelnummer": "A-10001", "bezeichnung": "Sechskantschraube M8 × 40 verzinkt",
    "beschreibung": "DIN 933, Festigkeit 8.8", "ean": "4006381333931", "einheit": "Stk", "gewicht_kg": "0,025",
    "menge": "100", "charge": "CH-2026-0042", "seriennummer": "SN-000123", "mhd": "31.12.2027",
    "herstelldatum": "01.12.2026", "lieferant": "Schrauben Müller KG", "lieferantencharge": "L-778",
    "lagerplatz": "A-01-03", "lagerplatz_bezeichnung": "Regal A, Fach 3", "lagerort": "HL",
    "lagerort_bezeichnung": "Hauptlager", "we_nummer": "WE-2026-0007", "we_datum": "10.12.2026",
    "lieferschein_nr": "LS-4711", "packstueck_nr": "1", "packstueck_anzahl": "3",
    "empfaenger_name": "Kunde Beispiel AG", "empfaenger_strasse": "Hauptstraße 1", "empfaenger_plz": "80331",
    "empfaenger_ort": "München", "empfaenger_land": "DE", "lieferschein": "LS-2026-0815",
    "auftragsnummer": "AU-2026-0100", "lieferdatum": "10.12.2026", "inventur_nummer": "INV-2026-0001",
    "zaehlauftrag": "01 Zone A", "zone": "A", "position_code": "INVP-123",
    "sendung": "SEND-2026-00001", "sendungsnummer": "00340434161094042557", "paketnummer": "00340434161094042557",
    "dienstleister": "DHL Paket", "dienstleister_code": "DHL", "produkt": "V01PAK", "masse": "60 × 40 × 30 cm",
    "inhalt": "Ersatzteile", "empfaenger_zusatz": "Wareneingang Tor 3", "absender_name": "Musterfirma GmbH",
    "absender_strasse": "Industriestraße 5", "absender_plz": "90402", "absender_ort": "Nürnberg",
    "absender_land": "DE", "versanddatum": "10.12.2026", "testhinweis": "MUSTER – keine gültige Sendung",
    "un_nummer": "1263", "un_text": "UN 1263", "benennung": "FARBE", "technische_benennung": "", "klasse": "3",
    "nebengefahren": "", "gefahrzettel": "3", "gefahrzettel_haupt": "3", "gefahrzettel_neben": "",
    "verpackungsgruppe": "II", "tunnelcode": "D/E", "befoerderungskategorie": "2",
    "befoerderungstext": "UN 1263 FARBE, 3, II, (D/E)", "umweltgefaehrdend": "", "lq": "", "eq_code": "E2",
}

RECHT = {Kontext.ARTIKEL: ("stammdaten", "lager"), Kontext.LAGERPLATZ: ("lager",), Kontext.CHARGE: ("lager",),
         Kontext.WARENEINGANG: ("wareneingang",), Kontext.PACKSTUECK: ("vertrieb",),
         Kontext.INVENTUR: ("lager",), Kontext.VERSAND: ("paketversand",), Kontext.GEFAHRGUT: ("gefahrgut",),
         Kontext.FREI: ()}


def _datum(d):
    return d.strftime("%d.%m.%Y") if d else ""


def _zahl(z):
    if z is None or z == "":
        return ""
    z = Decimal(str(z)).normalize()
    return f"{z:f}".replace(".", ",")


def allgemein():
    from apps.core.models import Mandant

    jetzt = timezone.localtime()
    m = Mandant.aktuell()
    return {"firma": getattr(m, "name", "") or "", "datum": _datum(jetzt), "uhrzeit": jetzt.strftime("%H:%M")}


def beispiel(kontext):
    """Beispieldaten für Vorschau/Designer (ein Etikett)."""
    return [{k: BEISPIEL.get(k, "") for k in VARIABLEN[kontext]} | allgemein()]


def _artikel(a):
    return {"artikelnummer": a.artikelnummer, "bezeichnung": a.bezeichnung, "beschreibung": a.beschreibung or "",
            "ean": a.ean or "", "einheit": a.einheit.code if a.einheit_id else "",
            "gewicht_kg": _zahl(a.gewicht_kg), "menge": ""}


def _charge(c):
    if c is None:
        return {k: "" for k in CHARGE}
    return {"charge": c.chargennummer, "seriennummer": c.chargennummer if c.art == "SERIENNUMMER" else "",
            "mhd": _datum(c.mhd), "herstelldatum": _datum(c.herstelldatum),
            "lieferant": c.lieferant.name if c.lieferant_id else "", "lieferantencharge": c.lieferantencharge or ""}


def _sortiert(objekte, ids):
    """Reihenfolge der übergebenen IDs beibehalten, unbekannte IDs melden."""
    nach_pk = {o.pk: o for o in objekte}
    fehlend = [str(i) for i in ids if i not in nach_pk]
    if fehlend:
        raise EtikettenFehler(f"Datensatz nicht gefunden: {', '.join(fehlend[:10])}.")
    return [nach_pk[i] for i in ids]


def r_artikel(ids):
    from apps.stammdaten.models import Artikel

    return [_artikel(a) for a in _sortiert(Artikel.objects.select_related("einheit").filter(pk__in=ids), ids)]


def r_lagerplatz(ids):
    from apps.lager.models import Lagerplatz

    return [{"lagerplatz": p.code, "lagerplatz_bezeichnung": p.bezeichnung or "", "lagerort": p.lagerort.code,
             "lagerort_bezeichnung": p.lagerort.bezeichnung or ""}
            for p in _sortiert(Lagerplatz.objects.select_related("lagerort").filter(pk__in=ids), ids)]


def r_charge(ids):
    from apps.lager.models import Charge

    qs = Charge.objects.select_related("artikel__einheit", "lieferant").filter(pk__in=ids)
    return [_artikel(c.artikel) | _charge(c) for c in _sortiert(qs, ids)]


def r_wareneingang(ids):
    from apps.wareneingang.models import WEPosition

    qs = (WEPosition.objects.select_related("wareneingang__lieferant", "artikel__einheit", "charge__lieferant",
                                            "lagerplatz").filter(wareneingang_id__in=ids)
          .order_by("wareneingang_id", "pk"))
    gefunden = {}
    for pos in qs:
        gefunden.setdefault(pos.wareneingang_id, []).append(pos)
    fehlend = [str(i) for i in ids if i not in gefunden]
    if fehlend:
        raise EtikettenFehler(f"Wareneingang ohne Positionen oder nicht gefunden: {', '.join(fehlend[:10])}.")
    ergebnis = []
    for we_id in ids:
        for pos in gefunden[we_id]:
            we = pos.wareneingang
            d = _artikel(pos.artikel) | _charge(pos.charge)
            if not d["lieferant"] and we.lieferant_id:
                d["lieferant"] = we.lieferant.name
            d.update(menge=_zahl(pos.menge), einheit=pos.einheit or d["einheit"],
                     lagerplatz=pos.lagerplatz.code if pos.lagerplatz_id else "", we_nummer=we.nummer or "",
                     we_datum=_datum(we.datum), lieferschein_nr=we.lieferschein_nr or "")
            ergebnis.append(d)
    return ergebnis


def r_packstueck(ids):
    from apps.vertrieb.models import Lieferung

    ergebnis = []
    qs = Lieferung.objects.select_related("auftrag", "beleg").filter(pk__in=ids)
    for lf in _sortiert(qs, ids):
        n = max(int(lf.packstuecke or 0), 1)
        basis = {"packstueck_anzahl": str(n), "empfaenger_name": lf.name or "", "empfaenger_strasse": lf.strasse or "",
                 "empfaenger_plz": lf.plz or "", "empfaenger_ort": lf.ort or "", "empfaenger_land": lf.land or "",
                 "lieferschein": (lf.beleg.nummer if lf.beleg_id else "") or f"LF-{lf.pk}",
                 "auftragsnummer": lf.auftrag.nummer if lf.auftrag_id else "", "lieferdatum": _datum(lf.lieferdatum),
                 "gewicht_kg": _zahl(lf.gewicht_kg)}
        ergebnis.extend(basis | {"packstueck_nr": str(i)} for i in range(1, n + 1))
    return ergebnis


def r_inventur(ids):
    """Zähletiketten: IDs von Inventurpositionen. Der Buchbestand wird bewusst nicht ausgegeben (Blindzählung)."""
    from apps.lager.models import InventurPosition

    qs = InventurPosition.objects.select_related("inventur__lagerort", "zaehlauftrag", "lagerplatz", "charge",
                                                 "artikel__einheit").filter(pk__in=ids)
    ergebnis = []
    for p in _sortiert(qs, ids):
        d = _artikel(p.artikel)
        auftrag = p.zaehlauftrag
        d.update(charge=p.charge.chargennummer if p.charge_id else "", inventur_nummer=p.inventur.nummer,
                 zaehlauftrag=f"{auftrag.nummer:02d} {auftrag.bezeichnung}" if auftrag else "",
                 lagerort=p.inventur.lagerort.code, lagerplatz=p.lagerplatz.code if p.lagerplatz_id else "",
                 zone=p.lagerplatz.zone if p.lagerplatz_id else "", position_code=p.code)
        ergebnis.append(d)
    return ergebnis


def r_versand(ids):
    """Versandetiketten (E1): IDs von Packstücken des Paketversands – ein Etikett je Packstück."""
    from apps.core.models import Mandant
    from apps.paketversand.models import Packstueck

    m = Mandant.aktuell()
    absender = {"absender_name": getattr(m, "name", "") or "", "absender_strasse": getattr(m, "strasse", "") or "",
                "absender_plz": getattr(m, "plz", "") or "", "absender_ort": getattr(m, "ort", "") or "",
                "absender_land": getattr(m, "land", "") or ""}
    qs = Packstueck.objects.select_related("sendung__dienstleister", "sendung__lieferung__auftrag").filter(
        pk__in=ids)
    anzahl = {}
    ergebnis = []
    for p in _sortiert(qs, ids):
        s = p.sendung
        if s.pk not in anzahl:
            anzahl[s.pk] = s.packstuecke.count()
        lf = s.lieferung
        ergebnis.append({
            **absender, "sendung": s.nummer, "sendungsnummer": s.sendungsnummer,
            "paketnummer": p.paketnummer or s.sendungsnummer, "dienstleister": s.dienstleister.name,
            "dienstleister_code": s.dienstleister.code, "produkt": s.produkt, "packstueck_nr": str(p.lfd_nr),
            "packstueck_anzahl": str(anzahl[s.pk]), "gewicht_kg": _zahl(p.gewicht_kg), "masse": p.masse,
            "inhalt": p.inhalt, "empfaenger_name": s.empfaenger_name, "empfaenger_zusatz": s.empfaenger_zusatz,
            "empfaenger_strasse": s.empfaenger_strasse, "empfaenger_plz": s.empfaenger_plz,
            "empfaenger_ort": s.empfaenger_ort, "empfaenger_land": s.empfaenger_land, "lieferschein": s.referenz,
            "auftragsnummer": lf.auftrag.nummer if lf.auftrag_id else "",
            "versanddatum": _datum(timezone.localtime(s.erstellt_am) if s.erstellt_am else None),
            "testhinweis": "MUSTER – keine gültige Sendung" if s.sandbox else ""})
    return ergebnis


def r_gefahrgut(ids):
    """Gefahrgut-Kennzeichnung (P5 E4): IDs von Artikel-Gefahrgutdaten – ein Etikett je Artikel."""
    from apps.gefahrgut.models import ArtikelGefahrgut

    qs = ArtikelGefahrgut.objects.select_related("artikel__einheit").filter(pk__in=ids)
    ergebnis = []
    for g in _sortiert(qs, ids):
        haupt, *neben = g.gefahrzettel_text.split("+")
        ergebnis.append(_artikel(g.artikel) | {
            "un_nummer": g.un_nummer, "un_text": f"UN {g.un_nummer}", "benennung": g.benennung,
            "technische_benennung": g.technische_benennung, "klasse": g.klasse, "nebengefahren": g.nebengefahren,
            "gefahrzettel": g.muster_text, "gefahrzettel_haupt": haupt, "gefahrzettel_neben": " ".join(neben),
            "verpackungsgruppe": g.verpackungsgruppe, "tunnelcode": g.tunnelcode,
            "befoerderungskategorie": str(g.befoerderungskategorie), "befoerderungstext": g.befoerderungstext,
            "umweltgefaehrdend": "UMWELTGEFÄHRDEND" if g.umweltgefaehrdend else "", "lq": "LQ" if g.lq else "",
            "eq_code": g.eq_code})
    return ergebnis


RESOLVER = {Kontext.ARTIKEL: r_artikel, Kontext.LAGERPLATZ: r_lagerplatz, Kontext.CHARGE: r_charge,
            Kontext.WARENEINGANG: r_wareneingang, Kontext.PACKSTUECK: r_packstueck,
            Kontext.INVENTUR: r_inventur, Kontext.VERSAND: r_versand, Kontext.GEFAHRGUT: r_gefahrgut}


class KeinQuellrecht(EtikettenFehler):
    """Kein Leserecht auf die Datenquelle (HTTP 403)."""


def darf_quelle(user, kontext):
    module = RECHT[kontext]
    return not module or any(hat_recht(user, m, "lesen") for m in module)


def ids_lesen(werte):
    """IDs aus Liste/kommagetrenntem Text → Liste eindeutiger ganzer Zahlen (Reihenfolge bleibt)."""
    if werte is None:
        return []
    if isinstance(werte, (str, int)):
        werte = str(werte).replace(";", ",").split(",")
    ids = []
    for w in werte:
        for teil in str(w).split(","):
            teil = teil.strip()
            if not teil:
                continue
            if not teil.isdigit():
                raise EtikettenFehler(f"Ungültige Datensatz-ID „{teil}“.")
            if int(teil) not in ids:
                ids.append(int(teil))
    return ids


def aufloesen(kontext, ids, user, menge=None):
    """Variablen je Etikett. ``FREI`` liefert ein leeres Etikett (nur allgemeine Variablen)."""
    if not darf_quelle(user, kontext):
        raise KeinQuellrecht(f"Keine Berechtigung, Daten für „{Kontext(kontext).label}“ zu lesen.")
    basis = allgemein()
    if kontext == Kontext.FREI:
        return [dict(basis)]
    if not ids:
        raise EtikettenFehler("Keine Datensätze ausgewählt.")
    datensaetze = RESOLVER[kontext](ids)
    for d in datensaetze:
        if menge not in (None, "") and "menge" in VARIABLEN[kontext] and not d.get("menge"):
            d["menge"] = str(menge)
        for k, v in basis.items():
            d.setdefault(k, v)
    return datensaetze
