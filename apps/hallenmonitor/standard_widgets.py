"""Mitgelieferte Hallenmonitor-Widgets (P6 A2).

Alle Widgets lesen ausschließlich ERP-Daten (Rückmeldungen, Aufträge, Lager, Instandhaltung, Prüfmittel) – der
Monitor ist ohne Maschinenanbindung voll nutzbar. Personenbezogene Daten (Mitarbeiter, Melder, Zuständige) werden
weder abgefragt noch angezeigt; es gibt keinen personenbezogenen Leistungsgrad.

Abfragen, die mehrere Widgets brauchen (laufende/nächste Arbeitsgänge), laufen über ``kontext.einmal()`` nur einmal
je Aktualisierung. Kennzahlen kommen ausschließlich aus der Kennzahlenbibliothek (``apps.kennzahlen``).
"""
from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Max, Q, Sum

from apps.core.permissions import hat_recht
from apps.kennzahlen import formeln
from apps.kennzahlen import registry as kennzahlen
from apps.kennzahlen.filter import KennzahlFilter

from .widgets import Parameter, monitor_widget

#: Obergrenze der gemeinsam geladenen Arbeitsgänge (die Widgets zeigen davon höchstens ``anzahl``)
MAX_ZEILEN = 20
NULL = Decimal(0)


def _max(*werte):
    werte = [w for w in werte if w is not None]
    return max(werte) if werte else None


# ------------------------------------------------------------------ gemeinsame Abfragen

def laufende_arbeitsgaenge(k):
    """Arbeitsgänge mit Status „läuft“/„unterbrochen“ an den Arbeitsplätzen der Linie (Auftrag offen)."""
    from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag

    def laden():
        return list(
            FAArbeitsgang.objects.filter(
                arbeitsplatz_id__in=k.arbeitsplatz_ids,
                status__in=[FAArbeitsgang.Status.LAEUFT, FAArbeitsgang.Status.UNTERBROCHEN],
                auftrag__status__in=Fertigungsauftrag.OFFENE_STATI)
            .select_related("auftrag__artikel", "arbeitsplatz")
            .annotate(letzte_rueckmeldung=Max("rueckmeldungen__zeitpunkt"))
            .order_by("arbeitsplatz__code", "plan_start", "auftrag__termin", "pk")[:MAX_ZEILEN])
    return k.einmal("laufend", laden)


def naechste_arbeitsgaenge(k):
    """Offene Arbeitsgänge offener Aufträge im Vorschauzeitraum (geplanter Start bzw. Endtermin), nach Plan sortiert."""
    from django.db.models import F

    from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag

    def laden():
        grenze_tag = k.heute + timedelta(days=k.horizont_tage)
        im_horizont = (Q(plan_start__date__lte=grenze_tag)
                       | Q(plan_start__isnull=True, auftrag__termin__lte=grenze_tag)
                       | Q(plan_start__isnull=True, auftrag__termin__isnull=True))
        return list(
            FAArbeitsgang.objects.filter(
                im_horizont, arbeitsplatz_id__in=k.arbeitsplatz_ids, status=FAArbeitsgang.Status.OFFEN,
                auftrag__status__in=Fertigungsauftrag.OFFENE_STATI)
            .select_related("auftrag__artikel__einheit", "arbeitsplatz")
            .order_by(F("plan_start").asc(nulls_last=True), F("auftrag__termin").asc(nulls_last=True),
                      "auftrag__nummer", "position")[:MAX_ZEILEN])
    return k.einmal("naechste", laden)


def _fortschritt(ag):
    """Fortschritt eines Arbeitsgangs: Formel der Kennzahlenbibliothek (Gutmenge AG / Auftragsmenge)."""
    wert = formeln.fortschritt(ag.gut_menge, ag.auftrag.menge)
    return None if wert is None else int(wert)


# ------------------------------------------------------------------ Widgets

