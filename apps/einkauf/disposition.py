"""Disposition und Bestellvorschläge (Feature 12).

Je Einkaufsartikel (aktiver Artikel mit Lagerdaten, keine Eigenfertigung) wird gerechnet:

* **Verfügbar** = freier Bestand − Reservierung (offene Auftragsmengen) − offener FA-Materialbedarf
  − Stücklistenbedarf (offene Aufträge für Eigenfertigungsartikel ohne Fertigungsauftrag) + offene Bestellungen
  (inkl. Bestellentwürfe, damit übernommene Vorschläge nicht doppelt bestellt werden).
* **Bedarf in der Wiederbeschaffungszeit (WBZ)** = Prognose-Tagesbedarf × WBZ.
* **Auslöseschwelle** = max(Meldebestand, Sicherheitsbestand + Bedarf in WBZ). Sicherheitsbestand = Mindestbestand
  der Lagerdaten. Ein Vorschlag entsteht, wenn *Verfügbar* < Auslöseschwelle.
* **Zielbestand** = max(Meldebestand, Sicherheitsbestand + Tagesbedarf × (WBZ + Reichweite)).
* **Menge** = Zielbestand − Verfügbar, mindestens Losgröße (Standard-Bestellmenge der Lagerdaten) und
  Mindestbestellmenge des Lieferanten, aufgerundet auf dessen Verpackungseinheit.
* **Kritisch**, wenn Verfügbar bereits unter dem Sicherheitsbestand liegt.

Ein Lauf ersetzt die offenen (unbearbeiteten) Vorschläge; geänderte Vorschläge bleiben stehen, verworfene sperren
den Artikel für ``ERP_FORECAST_VERWERFEN_TAGE`` Tage. Übernahme erzeugt Bestellentwürfe je Lieferant (ohne
Nummer – die Bestellnummer wird wie bisher erst bei der Freigabe vergeben).
"""
import time
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Sum, Value
from django.db.models.functions import Greatest
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.permissions import hat_recht

from . import katalog, prognose
from .models import (
    Bestellung, BestellPosition, Bestellvorschlag, BestellvorschlagProtokoll, EinkaufFehler, Prognose,
    Prognoselauf,
)
from .services import _benutzer, offene_bestellmengen, position_vorbelegen

V = Bestellvorschlag.Status
NULL = Decimal(0)
DREI = Decimal("0.001")


