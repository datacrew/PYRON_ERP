"""Chargen- und Seriennummernverfolgung (Feature 7): Qualitätssperre, FEFO-Reihenfolge, Rückverfolgung, Rückruf.

Die Rückverfolgung liest ausschließlich vorhandene Belege und Journale (Wareneingangspositionen,
Materialentnahmen, Fertigmeldungen, Lieferscheinpositionen, Lagerbewegungen) – es werden keine Daten verändert.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.core.events import veroeffentlichen

from .models import Charge, ChargenProtokoll, LagerFehler


# ---------------------------------------------------------------- FEFO

def fefo(qs, artikel=None, restlaufzeit=True):
    """Filtert Bestandszeilen für eine automatische Entnahme und sortiert sie nach FEFO („first expired, first
    out“): gesperrte Chargen und Chargen mit abgelaufenem MHD (bzw. – mit `restlaufzeit` – unterschrittener
    Mindest-Restlaufzeit des Artikels) entfallen; Chargen ohne MHD folgen nach FIFO (Herstell-/Anlagedatum)."""
    tage = (artikel.mindestrestlaufzeit_tage if artikel is not None and restlaufzeit else 0) or 0
    grenze = timezone.localdate() + timedelta(days=tage)
    qs = qs.exclude(charge__gesperrt=True).exclude(charge__mhd__lt=grenze)
    return qs.order_by(F("charge__mhd").asc(nulls_last=True), F("charge__herstelldatum").asc(nulls_last=True),
                       F("charge__erstellt_am").asc(nulls_last=True), "pk")


def ausgeschlossen_hinweis(qs, artikel=None):
    """Hinweistext, wenn Bestand nur wegen Sperre/MHD nicht berücksichtigt wurde (für Fehlermeldungen)."""
    gesamt = qs.filter(menge__gt=0)
    if gesamt.filter(charge__gesperrt=True).exists():
        return " (gesperrte Chargen und Chargen mit zu kurzem MHD werden nicht berücksichtigt)"
    tage = (artikel.mindestrestlaufzeit_tage if artikel is not None else 0) or 0
    if gesamt.filter(charge__mhd__lt=timezone.localdate() + timedelta(days=tage)).exists():
        return " (Chargen mit abgelaufenem bzw. zu kurzem MHD werden nicht berücksichtigt)"
    return ""


# ---------------------------------------------------------------- Sperre

def sperren(charge, grund, benutzer=None):
    """Sperrt eine Charge (Qualität). Der Bestand bleibt unverändert, Entnahmen aus dem freien Bestand sind
    danach nicht mehr möglich. Jede Sperre wird unveränderlich protokolliert."""
    grund = (grund or "").strip()
    if not grund:
        raise LagerFehler("Bitte einen Sperrgrund angeben.")
    with transaction.atomic():
        c = Charge.objects.select_for_update().get(pk=charge.pk)
        if c.gesperrt:
            raise LagerFehler(f"Charge {c.chargennummer} ist bereits gesperrt.")
        c.gesperrt, c.sperrgrund, c.gesperrt_am = True, grund[:300], timezone.now()
        c.gesperrt_von = benutzer if getattr(benutzer, "pk", None) else None
        c.save(update_fields=["gesperrt", "sperrgrund", "gesperrt_am", "gesperrt_von"])
        ChargenProtokoll.objects.create(charge=c, aktion=ChargenProtokoll.Aktion.GESPERRT, grund=grund[:300],
                                        benutzer=c.gesperrt_von)
    veroeffentlichen("charge.gesperrt", charge=c, grund=grund, benutzer=benutzer)
    return c


def entsperren(charge, grund, benutzer=None):
    grund = (grund or "").strip()
    if not grund:
        raise LagerFehler("Bitte einen Grund für die Freigabe angeben.")
    with transaction.atomic():
        c = Charge.objects.select_for_update().get(pk=charge.pk)
        if not c.gesperrt:
            raise LagerFehler(f"Charge {c.chargennummer} ist nicht gesperrt.")
        c.gesperrt, c.sperrgrund, c.gesperrt_am, c.gesperrt_von = False, "", None, None
        c.save(update_fields=["gesperrt", "sperrgrund", "gesperrt_am", "gesperrt_von"])
        ChargenProtokoll.objects.create(charge=c, aktion=ChargenProtokoll.Aktion.ENTSPERRT, grund=grund[:300],
                                        benutzer=benutzer if getattr(benutzer, "pk", None) else None)
    veroeffentlichen("charge.entsperrt", charge=c, grund=grund, benutzer=benutzer)
    return c


# ---------------------------------------------------------------- Rückverfolgung

MAX_TIEFE = 8  # Fertigungsstufen; schützt vor Endlosschleifen bei zirkulären Daten
ANDERE_ZUGAENGE_AUSSCHLUSS = ("wareneingang", "produktion", "lieferschein_storno")
ANDERE_ABGAENGE_AUSSCHLUSS = ("lieferschein", "produktion")


def _zeile(ebene, typ, text, url="", datum=None, menge=None, einheit="", charge=None, hinweis=""):
    symbole = {"charge": "bi-upc", "we": "bi-box-arrow-in-down", "fa": "bi-gear", "material": "bi-box",
               "lieferung": "bi-truck", "bestand": "bi-boxes", "bewegung": "bi-arrow-left-right"}
    return {"ebene": ebene, "einzug": ebene * 1.25, "typ": typ, "symbol": symbole.get(typ, "bi-dot"), "text": text,
            "url": url, "datum": datum, "menge": menge, "einheit": einheit, "charge": charge, "hinweis": hinweis}


def _url(name, pk):
    from django.urls import NoReverseMatch, reverse

    try:
        return reverse(name, args=[pk])
    except NoReverseMatch:
        return ""


def _charge_zeile(c, ebene, praefix=""):
    zusatz = []
    if c.mhd:
        zusatz.append(f"MHD {c.mhd:%d.%m.%Y}")
    if c.gesperrt:
        zusatz.append("GESPERRT")
    text = f"{praefix}{c.get_art_display()} {c.chargennummer} – {c.artikel.artikelnummer} {c.artikel.bezeichnung}"
    return _zeile(ebene, "charge", text, _url("lager:charge_detail", c.pk), charge=c, hinweis=" · ".join(zusatz))


def _material_je_charge(entnahmen):
    """Fasst Materialentnahmen je (Artikel, Charge) zusammen: [(Beispielentnahme, Summe)]."""
    gruppen = {}
    for e in entnahmen:
        schluessel = (e.artikel_id, e.charge_id)
        if schluessel in gruppen:
            gruppen[schluessel][1] += e.menge
        else:
            gruppen[schluessel] = [e, e.menge]
    return list(gruppen.values())


def rueckwaerts(charge):
    """Herkunft einer Charge: Wareneingang/Lieferant, bei Fertigungschargen der Fertigungsauftrag mit allen
    verbrauchten Materialchargen (rekursiv bis zum Lieferanten). Liefert Zeilen für eine eingerückte Baumansicht."""
    from apps.produktion.models import Fertigmeldung, Materialentnahme
    from apps.wareneingang.models import WEPosition

    from .models import Lagerbewegung

    zeilen, besucht = [], set()

    def herkunft(c, ebene, praefix=""):
        zeilen.append(_charge_zeile(c, ebene, praefix))
        if c.pk in besucht:
            zeilen[-1]["hinweis"] = "siehe oben"
            return
        besucht.add(c.pk)
        for wp in WEPosition.objects.filter(charge=c).select_related("wareneingang__lieferant", "artikel__einheit"):
            we = wp.wareneingang
            zeilen.append(_zeile(ebene + 1, "we", f"Wareneingang {we.nummer} – Lieferant {we.lieferant.name} "
                                                  f"(LS {we.lieferschein_nr})", _url("wareneingang:detail", we.pk),
                                 we.datum, wp.menge, wp.artikel.einheit.code,
                                 hinweis=f"Lieferantencharge {c.lieferantencharge}" if c.lieferantencharge else ""))
        auftraege = {}
        for fm in Fertigmeldung.objects.filter(charge=c).select_related("auftrag", "auftrag__artikel__einheit"):
            auftraege.setdefault(fm.auftrag_id, [fm.auftrag, 0])[1] += fm.menge
        for fa, menge in auftraege.values():
            zeilen.append(_zeile(ebene + 1, "fa", f"Gefertigt in Fertigungsauftrag {fa.nummer}",
                                 _url("produktion:detail", fa.pk), fa.abgeschlossen_am and fa.abgeschlossen_am.date(),
                                 menge, fa.artikel.einheit.code))
            if ebene >= MAX_TIEFE * 2:
                continue
            entnahmen = Materialentnahme.objects.filter(auftrag=fa).select_related(
                "artikel__einheit", "charge__artikel")
            for e, summe in _material_je_charge(entnahmen):
                if e.charge_id:
                    herkunft(e.charge, ebene + 2, praefix=f"Material ({summe.normalize():f} "
                                                          f"{e.artikel.einheit.code}): ")
                else:
                    zeilen.append(_zeile(ebene + 2, "material", f"Material ohne Charge: {e.artikel.artikelnummer} "
                                                                f"{e.artikel.bezeichnung}", menge=summe,
                                         einheit=e.artikel.einheit.code))
        andere = Lagerbewegung.objects.filter(charge=c, art=Lagerbewegung.Art.ZUGANG).exclude(
            quelle__in=ANDERE_ZUGAENGE_AUSSCHLUSS).select_related("artikel__einheit")
        for b in andere:
            zeilen.append(_zeile(ebene + 1, "bewegung", f"Zugang ({b.quelle}) {b.beleg_nummer or ''} {b.grund}".strip(),
                                 datum=b.buchungsdatum, menge=b.menge, einheit=b.artikel.einheit.code))

    herkunft(Charge.objects.select_related("artikel").get(pk=charge.pk), 0)
    return zeilen


def _vorwaerts(charge):
    """Gemeinsame Traversierung „vorwärts“: liefert (Zeilen, betroffene Chargen, Lieferpositionen, Bestände)."""
    from apps.produktion.models import Fertigmeldung, Materialentnahme
    from apps.vertrieb.models import LieferPosition, Lieferung

    from .models import Bestand, Lagerbewegung

    zeilen, besucht, chargen, lieferungen, bestaende = [], set(), [], [], []

    def verwendung(c, ebene, praefix=""):
        zeilen.append(_charge_zeile(c, ebene, praefix))
        if c.pk in besucht:
            zeilen[-1]["hinweis"] = "siehe oben"
            return
        besucht.add(c.pk)
        chargen.append(c)
        einheit = c.artikel.einheit.code
        for b in Bestand.objects.filter(charge=c, menge__gt=0).select_related("lagerort", "lagerplatz"):
            bestaende.append(b)
            ort = f"{b.lagerort.code}{'/' + b.lagerplatz.code if b.lagerplatz_id else ''}"
            zeilen.append(_zeile(ebene + 1, "bestand", f"Lagerbestand {ort}"
                                 f"{' (Sperrbestand)' if b.bestandsart == 'GESPERRT' else ''}",
                                 menge=b.menge, einheit=einheit))
        for lp in LieferPosition.objects.filter(charge=c, lagerbewegung__isnull=False).exclude(
                lieferung__status=Lieferung.Status.STORNIERT).select_related(
                "lieferung__beleg", "lieferung__auftrag__partner").order_by("lieferung__lieferdatum", "pk"):
            lf = lp.lieferung
            lieferungen.append(lp)
            zeilen.append(_zeile(ebene + 1, "lieferung", f"Lieferschein {lf.nummer} – Kunde "
                                 f"{lf.auftrag.partner.name} (Auftrag {lf.auftrag.nummer})",
                                 _url("vertrieb:lieferschein", lf.pk), lf.lieferdatum, lp.menge, einheit))
        auftraege = {}
        for e in Materialentnahme.objects.filter(charge=c).select_related("auftrag__artikel"):
            auftraege.setdefault(e.auftrag_id, [e.auftrag, 0])[1] += e.menge
        for fa, menge in auftraege.values():
            zeilen.append(_zeile(ebene + 1, "fa", f"Verbraucht in Fertigungsauftrag {fa.nummer} "
                                                  f"({fa.artikel.artikelnummer})", _url("produktion:detail", fa.pk),
                                 menge=menge, einheit=einheit))
            if ebene >= MAX_TIEFE * 2:
                continue
            erzeugt = {}
            for fm in Fertigmeldung.objects.filter(auftrag=fa, charge__isnull=False).select_related(
                    "charge__artikel__einheit"):
                erzeugt.setdefault(fm.charge_id, fm.charge)
            for fc in erzeugt.values():
                verwendung(fc, ebene + 2, praefix="Erzeugnis: ")
        andere = Lagerbewegung.objects.filter(charge=c, art=Lagerbewegung.Art.ABGANG).exclude(
            quelle__in=ANDERE_ABGAENGE_AUSSCHLUSS)
        for b in andere:
            zeilen.append(_zeile(ebene + 1, "bewegung", f"Abgang ({b.quelle}) {b.beleg_nummer or ''} {b.grund}".strip(),
                                 datum=b.buchungsdatum, menge=b.menge, einheit=einheit))

    verwendung(Charge.objects.select_related("artikel__einheit").get(pk=charge.pk), 0)
    return zeilen, chargen, lieferungen, bestaende


def vorwaerts(charge):
    """Verbleib einer Charge: Lagerbestände, Lieferscheine/Kunden und – über Materialentnahmen – die daraus
    gefertigten Chargen (rekursiv bis zum Kunden). Liefert Zeilen für eine eingerückte Baumansicht."""
    return _vorwaerts(charge)[0]


def rueckruf(charge):
    """Rückrufliste: alle Kunden-Lieferungen und Lagerbestände der Charge und aller daraus gefertigten Chargen."""
    _, chargen, lieferungen, bestaende = _vorwaerts(charge)
    kunden = []
    for lp in lieferungen:
        lf, c = lp.lieferung, lp.charge
        partner = lf.auftrag.partner
        kunden.append({
            "kunde": partner.name, "kundennummer": partner.nummer, "empfaenger": lf.name,
            "anschrift": f"{lf.strasse}, {lf.plz} {lf.ort}".strip(", "), "lieferschein": lf.nummer,
            "lieferdatum": lf.lieferdatum, "auftrag": lf.auftrag.nummer, "artikel": c.artikel.artikelnummer,
            "bezeichnung": c.artikel.bezeichnung, "charge": c.chargennummer, "menge": lp.menge,
            "einheit": c.artikel.einheit.code, "lieferung_pk": lf.pk})
    lager = [{"lagerort": b.lagerort.code, "lagerplatz": b.lagerplatz.code if b.lagerplatz_id else "",
              "artikel": b.charge.artikel.artikelnummer, "bezeichnung": b.charge.artikel.bezeichnung,
              "charge": b.charge.chargennummer, "gesperrt": b.charge.gesperrt,
              "bestandsart": b.get_bestandsart_display(), "menge": b.menge, "einheit": b.charge.artikel.einheit.code}
             for b in bestaende]
    return {"charge": charge, "chargen": chargen, "kunden": kunden, "lager": lager,
            "anzahl_kunden": len({k["kundennummer"] for k in kunden}), "erstellt": timezone.now()}


def rueckruf_csv(daten):
    """CSV der Rückrufliste (Semikolon, Dezimalkomma, UTF-8 mit BOM – Excel-tauglich)."""
    import csv
    import io

    def z(wert):
        return f"{wert.normalize():f}".replace(".", ",") if wert is not None else ""

    puffer = io.StringIO()
    puffer.write("\ufeff")
    w = csv.writer(puffer, delimiter=";")
    w.writerow(["Typ", "Kundennr.", "Kunde", "Empfänger", "Anschrift", "Lieferschein", "Lieferdatum", "Auftrag",
                "Lagerort", "Artikel", "Bezeichnung", "Charge/Seriennr.", "Menge", "Einheit"])
    for k in daten["kunden"]:
        w.writerow(["Kunde", k["kundennummer"], k["kunde"], k["empfaenger"], k["anschrift"], k["lieferschein"],
                    f"{k['lieferdatum']:%d.%m.%Y}", k["auftrag"], "", k["artikel"], k["bezeichnung"], k["charge"],
                    z(k["menge"]), k["einheit"]])
    for b in daten["lager"]:
        ort = b["lagerort"] + (f"/{b['lagerplatz']}" if b["lagerplatz"] else "")
        w.writerow(["Lager", "", "", "", "", "", "", "", f"{ort} ({b['bestandsart']})", b["artikel"],
                    b["bezeichnung"], b["charge"], z(b["menge"]), b["einheit"]])
    return puffer.getvalue()


def rueckruf_pdf(daten):
    from django.conf import settings
    from django.template.loader import get_template
    from weasyprint import HTML

    from apps.core.models import Mandant

    html = get_template("lager/pdf/rueckruf.html").render({**daten, "mandant": Mandant.aktuell()})
    return HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()