@monitor_widget(
    "laufender_auftrag", "Laufende Aufträge", template="hallenmonitor/widgets/laufender_auftrag.html",
    beschreibung="Laufende bzw. unterbrochene Arbeitsgänge je Arbeitsplatz: Soll-/Ist-Menge, Ausschuss, Fortschritt "
                 "und Termin. Datenquelle: Rückmeldungen (BDE/Terminal oder manuell).",
    icon="bi-play-circle", breite=2,
    parameter=(Parameter("anzahl", "Anzahl Zeilen", standard=4, minimum=1, maximum=MAX_ZEILEN),
               Parameter("warnung_ausschuss_prozent", "Warnung ab Ausschussanteil (%)", "dezimal", standard=5,
                         minimum=0, maximum=100,
                         hilfe="Zeile wird markiert, wenn Ausschuss / (Gut + Ausschuss) diesen Wert übersteigt.")),
)
def laufender_auftrag(k, e):
    zeilen = []
    for ag in laufende_arbeitsgaenge(k)[:e["anzahl"]]:
        gesamt = ag.gut_menge + ag.ausschuss_menge
        ausschuss = formeln.quote(ag.ausschuss_menge, gesamt)   # None ohne Rückmeldung – nicht 0
        zeilen.append({
            "ag": ag, "fa": ag.auftrag, "soll": ag.auftrag.menge, "ist": ag.gut_menge if gesamt else None,
            "ausschuss": ag.ausschuss_menge if gesamt else None, "fortschritt": _fortschritt(ag) if gesamt else None,
            "ausschuss_prozent": formeln.runden(ausschuss, 1),
            "warnung": ausschuss is not None and ausschuss > Decimal(str(e["warnung_ausschuss_prozent"])),
            "ueberfaellig": ag.auftrag.ueberfaellig, "unterbrochen": ag.status == ag.Status.UNTERBROCHEN,
        })
    return {"zeilen": zeilen, "datenstand": _max(*(z["ag"].letzte_rueckmeldung for z in zeilen))}


@monitor_widget(
    "naechste_auftraege", "Nächste Aufträge", template="hallenmonitor/widgets/naechste_auftraege.html",
    beschreibung="Als Nächstes anstehende Arbeitsgänge im Vorschauzeitraum (Reihenfolge der Kapazitätsplanung, "
                 "sonst Endtermin).",
    icon="bi-skip-forward-circle",
    parameter=(Parameter("anzahl", "Anzahl Zeilen", standard=5, minimum=1, maximum=MAX_ZEILEN),),
)
def naechste_auftraege(k, e):
    return {"zeilen": naechste_arbeitsgaenge(k)[:e["anzahl"]]}