def _z(wert):
    """Zahl für die Begründung im deutschen Format ohne überflüssige Nachkommastellen."""
    d = Decimal(wert or 0).quantize(DREI)
    text = format(d.normalize(), "f") if d == d.to_integral() else format(d, "f").rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _recht(benutzer, aktion):
    if not hat_recht(benutzer, "einkauf", aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „einkauf“.")


# ---------------------------------------------------------------- Datengrundlage (mengenunabhängige Abfragen)

def kandidaten(artikel_ids=None):
    """Lagerdaten aller dispositionsrelevanten Artikel (aktiv, Disposition nicht abgeschaltet)."""
    from apps.lager.models import ArtikelLager

    qs = (ArtikelLager.objects.filter(artikel__aktiv=True)
          .exclude(artikel__prognoseeinstellung__aktiv=False)
          .select_related("artikel", "artikel__einheit", "bevorzugter_lieferant", "standard_lagerort")
          .order_by("artikel__artikelnummer"))
    if artikel_ids:
        qs = qs.filter(artikel_id__in=list(artikel_ids))
    return list(qs)


def eigenfertigung_ids(artikel_ids=None):
    """Artikel mit aktiver Stückliste und aktivem Arbeitsplan (wie ``produktion.services.ist_eigenfertigung``)."""
    from apps.stammdaten.models import Arbeitsplan, Stueckliste

    stl = Stueckliste.objects.filter(aktiv=True)
    ap = Arbeitsplan.objects.filter(aktiv=True)
    if artikel_ids is not None:
        stl, ap = stl.filter(artikel_id__in=list(artikel_ids)), ap.filter(artikel_id__in=list(artikel_ids))
    return set(stl.values_list("artikel_id", flat=True)) & set(ap.values_list("artikel_id", flat=True))


def freie_bestaende():
    from apps.lager.models import Bestand, Bestandsart

    return defaultdict(Decimal, Bestand.objects.filter(bestandsart=Bestandsart.FREI).values("artikel")
                       .annotate(s=Sum("menge")).values_list("artikel", "s").order_by())


def reservierungen():
    """Offene Auftragsmengen je Artikel (Reservierung = Bruttobedarf aus Kundenaufträgen)."""
    from apps.vertrieb.models import Auftrag, AuftragPosition

    werte = defaultdict(Decimal)
    offen = ExpressionWrapper(Greatest(F("menge") - F("menge_geliefert"), Value(NULL)),
                              output_field=DecimalField(max_digits=14, decimal_places=3))
    for z in (AuftragPosition.objects.filter(auftrag__status__in=Auftrag.OFFENE_STATI)
              .values("artikel").annotate(s=Sum(offen)).order_by()):
        werte[z["artikel"]] += z["s"] or NULL
    return werte


def fa_materialbedarf():
    """Offener Materialbedarf je Artikel aus Fertigungsaufträgen (freigegeben/in Arbeit: Auftragsmaterial;
    Entwürfe: erste Stücklistenebene)."""
    from apps.produktion.models import FAMaterial, Fertigungsauftrag
    from apps.produktion.services import materialbedarf

    werte = defaultdict(Decimal)
    offen = ExpressionWrapper(Greatest(F("soll_menge") - F("entnommen_menge"), Value(NULL)),
                              output_field=DecimalField(max_digits=14, decimal_places=3))
    for z in (FAMaterial.objects.filter(auftrag__status__in=Fertigungsauftrag.OFFENE_STATI)
              .values("artikel").annotate(s=Sum(offen)).order_by()):
        werte[z["artikel"]] += z["s"] or NULL
    for fa in Fertigungsauftrag.objects.filter(status=Fertigungsauftrag.Status.ENTWURF).select_related("stueckliste"):
        for artikel, menge in materialbedarf(fa):
            werte[artikel.pk] += menge
    return werte


def stuecklistenbedarf(frei, eigen):
    """Bedarf der untersten Stücklistenebene für offene Auftragsmengen von Eigenfertigungsartikeln, die noch nicht
    durch Fertigungsaufträge oder Bestand gedeckt sind."""
    from apps.produktion.models import Fertigungsauftrag
    from apps.stammdaten.models import Artikel
    from apps.vertrieb.models import Auftrag, AuftragPosition

    werte = defaultdict(Decimal)
    if not eigen:
        return werte
    offen_auftraege = defaultdict(Decimal)
    for p in (AuftragPosition.objects.filter(auftrag__status__in=Auftrag.OFFENE_STATI, artikel_id__in=eigen,
                                             fertigungsauftrag__isnull=True)
              .only("artikel_id", "menge", "menge_geliefert")):
        offen_auftraege[p.artikel_id] += p.offen_liefern
    if not offen_auftraege:
        return werte
    in_fertigung = defaultdict(Decimal)
    for z in (Fertigungsauftrag.objects.filter(
            artikel_id__in=list(offen_auftraege),
            status__in=[Fertigungsauftrag.Status.ENTWURF, *Fertigungsauftrag.OFFENE_STATI])
            .values("artikel").annotate(m=Sum("menge"), g=Sum("gut_menge")).order_by()):
        in_fertigung[z["artikel"]] += max((z["m"] or NULL) - (z["g"] or NULL), NULL)
    for artikel in Artikel.objects.filter(pk__in=list(offen_auftraege)):
        netto = offen_auftraege[artikel.pk] - frei.get(artikel.pk, NULL) - in_fertigung[artikel.pk]
        stl = artikel.aktive_stueckliste
        if netto > 0 and stl:
            for komponente, menge in stl.rohstoffbedarf(netto).items():
                werte[komponente.pk] += menge
    return werte


# ---------------------------------------------------------------- Rechnung je Artikel

def rechnen(ld, *, frei, reserviert, fa, stl, bestellt, tagesbedarf, eintrag, heute=None, reichweite=None):
    """Dispositionsrechnung für einen Artikel. Liefert ``None`` (kein Bedarf) oder ein Dict mit Menge,
    Terminen, Kennzeichen und den Rechenwerten für die Begründung."""
    heute = heute or timezone.localdate()
    reichweite = settings.ERP_FORECAST_REICHWEITE_TAGE if reichweite is None else reichweite
    tagesbedarf = Decimal(str(tagesbedarf or 0))
    wbz = ld.wiederbeschaffungszeit_tage or (eintrag.lieferzeit_tage if eintrag else 0)
    sicherheit, melde = ld.mindestbestand, ld.meldebestand
    verfuegbar = frei - reserviert - fa - stl + bestellt
    bedarf_wbz = (tagesbedarf * wbz).quantize(DREI)
    schwelle = max(melde, sicherheit + bedarf_wbz)
    if verfuegbar >= schwelle:
        return None
    ziel = max(melde, sicherheit + (tagesbedarf * (wbz + reichweite)).quantize(DREI))
    netto = max(ziel - verfuegbar, NULL)
    if netto <= 0:
        return None
    mindest = eintrag.in_lagereinheit(eintrag.mindestmenge) if eintrag and eintrag.mindestmenge else NULL
    menge = max(netto, ld.bestellmenge, mindest)
    if eintrag:
        menge = katalog.menge_runden(eintrag, menge)
    menge = Decimal(menge).quantize(DREI, ROUND_CEILING)
    if tagesbedarf > 0 and verfuegbar > sicherheit:
        bedarfstermin = heute + timedelta(days=int((verfuegbar - sicherheit) / tagesbedarf))
    else:
        bedarfstermin = heute
    werte = {
        "frei": frei, "reserviert": reserviert, "fa_bedarf": fa, "stueckliste": stl, "bestellt": bestellt,
        "verfuegbar": verfuegbar, "sicherheitsbestand": sicherheit, "meldebestand": melde, "wbz_tage": wbz,
        "reichweite_tage": reichweite, "tagesbedarf": tagesbedarf.quantize(Decimal("0.0001")),
        "bedarf_wbz": bedarf_wbz, "ausloeseschwelle": schwelle, "zielbestand": ziel, "netto": netto,
        "losgroesse": ld.bestellmenge, "mindestmenge": mindest,
        "verpackungseinheit": eintrag.in_lagereinheit(eintrag.verpackungseinheit)
        if eintrag and eintrag.verpackungseinheit else NULL,
    }
    return {"menge": menge, "netto": netto, "kritisch": verfuegbar < sicherheit, "bedarfstermin": bedarfstermin,
            "liefertermin": heute + timedelta(days=wbz), "werte": werte}


def begruendung(w, einheit=""):
    e = f" {einheit}" if einheit else ""
    teile = [f"frei {_z(w['frei'])}"]
    for schluessel, text, zeichen in (("reserviert", "reserviert (Aufträge)", "−"), ("fa_bedarf", "FA-Material", "−"),
                                      ("stueckliste", "Stücklistenbedarf", "−"), ("bestellt", "bestellt", "+")):
        if w[schluessel]:
            teile.append(f"{zeichen} {text} {_z(w[schluessel])}")
    saetze = [f"Verfügbar {_z(w['verfuegbar'])}{e} ({' '.join(teile)}) liegt unter der Auslöseschwelle "
              f"{_z(w['ausloeseschwelle'])}{e} (Meldebestand {_z(w['meldebestand'])}; Sicherheitsbestand "
              f"{_z(w['sicherheitsbestand'])} + Prognosebedarf {_z(w['bedarf_wbz'])} in {w['wbz_tage']} Tagen WBZ)."]
    saetze.append(f"Zielbestand {_z(w['zielbestand'])}{e} (Reichweite WBZ + {w['reichweite_tage']} Tage bei "
                  f"{_z(w['tagesbedarf'])}/Tag) → Nettobedarf {_z(w['netto'])}{e}.")
    regeln = [f"Losgröße {_z(w['losgroesse'])}" if w["losgroesse"] else "",
              f"Mindestbestellmenge {_z(w['mindestmenge'])}" if w["mindestmenge"] else "",
              f"Verpackungseinheit {_z(w['verpackungseinheit'])}" if w["verpackungseinheit"] else ""]
    regeln = [r for r in regeln if r]
    if regeln:
        saetze.append("Berücksichtigt: " + ", ".join(regeln) + ".")
    if w["verfuegbar"] < w["sicherheitsbestand"]:
        saetze.append("Kritisch: Sicherheitsbestand bereits unterschritten.")
    return " ".join(saetze)


def _json(werte):
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in werte.items()}