@monitor_widget(
    "materialhinweise", "Materialhinweise", template="hallenmonitor/widgets/materialhinweise.html",
    beschreibung="Fehlendes oder knappes Material für laufende und nächste Aufträge: offener Bedarf gegen freien "
                 "Lagerbestand (Bedarf in Reihenfolge der Aufträge kumuliert).",
    icon="bi-box-seam", module=("produktion", "lager"),
    parameter=(Parameter("nur_fehlteile", "Nur Fehlteile anzeigen", "janein", standard=False,
                         hilfe="Aus: auch knappe Positionen (Bestand reicht, Reserve unter Schwelle)."),
               Parameter("reserve_prozent", "Knapp unter Reserve (%)", "dezimal", standard=10, minimum=0,
                         maximum=500, hilfe="Knapp, wenn freier Bestand nach Abzug des Bedarfs unter diesem "
                                            "Anteil des Bedarfs liegt."),
               Parameter("anzahl", "Anzahl Zeilen", standard=6, minimum=1, maximum=30)),
)
def materialhinweise(k, e):
    from apps.lager.models import Bestand, Bestandsart
    from apps.produktion.models import FAMaterial

    auftraege = list(OrderedDict.fromkeys(ag.auftrag_id for ag in laufende_arbeitsgaenge(k)
                                          + naechste_arbeitsgaenge(k)))
    if not auftraege:
        return {"zeilen": [], "auftraege": 0}
    positionen = [m for m in FAMaterial.objects.filter(auftrag_id__in=auftraege).select_related("artikel", "auftrag")
                  if m.offen_menge > 0]
    positionen.sort(key=lambda m: (auftraege.index(m.auftrag_id), m.position))
    bestand = {z["artikel"]: z for z in Bestand.objects.filter(
        artikel_id__in={m.artikel_id for m in positionen}, bestandsart=Bestandsart.FREI)
        .values("artikel").annotate(menge=Sum("menge"), stand=Max("aktualisiert"))}
    reserve = Decimal(str(e["reserve_prozent"])) / 100
    bedarf_kumuliert, zeilen = {}, []
    for m in positionen:
        frei = (bestand.get(m.artikel_id) or {}).get("menge") or NULL
        kumuliert = bedarf_kumuliert.get(m.artikel_id, NULL) + m.offen_menge
        bedarf_kumuliert[m.artikel_id] = kumuliert
        if frei < kumuliert:
            stufe = "fehlt"
        elif frei - kumuliert < kumuliert * reserve:
            stufe = "knapp"
        else:
            continue
        if stufe == "knapp" and e["nur_fehlteile"]:
            continue
        zeilen.append({"m": m, "frei": frei, "bedarf": kumuliert, "fehlmenge": max(kumuliert - frei, NULL),
                       "stufe": stufe})
    return {"zeilen": zeilen[:e["anzahl"]], "weitere": max(len(zeilen) - e["anzahl"], 0),
            "auftraege": len(auftraege), "datenstand": _max(*(b["stand"] for b in bestand.values()))}


def _kennzahl_auswahl():
    return tuple((k.schluessel, k.name) for k in kennzahlen.alle())


@monitor_widget(
    "kennzahlen", "Kennzahlen", template="hallenmonitor/widgets/kennzahlen.html",
    beschreibung="Kennzahlen aus der Kennzahlenbibliothek je Arbeitsplatz der Linie (gleiche Berechnung wie "
                 "Kennzahlenseite und REST-API), mit Status, Datenstand und Schwellenwerten.",
    icon="bi-speedometer2", breite=2, module=("produktion", "kennzahlen"),
    parameter=(Parameter("kennzahlen", "Kennzahlen", "mehrfach", standard=["auftragsfortschritt", "ausschussquote",
                                                                           "termintreue"],
                         auswahl=_kennzahl_auswahl()),
               Parameter("zeitraum_tage", "Zeitraum (Tage bis heute)", standard=7, minimum=1, maximum=365),
               Parameter("max_arbeitsplaetze", "Höchstens Arbeitsplätze (Zeilen)", standard=4, minimum=1,
                         maximum=8),
               Parameter("schwelle_ausschuss", "Schwelle Ausschussquote (%) – darüber rot", "dezimal", standard=3,
                         minimum=0, maximum=100),
               Parameter("schwelle_termintreue", "Schwelle Termintreue (%) – darunter rot", "dezimal", standard=90,
                         minimum=0, maximum=100),
               Parameter("cache_minuten", "Neuberechnung höchstens alle (Minuten)", standard=5, minimum=0,
                         maximum=15, hilfe="Kennzahlen werden je Arbeitsplatz berechnet; zwischen zwei "
                                           "Berechnungen zeigt der Monitor das letzte Ergebnis mit Uhrzeit. "
                                           "0 = bei jeder Aktualisierung neu.")),
)
def kennzahlen_widget(k, e):
    sichtbare = {kz.schluessel: kz for kz in kennzahlen.sichtbar(k.user)}
    spalten = [sichtbare[s] for s in e["kennzahlen"] if s in sichtbare]
    hinweise = []
    if len(spalten) < len(e["kennzahlen"]):
        hinweise.append("Einzelne Kennzahlen sind für diesen Benutzer nicht freigegeben und werden ausgeblendet.")
    plaetze = k.arbeitsplaetze[:e["max_arbeitsplaetze"]]
    if len(k.arbeitsplaetze) > len(plaetze):
        hinweise.append(f"{len(k.arbeitsplaetze) - len(plaetze)} weitere Arbeitsplätze nicht angezeigt "
                        "(Einstellung „Höchstens Arbeitsplätze“).")
    schwellen = {"ausschussquote": ("max", Decimal(str(e["schwelle_ausschuss"]))),
                 "termintreue": ("min", Decimal(str(e["schwelle_termintreue"])))}
    ergebnisse = _kennzahlen_berechnen(k.heute, [p[0] for p in plaetze], [kz.schluessel for kz in spalten],
                                       e["zeitraum_tage"], e["cache_minuten"])
    zeilen, staende, berechnet = [], [], []
    for (pk, code, bezeichnung), reihe in zip(plaetze, ergebnisse):
        werte = []
        for kz, erg in zip(spalten, reihe):
            berechnet.append(erg.berechnet_am)
            art, grenze = schwellen.get(kz.schluessel, (None, None))
            verletzt = erg.anzeigbar and art and (erg.wert > grenze if art == "max" else erg.wert < grenze)
            werte.append({"k": kz, "e": erg, "verletzt": bool(verletzt)})
            staende.append(erg.datenstand)
        zeilen.append({"code": code, "bezeichnung": bezeichnung, "werte": werte})
    return {"spalten": spalten, "zeilen": zeilen, "hinweise": hinweise, "datenstand": _max(*staende),
            "zeitraum_tage": e["zeitraum_tage"], "berechnet_am": min(berechnet) if berechnet else None}


def _kennzahlen_berechnen(heute, arbeitsplatz_ids, schluessel, tage, cache_minuten):
    """Ergebnisse der Kennzahlenbibliothek je Arbeitsplatz → ``[[Ergebnis je Kennzahl] je Arbeitsplatz]``.

    Die Berechnung selbst ist ausschließlich ``apps.kennzahlen.registry.berechnen()``. Weil je Arbeitsplatz und
    Kennzahl eine Abfrage anfällt, hält der Monitor das Ergebnis ``cache_minuten`` lang vor (Abfragebudget der
    Aktualisierung); Uhrzeit der Berechnung und Datenstand werden angezeigt.
    """
    from django.core.cache import cache

    def rechnen():
        return [[kennzahlen.berechnen(s, KennzahlFilter.standard(heute, tage=tage, arbeitsplatz=pk), cache=True)
                 for s in schluessel] for pk in arbeitsplatz_ids]

    if not cache_minuten or not arbeitsplatz_ids or not schluessel:
        return rechnen()
    key = (f"hallenmonitor:kennzahlen:{heute.isoformat()}:{tage}:{','.join(map(str, arbeitsplatz_ids))}:"
           f"{','.join(schluessel)}")
    werte = cache.get(key)
    if werte is None:
        werte = rechnen()
        cache.set(key, werte, cache_minuten * 60)
    return werte


@monitor_widget(
    "arbeitsanweisungen", "Arbeitsanweisungen", template="hallenmonitor/widgets/arbeitsanweisungen.html",
    beschreibung="Gültige Arbeitsanweisungen der Linie, ihrer Arbeitsplätze und der laufenden/nächsten Erzeugnisse.",
    icon="bi-journal-text", module=("hallenmonitor",),
    parameter=(Parameter("anzahl", "Anzahl Anweisungen", standard=4, minimum=1, maximum=20),),
)
def arbeitsanweisungen(k, e):
    from .models import Arbeitsanweisung

    artikel = {ag.auftrag.artikel_id for ag in laufende_arbeitsgaenge(k) + naechste_arbeitsgaenge(k)}
    qs = (Arbeitsanweisung.objects.filter(aktiv=True)
          .filter(Q(gueltig_ab__isnull=True) | Q(gueltig_ab__lte=k.heute))
          .filter(Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=k.heute))
          .filter(Q(linie=k.linie) | Q(arbeitsplatz_id__in=k.arbeitsplatz_ids) | Q(artikel_id__in=artikel))
          .select_related("arbeitsplatz", "artikel", "dokument"))
    return {"anweisungen": list(qs[:e["anzahl"]]), "dms": hat_recht(k.user, "dms")}