# ---------------------------------------------------------------- Prognoselauf

def anzahl_artikel():
    from apps.lager.models import ArtikelLager

    return ArtikelLager.objects.filter(artikel__aktiv=True).exclude(artikel__prognoseeinstellung__aktiv=False).count()


def lauf(benutzer=None, artikel_ids=None, quelle=Prognoselauf.Quelle.OBERFLAECHE, fortschritt=None, heute=None):
    """Berechnet Prognosen und Bestellvorschläge. ``artikel_ids`` begrenzt den Lauf (sonst alle Artikel)."""
    start = time.monotonic()
    heute = heute or timezone.localdate()
    melden = fortschritt or (lambda p, t="": None)
    lagerdaten = kandidaten(artikel_ids)
    ids = [ld.artikel_id for ld in lagerdaten]
    melden(5, f"{len(ids)} Artikel – Verbrauchshistorie wird gelesen")
    prognosen = prognose.fuer_artikel(ids, heute)
    melden(35, "Bedarfe aus Aufträgen, Fertigung und Bestellungen")
    eigen = eigenfertigung_ids()
    frei, reserviert, fa = freie_bestaende(), reservierungen(), fa_materialbedarf()
    stl, bestellt = stuecklistenbedarf(frei, eigen), offene_bestellmengen()
    sperrgrenze = timezone.now() - timedelta(days=settings.ERP_FORECAST_VERWERFEN_TAGE)
    gesperrt = set(Bestellvorschlag.objects.filter(artikel_id__in=ids).filter(
        status__in=[V.GEAENDERT]).values_list("artikel_id", flat=True))
    gesperrt |= set(Bestellvorschlag.objects.filter(artikel_id__in=ids, status=V.VERWORFEN,
                                                    bearbeitet_am__gte=sperrgrenze).values_list("artikel_id", flat=True))
    with transaction.atomic():
        lauf_obj = Prognoselauf.objects.create(gestartet_von=_benutzer(benutzer), quelle=quelle,
                                               artikel_anzahl=len(ids))
        Prognose.objects.filter(artikel_id__in=ids).delete()
        Prognose.objects.bulk_create([Prognose(
            artikel_id=a, lauf=lauf_obj, methode=p["methode"],
            mape=None if p["mape"] is None else prognose.dezimal(p["mape"], "0.1"), vergleich=p["vergleich"],
            historie=p["historie"], werte=p["werte"], monatsbedarf=prognose.dezimal(p["monatsbedarf"]),
            tagesbedarf=prognose.dezimal(p["tagesbedarf"], "0.0001")) for a, p in prognosen.items()])
        Bestellvorschlag.objects.filter(artikel_id__in=ids, status=V.OFFEN).delete()
        neu = []
        for i, ld in enumerate(lagerdaten, start=1):
            if i % 50 == 0:
                melden(40 + int(55 * i / max(len(lagerdaten), 1)), f"Disposition {i} von {len(lagerdaten)}")
            a = ld.artikel_id
            if a in eigen or a in gesperrt:
                continue
            tagesbedarf = prognosen[a]["tagesbedarf"]
            r, f, s, b = reserviert.get(a, NULL), fa.get(a, NULL), stl.get(a, NULL), bestellt.get(a, NULL)
            fr = frei.get(a, NULL)
            # Schnellprüfung ohne Katalogzugriff: ohne Bedarf, Melde- und Sicherheitsbestand kein Vorschlag
            if not (tagesbedarf or r or f or s or ld.meldebestand or ld.mindestbestand) and fr + b >= 0:
                continue
            lieferant = ld.bevorzugter_lieferant or katalog.hauptlieferant(ld.artikel, heute)
            eintrag = katalog.eintrag_fuer(lieferant, ld.artikel, heute)
            erg = rechnen(ld, frei=fr, reserviert=r, fa=f, stl=s, bestellt=b, tagesbedarf=tagesbedarf,
                          eintrag=eintrag, heute=heute)
            if erg is None:
                continue
            if eintrag and eintrag.waehrung == katalog.BESTELLWAEHRUNG:
                preis = eintrag.preis_je_lagereinheit(erg["menge"])
            else:
                preis = ld.artikel.einkaufspreis or None
            w = {**erg["werte"], "methode": prognosen[a]["methode"], "mape": prognosen[a]["mape"] and
                 round(prognosen[a]["mape"], 1), "lieferant_quelle": (
                     "Lagerdaten" if ld.bevorzugter_lieferant else "Hauptlieferant" if lieferant else "")}
            text = begruendung(erg["werte"], ld.artikel.einheit.code)
            if not lieferant:
                text += " Kein bevorzugter Lieferant und kein Hauptlieferant hinterlegt – bitte Lieferant wählen."
            neu.append(Bestellvorschlag(
                lauf=lauf_obj, artikel_id=a, lieferant=lieferant, menge=erg["menge"], menge_berechnet=erg["menge"],
                einzelpreis=preis, bedarfstermin=erg["bedarfstermin"],
                liefertermin=(heute + timedelta(days=eintrag.lieferzeit_tage)
                              if eintrag and eintrag.lieferzeit_tage and not ld.wiederbeschaffungszeit_tage
                              else erg["liefertermin"]),
                kritisch=erg["kritisch"], begruendung=text, details=_json(w)))
        Bestellvorschlag.objects.bulk_create(neu)
        lauf_obj.vorschlaege_anzahl = len(neu)
        lauf_obj.beendet_am = timezone.now()
        lauf_obj.dauer_sekunden = Decimal(str(round(time.monotonic() - start, 2)))
        kritisch = sum(1 for v in neu if v.kritisch)
        lauf_obj.meldung = (f"Prognoselauf: {len(ids)} Artikel prognostiziert, {len(neu)} Bestellvorschläge "
                            f"({kritisch} kritisch).")
        lauf_obj.save()
    melden(100, lauf_obj.meldung)
    veroeffentlichen("einkauf.prognoselauf", lauf=lauf_obj, benutzer=benutzer)
    return lauf_obj