@monitor_widget(
    "pruefungen", "Fällige Prüfungen", template="hallenmonitor/widgets/pruefungen.html",
    beschreibung="Prüfmittel am Standort der Linie, deren Kalibrierung überfällig ist, im Vorschauzeitraum bzw. "
                 "innerhalb der Warnfrist fällig wird oder die gesperrt sind.",
    icon="bi-rulers", module=("pruefmittel",),
    parameter=(Parameter("anzahl", "Anzahl Zeilen", standard=6, minimum=1, maximum=30),),
)
def pruefungen(k, e):
    from apps.pruefmittel.models import Pruefmittel

    standort = (k.linie.pruefmittel_standort or "").strip()
    if not standort:
        return {"ohne_standort": True, "zeilen": []}
    grenze = k.heute + timedelta(days=k.horizont_tage)
    qs = (Pruefmittel.objects.filter(standort__icontains=standort)
          .exclude(status=Pruefmittel.Status.AUSGEMUSTERT)
          .order_by("naechste_faelligkeit", "nummer"))
    zeilen = []
    for pm in qs:
        ampel = pm.ampel(k.heute)
        if ampel in ("ueberfaellig", "gesperrt", "bald") or (pm.naechste_faelligkeit
                                                            and pm.naechste_faelligkeit <= grenze):
            zeilen.append({"pm": pm, "ampel": ampel})
    return {"zeilen": zeilen[:e["anzahl"]], "weitere": max(len(zeilen) - e["anzahl"], 0), "standort": standort}


@monitor_widget(
    "wartung", "Wartung und Störungen", template="hallenmonitor/widgets/wartung.html",
    beschreibung="Offene Störmeldungen, fällige bzw. geplante Wartungsaufträge und geplante Ausfallzeiten der "
                 "Arbeitsplätze im Vorschauzeitraum (ohne Personenangaben).",
    icon="bi-tools", breite=2, module=("instandhaltung",),
    parameter=(Parameter("anzahl", "Anzahl Zeilen je Bereich", standard=5, minimum=1, maximum=20),),
)
def wartung(k, e):
    from apps.instandhaltung.models import Stoermeldung, Wartungsauftrag
    from apps.produktion.models import Ausfallzeit

    grenze = k.heute + timedelta(days=k.horizont_tage)
    n = e["anzahl"]
    stoerungen = list(Stoermeldung.objects.filter(
        arbeitsplatz_id__in=k.arbeitsplatz_ids,
        status__in=[Stoermeldung.Status.NEU, Stoermeldung.Status.IN_ARBEIT])
        .select_related("arbeitsplatz").order_by("-stillstand", "-prioritaet", "gemeldet_am")[:n])
    auftraege = list(Wartungsauftrag.objects.filter(
        Q(faellig_am__lte=grenze) | Q(geplant_von__lte=grenze) | Q(faellig_am__isnull=True, geplant_von__isnull=True),
        arbeitsplatz_id__in=k.arbeitsplatz_ids, status__in=Wartungsauftrag.OFFENE_STATI)
        .select_related("arbeitsplatz").order_by("faellig_am", "geplant_von", "nummer")[:n])
    ausfaelle = list(Ausfallzeit.objects.filter(arbeitsplatz_id__in=k.arbeitsplatz_ids, bis__gte=k.heute,
                                                von__lte=grenze)
                     .select_related("arbeitsplatz").order_by("von", "arbeitsplatz__code")[:n])
    return {"stoerungen": stoerungen, "auftraege": auftraege, "ausfaelle": ausfaelle,
            "datenstand": _max(*(s.gemeldet_am for s in stoerungen))}