# ---------------------------------------------------------------- Benutzeraktionen (mit Rechteprüfung und Protokoll)

def _stand(v):
    # feste Nachkommastellen, damit 12 und 12,000 als gleich gelten (kein Scheinprotokoll ohne Änderung)
    return {"menge": f"{Decimal(v.menge):.3f}", "lieferant": v.lieferant_id,
            "einzelpreis": None if v.einzelpreis is None else f"{Decimal(v.einzelpreis):.4f}", "status": v.status}


def _gesperrt(pk):
    v = Bestellvorschlag.objects.select_for_update(of=("self",)).select_related("artikel", "lieferant").get(pk=pk)
    if not v.ist_bearbeitbar:
        raise EinkaufFehler(f"Der Vorschlag für {v.artikel.artikelnummer} ist bereits "
                            f"{v.get_status_display().lower()}.")
    return v


def aendern(vorschlag, benutzer, menge=None, lieferant=None, einzelpreis=None, text=""):
    """Ändert Menge, Lieferant und/oder Preis eines offenen Vorschlags (Recht „aendern“)."""
    _recht(benutzer, "aendern")
    with transaction.atomic():
        v = _gesperrt(vorschlag.pk)
        vorher = _stand(v)
        if menge is not None:
            menge = Decimal(menge)
            if menge <= 0:
                raise EinkaufFehler("Die Menge muss größer als 0 sein.")
            v.menge = menge
        if lieferant is not None:
            if not lieferant.ist_lieferant:
                raise EinkaufFehler(f"{lieferant} ist nicht als Lieferant gekennzeichnet.")
            if lieferant.pk != v.lieferant_id:
                v.lieferant = lieferant
                eintrag = katalog.eintrag_fuer(lieferant, v.artikel)
                if einzelpreis is None and eintrag and eintrag.waehrung == katalog.BESTELLWAEHRUNG:
                    v.einzelpreis = eintrag.preis_je_lagereinheit(v.menge)
        if einzelpreis is not None:
            if Decimal(einzelpreis) < 0:
                raise EinkaufFehler("Der Einzelpreis darf nicht negativ sein.")
            v.einzelpreis = Decimal(einzelpreis)
        nachher = _stand(v)
        if nachher == vorher:
            return v
        v.status, v.bearbeitet_von, v.bearbeitet_am = V.GEAENDERT, _benutzer(benutzer), timezone.now()
        v.save()
        BestellvorschlagProtokoll.objects.create(vorschlag=v, benutzer=_benutzer(benutzer),
                                                 aktion=BestellvorschlagProtokoll.Aktion.GEAENDERT,
                                                 vorher=vorher, nachher=_stand(v), text=text[:300])
    return v


def verwerfen(vorschlaege, benutzer, grund):
    """Verwirft offene Vorschläge (Recht „aendern“, Grund Pflicht). Liefert die Anzahl."""
    _recht(benutzer, "aendern")
    grund = (grund or "").strip()
    if not grund:
        raise EinkaufFehler("Bitte einen Grund für das Verwerfen angeben.")
    anzahl = 0
    with transaction.atomic():
        for vorschlag in vorschlaege:
            v = _gesperrt(vorschlag.pk)
            vorher = _stand(v)
            v.status, v.verwerfgrund = V.VERWORFEN, grund[:300]
            v.bearbeitet_von, v.bearbeitet_am = _benutzer(benutzer), timezone.now()
            v.save()
            BestellvorschlagProtokoll.objects.create(vorschlag=v, benutzer=_benutzer(benutzer),
                                                     aktion=BestellvorschlagProtokoll.Aktion.VERWORFEN,
                                                     vorher=vorher, nachher=_stand(v), text=grund[:300])
            anzahl += 1
    return anzahl


def uebernehmen(vorschlaege, benutzer):
    """Übernimmt Vorschläge in Bestellentwürfe – ein Entwurf je Lieferant (Recht „anlegen“).

    Liefert (bestellungen, übersprungen); übersprungen werden Vorschläge ohne Lieferant.
    """
    _recht(benutzer, "anlegen")
    gruppen, uebersprungen, bestellungen = defaultdict(list), [], []
    with transaction.atomic():
        for vorschlag in sorted(vorschlaege, key=lambda x: x.pk):
            v = _gesperrt(vorschlag.pk)
            if v.lieferant_id is None:
                uebersprungen.append(v)
            else:
                gruppen[v.lieferant].append(v)
        if not gruppen:
            raise EinkaufFehler("Keiner der ausgewählten Vorschläge hat einen Lieferanten – bitte zuerst ändern.")
        from apps.lager.models import ArtikelLager

        lagerorte = dict(ArtikelLager.objects.filter(artikel_id__in=[v.artikel_id for g in gruppen.values()
                                                                     for v in g])
                         .values_list("artikel_id", "standard_lagerort_id"))
        jetzt = timezone.now()
        for lieferant, liste in sorted(gruppen.items(), key=lambda g: g[0].name):
            b = Bestellung.objects.create(
                lieferant=lieferant, zahlungsbedingung=lieferant.zahlungsbedingung,
                lieferort_id=next((lagerorte.get(v.artikel_id) for v in liste if lagerorte.get(v.artikel_id)), None),
                kopftext=f"Bestellvorschlag aus Disposition/Prognose vom {timezone.localdate():%d.%m.%Y}",
                erstellt_von=_benutzer(benutzer))
            for i, v in enumerate(liste, start=1):
                pos = position_vorbelegen(BestellPosition(
                    bestellung=b, position=i * 10, artikel=v.artikel, menge=v.menge, liefertermin=v.liefertermin,
                    einzelpreis=v.einzelpreis, steuersatz=None))
                pos.save()
                vorher = _stand(v)
                v.status, v.bestellposition = V.UEBERNOMMEN, pos
                v.bearbeitet_von, v.bearbeitet_am = _benutzer(benutzer), jetzt
                v.save(update_fields=["status", "bestellposition", "bearbeitet_von", "bearbeitet_am"])
                BestellvorschlagProtokoll.objects.create(
                    vorschlag=v, benutzer=_benutzer(benutzer), aktion=BestellvorschlagProtokoll.Aktion.UEBERNOMMEN,
                    vorher=vorher, nachher={**_stand(v), "bestellung": b.pk, "position": pos.pk},
                    text=f"Bestellentwurf #{b.pk} bei {lieferant.name}")
            b.berechne_summen()
            b.save()
            bestellungen.append(b)
    for b in bestellungen:
        veroeffentlichen("einkauf.vorschlag_uebernommen", bestellung=b, benutzer=benutzer)
    return bestellungen, uebersprungen
