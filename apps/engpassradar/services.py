"""Produktions-Engpassradar (P6 Feature A4) – Auswertung.

Das Radar prüft Fertigungsaufträge im gewählten Zeitraum auf vier Ursachenarten und benennt je Befund die Ursache
im Klartext, die Datenquelle (mit Verweis) und den Datenstand:

* **Material**   – offener Materialbedarf (kumuliert in Bedarfsreihenfolge über alle offenen Aufträge) gegen freien
  Lagerbestand und offene Bestellungen (Liefertermin vor/nach dem Bedarfstermin); Unteraufträge, die zu spät enden.
* **Kapazität**  – Arbeitsgänge, deren Belegung an Tagen mit Überlast (> 100 % bzw. Belastung ohne Kapazität, gleiche
  Stufe wie die Kapazitätsübersicht) liegt – mit Ausfallzeit als Ursache, falls vorhanden; offene Störmeldungen an
  den Arbeitsplätzen der Arbeitsgänge.
* **Freigabe**   – Aufträge im Entwurf mit Start im Zeitraum; offene Änderungsanträge (ECO) zum Erzeugnis.
* **Termin**     – überschrittener Endtermin, geplantes Ende nach Endtermin bzw. mit zu wenig Puffer, Kundenliefertermin
  der verknüpften Auftragsposition vor dem geplanten Ende, Arbeitsgänge im Planrückstand.

Grundsätze:

* **Nur lesend.** Das Radar schreibt nichts – weder Planungsdaten noch Status (Abnahmekriterium; Test prüft, dass
  bei der Auswertung keine INSERT/UPDATE/DELETE-Anweisung abgesetzt wird).
* **Fehlende Daten sind nie 0.** Fehlen Endtermin, Terminierung, Arbeitsplatz oder Liefertermin, wird das als
  Datenhinweis „unvollständig“ gekennzeichnet; überholte Planstände (Terminierung älter als ``VERALTET_TAGE``,
  überfällige Bestellungen als Deckung) als „veraltet“.
* **Keine Personenauswertung.** Personen (Ersteller, Freigebende, Zuständige, Melder) werden weder angezeigt noch
  gezählt; sie dienen ausschließlich dem Filter „nur meine Aufträge“ und werden nur als interne IDs mitgeführt.
* **Konstante Abfragezahl.** Alle Daten werden gebündelt geladen (unabhängig von der Anzahl der Aufträge); das
  Ergebnis wird kurz im ERP-Kennzahlen-Cache gehalten (``CACHE_SEKUNDEN``, mit „Stand“ und „Neu berechnen“).
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import F, Max, Q, Sum
from django.utils import timezone

MODUL = "engpassradar"
NULL = Decimal(0)
HUNDERT = Decimal(100)

MATERIAL, KAPAZITAET, FREIGABE, TERMIN = "MATERIAL", "KAPAZITAET", "FREIGABE", "TERMIN"
URSACHEN = {MATERIAL: "Material", KAPAZITAET: "Kapazität", FREIGABE: "Freigabe", TERMIN: "Termin"}
URSACHE_ICONS = {MATERIAL: "bi-box-seam", KAPAZITAET: "bi-speedometer", FREIGABE: "bi-patch-check",
                 TERMIN: "bi-calendar-x"}
KRITISCH, WARNUNG = "kritisch", "warnung"
SCHWEREN = {KRITISCH: "Kritisch", WARNUNG: "Warnung"}
_RANG = {KRITISCH: 2, WARNUNG: 1, "": 0}
VERALTET, UNVOLLSTAENDIG = "veraltet", "unvollstaendig"
DATENHINWEISE = {VERALTET: "veraltet", UNVOLLSTAENDIG: "unvollständig"}

#: Standardwerte (überschreibbar per ``settings.ERP_ENGPASSRADAR_<NAME>``)
STANDARDS = {
    "HORIZONT_TAGE": 14,          # Standardzeitraum ab heute
    "MAX_ZEITRAUM_TAGE": 90,      # längster wählbarer Zeitraum
    "PUFFER_TAGE": 2,             # Warnung, wenn zwischen geplantem Ende und (Kunden-)Termin weniger Tage liegen
    "FREIGABE_VORLAUF_TAGE": 3,   # Entwurf mit Start innerhalb dieser Tage (oder überschritten) = kritisch
    "VERALTET_TAGE": 7,           # Terminierung älter als … Tage = Planstand veraltet
    "CACHE_SEKUNDEN": 120,        # Ergebnis-Cache (0 = immer neu berechnen)
    "MAX_AUFTRAEGE": 500,         # höchstens so viele Aufträge je Auswertung (nach Endtermin)
    "MAX_BEFUNDE_JE_ART": 5,      # Befunde je Auftrag und Ursachenart (Rest als „weitere“)
}


def einstellung(name):
    return int(getattr(settings, f"ERP_ENGPASSRADAR_{name}", STANDARDS[name]))


# ------------------------------------------------------------------ Filter

@dataclass(frozen=True)
class RadarFilter:
    """Filter, die die Auswertung selbst bestimmen (Teil des Cache-Schlüssels). Ursache, Schwere und
    „nur meine Aufträge“ werden danach auf das Ergebnis angewendet (``filtern``)."""

    von: date
    bis: date
    linie_id: int | None = None
    auftrag: str = ""

    @classmethod
    def standard(cls, heute=None, **kwargs):
        heute = heute or timezone.localdate()
        return cls(von=heute, bis=heute + timedelta(days=einstellung("HORIZONT_TAGE")), **kwargs)

    def begrenzt(self):
        """Zeitraum auf ``MAX_ZEITRAUM_TAGE`` begrenzen, vertauschte Daten tauschen."""
        von, bis = sorted((self.von, self.bis))
        bis = min(bis, von + timedelta(days=einstellung("MAX_ZEITRAUM_TAGE")))
        return RadarFilter(von=von, bis=bis, linie_id=self.linie_id, auftrag=(self.auftrag or "").strip()[:60])

    def schluessel(self, heute):
        return f"engpassradar:{heute.isoformat()}:{self.von.isoformat()}:{self.bis.isoformat()}:" \
               f"{self.linie_id or ''}:{self.auftrag.lower()}"


# ------------------------------------------------------------------ Formatierung

def _d(tag):
    return f"{tag:%d.%m.%Y}" if tag else "–"


def _dk(tag):
    return f"{tag:%d.%m.}"


def _menge(wert):
    """Deutsche Mengenangabe ohne überflüssige Nachkommastellen (1.234,5)."""
    wert = Decimal(wert).quantize(Decimal("0.001")).normalize()
    if wert == wert.to_integral():
        wert = wert.quantize(Decimal(1))
    text = f"{wert:,f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _tage(n):
    return f"{n} Tag" if n == 1 else f"{n} Tage"


def _lokal(dt):
    return timezone.localtime(dt).date() if dt else None


def _link(text, url_name, *args, modul, query=""):
    return {"text": text, "url_name": url_name, "args": list(args), "modul": modul, "query": query}


# ------------------------------------------------------------------ Ergebnis-Zeilen

class _Zeile:
    """Sammelt Befunde und Datenhinweise eines Auftrags und liefert ein cachefähiges Dict."""

    def __init__(self, fa):
        self.fa = fa
        self.befunde = []
        self.hinweise = []
        self.beteiligte = {i for i in (fa.erstellt_von_id, fa.freigegeben_von_id) if i}
        self._je_art = defaultdict(int)

    def befund(self, art, schwere, text, quelle, links=(), datenstand=None, veraltet=False):
        self._je_art[art] += 1
        if self._je_art[art] > einstellung("MAX_BEFUNDE_JE_ART"):
            return
        self.befunde.append({"art": art, "art_label": URSACHEN[art], "icon": URSACHE_ICONS[art], "schwere": schwere,
                             "text": text, "quelle": quelle, "links": list(links), "datenstand": datenstand,
                             "veraltet": veraltet})

    def hinweis(self, art, text):
        if not any(h["text"] == text for h in self.hinweise):
            self.hinweise.append({"art": art, "label": DATENHINWEISE[art], "text": text})

    def als_dict(self):
        fa = self.fa
        weitere = {URSACHEN[a]: n - einstellung("MAX_BEFUNDE_JE_ART") for a, n in self._je_art.items()
                   if n > einstellung("MAX_BEFUNDE_JE_ART")}
        self.befunde.sort(key=lambda b: (-_RANG[b["schwere"]], list(URSACHEN).index(b["art"])))
        schwere = max((b["schwere"] for b in self.befunde), key=_RANG.get, default="")
        return {
            "fa_id": fa.pk, "nummer": fa.nummer, "status": fa.status, "status_label": fa.get_status_display(),
            "artikel": fa.artikel.artikelnummer, "artikel_bezeichnung": fa.artikel.bezeichnung,
            "menge": fa.menge, "einheit": fa.artikel.einheit.code, "starttermin": fa.starttermin,
            "termin": fa.termin, "plan_start": fa.plan_start, "plan_ende": fa.plan_ende,
            "terminiert_am": fa.terminiert_am, "schwere": schwere,
            "arten": sorted({b["art"] for b in self.befunde}, key=list(URSACHEN).index),
            "befunde": self.befunde, "hinweise": self.hinweise, "weitere": weitere,
            "beteiligte": sorted(self.beteiligte),   # nur für „nur meine Aufträge“ – wird nie angezeigt
        }


# ------------------------------------------------------------------ Auswertung

def auswerten(f, heute=None, jetzt=None):
    """Führt alle Prüfregeln für den Filter ``f`` aus → cachefähiges Dict (nur Grundtypen, keine Modelle).

    ``{"zeilen": [...], "geprueft": n, "abgeschnitten": bool, "von", "bis", "berechnet_am"}`` – Zeilen nach Schwere
    und Endtermin sortiert. Abfragen: Aufträge, Arbeitsgänge, Belegungen, Kalender (Schichtmodell, Betriebskalender,
    Ausfallzeiten), Störmeldungen, Material, Bestand, Bestellungen, Kundenaufträge, Änderungsanträge – konstant.
    """
    heute = heute or timezone.localdate()
    jetzt = jetzt or timezone.now()
    f = f.begrenzt()
    fas, abgeschnitten = _auftraege(f, heute)
    zeilen = {fa.pk: _Zeile(fa) for fa in fas}
    if zeilen:
        _regel_termin(zeilen, heute)
        _regel_kundentermine(zeilen, heute)
        _regel_freigabe(zeilen, heute)
        _regel_kapazitaet(zeilen, f, heute, jetzt)
        _regel_material(zeilen, heute)
    ergebnis = [z.als_dict() for z in zeilen.values()]
    ergebnis.sort(key=lambda z: (-_RANG[z["schwere"]], z["termin"] or date.max, z["nummer"]))
    return {"zeilen": ergebnis, "geprueft": len(ergebnis), "abgeschnitten": abgeschnitten, "von": f.von,
            "bis": f.bis, "berechnet_am": jetzt}


def berechnen(f, neu=False, heute=None):
    """Auswertung mit Ergebnis-Cache (``apps.core.cache.kennzahl``) → ``(ergebnis, stand)``."""
    from apps.core.cache import kennzahl

    heute = heute or timezone.localdate()
    f = f.begrenzt()
    sekunden = einstellung("CACHE_SEKUNDEN")
    if sekunden <= 0:
        erg = auswerten(f, heute)
        return erg, erg["berechnet_am"]
    return kennzahl(f.schluessel(heute), lambda: auswerten(f, heute), sekunden=sekunden, neu=neu)


def filtern(ergebnis, *, user=None, nur_meine=False, ursache="", schwere="", alle=False):
    """Ergebnisfilter, die keine Neuberechnung brauchen. Standard: nur Aufträge mit Befund oder Datenhinweis."""
    zeilen = ergebnis["zeilen"]
    if nur_meine and user is not None:
        zeilen = [z for z in zeilen if user.pk in z["beteiligte"]]
    if ursache:
        zeilen = [z for z in zeilen if ursache in z["arten"]]
    if schwere:
        zeilen = [z for z in zeilen if z["schwere"] == schwere]
    if not alle and not ursache and not schwere:
        zeilen = [z for z in zeilen if z["befunde"] or z["hinweise"]]
    return zeilen


def zusammenfassung(zeilen):
    """Anzahl Aufträge je Ursachenart/Schwere/Datenhinweis (Aufträge, keine Personen)."""
    return {
        "auftraege": len(zeilen),
        "kritisch": sum(1 for z in zeilen if z["schwere"] == KRITISCH),
        "warnung": sum(1 for z in zeilen if z["schwere"] == WARNUNG),
        "arten": [{"art": a, "label": l, "icon": URSACHE_ICONS[a], "anzahl": sum(1 for z in zeilen if a in z["arten"])}
                  for a, l in URSACHEN.items()],
        "unvollstaendig": sum(1 for z in zeilen if any(h["art"] == UNVOLLSTAENDIG for h in z["hinweise"])),
        "veraltet": sum(1 for z in zeilen if any(h["art"] == VERALTET for h in z["hinweise"])
                        or any(b["veraltet"] for b in z["befunde"])),
    }


# ------------------------------------------------------------------ Auftragsauswahl

def _auftraege(f, heute):
    """Entwürfe und offene Aufträge, die im Zeitraum beginnen/laufen oder bereits überfällig sind (eine Abfrage)."""
    from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag
    from apps.stammdaten.models import Arbeitsgang, Arbeitsplatz

    S = Fertigungsauftrag.Status
    offen = Fertigungsauftrag.OFFENE_STATI
    beginnt_bis = (Q(plan_start__date__lte=f.bis)
                   | Q(plan_start__isnull=True, starttermin__lte=f.bis)
                   | Q(plan_start__isnull=True, starttermin__isnull=True, termin__lte=f.bis)
                   | Q(plan_start__isnull=True, starttermin__isnull=True, termin__isnull=True, status__in=offen))
    nicht_vorbei = (Q(termin__isnull=True) | Q(termin__gte=f.von) | Q(termin__lt=heute)
                    | Q(plan_ende__date__gte=f.von))
    qs = Fertigungsauftrag.objects.filter(beginnt_bis, nicht_vorbei, status__in=[S.ENTWURF, *offen])
    if f.linie_id:
        plaetze = Arbeitsplatz.objects.filter(produktionslinien=f.linie_id).values("pk")
        qs = qs.filter(Q(pk__in=FAArbeitsgang.objects.filter(arbeitsplatz__in=plaetze).values("auftrag_id"))
                       | Q(status=S.ENTWURF,
                           arbeitsplan__in=Arbeitsgang.objects.filter(arbeitsplatz__in=plaetze).values("arbeitsplan_id")))
    if f.auftrag:
        qs = qs.filter(Q(nummer__icontains=f.auftrag) | Q(artikel__artikelnummer__icontains=f.auftrag)
                       | Q(artikel__bezeichnung__icontains=f.auftrag))
    grenze = einstellung("MAX_AUFTRAEGE")
    fas = list(qs.select_related("artikel__einheit")
               .order_by(F("termin").asc(nulls_last=True), "nummer")[:grenze + 1])
    return fas[:grenze], len(fas) > grenze


# ------------------------------------------------------------------ Regel: Termin

def _regel_termin(zeilen, heute):
    puffer = einstellung("PUFFER_TAGE")
    for z in zeilen.values():
        fa = z.fa
        quelle = f"Fertigungsauftrag {fa.nummer}" + (" / Kapazitätsplanung" if fa.plan_ende else "")
        links = [_link(f"FA {fa.nummer}", "produktion:detail", fa.pk, modul="produktion")]
        ende = _lokal(fa.plan_ende)
        if fa.termin is None:
            z.hinweis(UNVOLLSTAENDIG, "Kein Endtermin hinterlegt – Terminprüfung nicht möglich.")
        elif fa.termin < heute:
            z.befund(TERMIN, KRITISCH, f"Endtermin {_d(fa.termin)} ist seit {_tage((heute - fa.termin).days)} "
                                       "überschritten.", quelle, links, fa.terminiert_am)
        elif ende and ende > fa.termin:
            z.befund(TERMIN, KRITISCH, f"Geplantes Ende {_d(ende)} liegt {_tage((ende - fa.termin).days)} nach dem "
                                       f"Endtermin {_d(fa.termin)}.", quelle, links, fa.terminiert_am)
        elif ende and (fa.termin - ende).days < puffer:
            z.befund(TERMIN, WARNUNG, f"Nur {_tage((fa.termin - ende).days)} Puffer zwischen geplantem Ende "
                                      f"{_d(ende)} und Endtermin {_d(fa.termin)} (Mindestpuffer {_tage(puffer)}).",
                     quelle, links, fa.terminiert_am)


def _regel_kundentermine(zeilen, heute):
    """Kundenliefertermine der mit dem Auftrag verknüpften, noch nicht vollständig gelieferten Auftragspositionen."""
    from apps.vertrieb.models import Auftrag, AuftragPosition

    puffer = einstellung("PUFFER_TAGE")
    positionen = (AuftragPosition.objects.filter(fertigungsauftrag_id__in=list(zeilen),
                                                 auftrag__status__in=Auftrag.OFFENE_STATI,
                                                 menge__gt=F("menge_geliefert"))
                  .select_related("auftrag").order_by("liefertermin", "auftrag__nummer", "position"))
    for pos in positionen:
        z = zeilen[pos.fertigungsauftrag_id]
        if pos.auftrag.zustaendig_id:
            z.beteiligte.add(pos.auftrag.zustaendig_id)
        fa = z.fa
        termin_k = pos.liefertermin or pos.auftrag.liefertermin
        bezeichnung = f"Kundenauftrag {pos.auftrag.nummer} Pos. {pos.position}"
        quelle = f"{bezeichnung} (Vertrieb)"
        links = [_link(f"Auftrag {pos.auftrag.nummer}", "vertrieb:auftrag", pos.auftrag_id, modul="vertrieb")]
        if termin_k is None:
            z.hinweis(UNVOLLSTAENDIG, f"{bezeichnung} ohne Liefertermin – Kundentermin nicht prüfbar.")
            continue
        ende = _lokal(fa.plan_ende)
        bezug, art = (ende, "geplanten Ende") if ende else (fa.termin, "Endtermin")
        if termin_k < heute:
            z.befund(TERMIN, KRITISCH, f"Liefertermin {_d(termin_k)} von {bezeichnung} ist bereits überschritten.",
                     quelle, links)
        elif bezug is None:
            continue
        elif bezug > termin_k:
            z.befund(TERMIN, KRITISCH, f"Liefertermin {_d(termin_k)} von {bezeichnung} liegt "
                                       f"{_tage((bezug - termin_k).days)} vor dem {art} {_d(bezug)}.", quelle, links,
                     fa.terminiert_am if ende else None)
        elif (termin_k - bezug).days < puffer:
            z.befund(TERMIN, WARNUNG, f"Nur {_tage((termin_k - bezug).days)} Puffer bis zum Liefertermin "
                                      f"{_d(termin_k)} von {bezeichnung} ({art} {_d(bezug)}).", quelle, links,
                     fa.terminiert_am if ende else None)


# ------------------------------------------------------------------ Regel: Freigabe

def _regel_freigabe(zeilen, heute):
    from apps.aenderungswesen.models import Aenderungsantrag
    from apps.produktion.models import Fertigungsauftrag

    vorlauf = einstellung("FREIGABE_VORLAUF_TAGE")
    for z in zeilen.values():
        fa = z.fa
        if fa.status != Fertigungsauftrag.Status.ENTWURF:
            continue
        start = fa.starttermin or fa.termin
        links = [_link(f"FA {fa.nummer}", "produktion:detail", fa.pk, modul="produktion")]
        art = "Starttermin" if fa.starttermin else "Endtermin"
        if start and start < heute:
            text = f"Auftrag ist noch nicht freigegeben (Entwurf) – {art} {_d(start)} bereits überschritten."
        else:
            text = f"Auftrag ist noch nicht freigegeben (Entwurf) – {art} {_d(start)}."
        z.befund(FREIGABE, KRITISCH if start and (start - heute).days <= vorlauf else WARNUNG, text,
                 f"Fertigungsauftrag {fa.nummer} (Status)", links)
        z.hinweis(UNVOLLSTAENDIG, "Material und Kapazität werden erst nach der Freigabe geprüft (Stückliste und "
                                  "Arbeitsplan sind noch nicht in den Auftrag übernommen).")

    je_artikel = defaultdict(list)
    for z in zeilen.values():
        je_artikel[z.fa.artikel_id].append(z)
    antraege = (Aenderungsantrag.objects.filter(artikel_id__in=list(je_artikel),
                                                status__in=Aenderungsantrag.OFFENE_STATI)
                .only("pk", "nummer", "titel", "status", "prioritaet", "artikel_id").order_by("nummer"))
    for eco in antraege:
        sofort = eco.prioritaet in ("SOFORT", "HOCH")
        for z in je_artikel[eco.artikel_id]:
            z.befund(FREIGABE, KRITISCH if eco.prioritaet == "SOFORT" else WARNUNG,
                     f"Offener Änderungsantrag {eco.nummer} „{eco.titel}“ ({eco.get_status_display()}, Priorität "
                     f"{eco.get_prioritaet_display()}) zum Erzeugnis – Freigabe der Änderung steht aus"
                     + (", Revision kann sich kurzfristig ändern." if sofort else "."),
                     f"Änderungsantrag {eco.nummer} (Änderungswesen)",
                     [_link(eco.nummer, "aenderungswesen:detail", eco.pk, modul="aenderungswesen")])


# ------------------------------------------------------------------ Regel: Kapazität

def _regel_kapazitaet(zeilen, f, heute, jetzt):
    from apps.instandhaltung.models import Stoermeldung
    from apps.produktion.kalender import Kalender
    from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag
    from apps.produktion.planung import STUFE_UEBER, offene_belegungen

    offen = [pk for pk, z in zeilen.items() if z.fa.status in Fertigungsauftrag.OFFENE_STATI]
    if not offen:
        return
    ags = list(FAArbeitsgang.objects.filter(auftrag_id__in=offen).exclude(status=FAArbeitsgang.Status.ERLEDIGT)
               .select_related("arbeitsplatz__schichtmodell").order_by("auftrag_id", "position"))
    grenze_veraltet = jetzt - timedelta(days=einstellung("VERALTET_TAGE"))
    je_fa = defaultdict(list)
    for ag in ags:
        je_fa[ag.auftrag_id].append(ag)
    for pk in offen:
        z = zeilen[pk]
        fa = z.fa
        if not je_fa[pk]:
            continue
        if fa.terminiert_am is None or fa.plan_start is None:
            z.hinweis(UNVOLLSTAENDIG, "Auftrag ist nicht terminiert – Kapazitätsprüfung nicht möglich "
                                      "(Kapazitätsplanung → Terminieren bzw. Neuplanung).")
        elif fa.terminiert_am < grenze_veraltet:
            z.hinweis(VERALTET, f"Terminierung vom {_d(_lokal(fa.terminiert_am))} ist älter als "
                                f"{_tage(einstellung('VERALTET_TAGE'))} – Planstand ggf. überholt.")
        for ag in je_fa[pk]:
            if ag.arbeitsplatz_id is None:
                z.hinweis(UNVOLLSTAENDIG, f"Arbeitsgang {ag.position} „{ag.bezeichnung}“ ohne Arbeitsplatz – "
                                          "Kapazität nicht prüfbar.")
            elif ag.status == FAArbeitsgang.Status.OFFEN and ag.plan_ende and ag.plan_ende < jetzt:
                lokal = timezone.localtime(ag.plan_ende)
                z.befund(TERMIN, WARNUNG, f"Planrückstand: Arbeitsgang {ag.position} ({ag.arbeitsplatz.code}) sollte "
                                          f"laut Plan bis {lokal:%d.%m.%Y %H:%M} fertig sein, ist aber noch nicht "
                                          "begonnen.",
                         "Kapazitätsplanung (Plantermine der Arbeitsgänge)",
                         [_link("Plantafel", "produktion:plantafel", modul="produktion",
                                query=f"von={lokal.date().isoformat()}")],
                         fa.terminiert_am, veraltet=True)

    plaetze = {ag.arbeitsplatz_id: ag.arbeitsplatz for ag in ags if ag.arbeitsplatz_id}
    if not plaetze:
        return
    # Belegungen im Zeitraum: je Arbeitsgang (welche Tage) und je Arbeitsplatz/Tag (Summe aller offenen Aufträge)
    last, ag_tage = defaultdict(lambda: NULL), defaultdict(set)
    eigene = {ag.pk for ag in ags}
    for ag_id, ap_id, tag, minuten in (offene_belegungen()
                                       .filter(datum__range=(f.von, f.bis), arbeitsplatz_id__in=list(plaetze))
                                       .values_list("arbeitsgang_id", "arbeitsplatz_id", "datum", "minuten")):
        last[(ap_id, tag)] += minuten
        if ag_id in eigene:
            ag_tage[ag_id].add((ap_id, tag))
    if ag_tage:
        kal = Kalender(list(plaetze.values()))
        for ag in ags:
            ueber = []
            for ap_id, tag in sorted(ag_tage.get(ag.pk, ()), key=lambda x: x[1]):
                ap = plaetze[ap_id]
                kap, belastung = kal.minuten(ap, tag), last[(ap_id, tag)]
                if kap <= 0 and belastung > 0:
                    ueber.append((tag, None, kal.ausfaelle(ap, tag)))
                elif kap > 0 and belastung / kap * HUNDERT > STUFE_UEBER:
                    ueber.append((tag, (belastung / kap * HUNDERT).quantize(Decimal(1)), kal.ausfaelle(ap, tag)))
            if not ueber:
                continue
            ap = ag.arbeitsplatz
            tage = ", ".join(f"{_dk(t)} {'keine Kapazität' if p is None else f'{p} %'}" for t, p, _ in ueber[:5])
            if len(ueber) > 5:
                tage += f" und {len(ueber) - 5} weitere"
            ausfall = {a.pk: a for _, _, liste in ueber for a in liste}
            ursache = ""
            if ausfall:
                ursache = " Ursache: Ausfallzeit " + "; ".join(
                    f"{a.get_grund_display()} {_dk(a.von)}–{_dk(a.bis)}" + (f" ({a.bemerkung})" if a.bemerkung else "")
                    for a in list(ausfall.values())[:3]) + "."
            links = [_link(f"Kapazität {ap.code}", "produktion:kapazitaet", modul="produktion",
                           query=f"von={ueber[0][0].isoformat()}&arbeitsplatz={ap.pk}")]
            if ausfall:
                links.append(_link("Ausfallzeiten", "produktion:ausfallzeit_liste", modul="produktion",
                                   query=f"q={ap.code}"))
            zeilen[ag.auftrag_id].befund(
                KAPAZITAET, KRITISCH,
                f"Kapazitätskonflikt: Arbeitsgang {ag.position} „{ag.bezeichnung}“ belegt Arbeitsplatz {ap.code} an "
                f"{_tage(len(ueber))} mit Überlast ({tage}).{ursache}",
                "Kapazitätsplanung (Belegungen, Schichtmodell, Betriebskalender, Ausfallzeiten)", links,
                zeilen[ag.auftrag_id].fa.terminiert_am)

    stoerungen = defaultdict(list)
    for sm in (Stoermeldung.objects.filter(arbeitsplatz_id__in=list(plaetze),
                                           status__in=[Stoermeldung.Status.NEU, Stoermeldung.Status.IN_ARBEIT])
               .only("pk", "nummer", "beschreibung", "stillstand", "prioritaet", "status", "gemeldet_am",
                     "arbeitsplatz_id").order_by("-stillstand", "gemeldet_am")):
        stoerungen[sm.arbeitsplatz_id].append(sm)
    for ag in ags:
        if ag.arbeitsplatz_id not in stoerungen:
            continue
        if ag.plan_start and _lokal(ag.plan_start) > f.bis:
            continue
        z = zeilen[ag.auftrag_id]
        for sm in stoerungen[ag.arbeitsplatz_id]:
            beschreibung = sm.beschreibung.strip().splitlines()[0][:80] if sm.beschreibung.strip() else ""
            text = (f"{'Maschine steht' if sm.stillstand else 'Offene Störung'}: Störmeldung {sm.nummer} an "
                    f"Arbeitsplatz {ag.arbeitsplatz.code} (Arbeitsgang {ag.position}) seit "
                    f"{timezone.localtime(sm.gemeldet_am):%d.%m.%Y %H:%M}" + (f" – „{beschreibung}“" if beschreibung
                                                                              else "") + ".")
            if not any(b["text"] == text for b in z.befunde):
                z.befund(KAPAZITAET, KRITISCH if sm.stillstand else WARNUNG, text,
                         f"Störmeldung {sm.nummer} (Instandhaltung)",
                         [_link(sm.nummer, "instandhaltung:stoermeldungen", modul="instandhaltung")], sm.gemeldet_am)


# ------------------------------------------------------------------ Regel: Material

def _bedarfstermin(fa, heute):
    return _lokal(fa.plan_start) or fa.starttermin or fa.termin or heute


def _regel_material(zeilen, heute):
    """Materialbedarf kumuliert in Bedarfsreihenfolge über alle offenen Aufträge (wie Widget „Materialhinweise“),
    ergänzt um offene Bestellungen: rechtzeitig = Liefertermin bis Bedarfstermin."""
    from apps.einkauf.models import BestellPosition, Bestellung
    from apps.lager.models import Bestand, Bestandsart
    from apps.produktion.models import FAMaterial, Fertigungsauftrag

    offen = [pk for pk, z in zeilen.items() if z.fa.status in Fertigungsauftrag.OFFENE_STATI]
    if not offen:
        return
    offener_bedarf = Q(auftrag__status__in=Fertigungsauftrag.OFFENE_STATI, soll_menge__gt=F("entnommen_menge"))
    artikel_sub = FAMaterial.objects.filter(auftrag_id__in=offen, soll_menge__gt=F("entnommen_menge")).values(
        "artikel_id")
    positionen = list(FAMaterial.objects.filter(offener_bedarf, artikel_id__in=artikel_sub)
                      .select_related("artikel__einheit", "auftrag", "unterauftrag"))
    if not positionen:
        return
    artikel_ids = {m.artikel_id for m in positionen}
    bestand = {b["artikel"]: b for b in Bestand.objects.filter(artikel_id__in=artikel_ids,
                                                                bestandsart=Bestandsart.FREI)
               .values("artikel").annotate(menge=Sum("menge"), stand=Max("aktualisiert"))}
    zulauf = defaultdict(list)
    for bp in (BestellPosition.objects.filter(artikel_id__in=artikel_ids, bestellung__typ=Bestellung.Typ.BESTELLUNG,
                                              bestellung__status__in=Bestellung.OFFENE_STATI, erledigt=False,
                                              menge__gt=F("geliefert_menge"))
               .select_related("bestellung")):
        zulauf[bp.artikel_id].append(bp)
    for liste in zulauf.values():
        liste.sort(key=lambda bp: (bp.termin or date.max, bp.bestellung.nummer))

    unter_offen = {Fertigungsauftrag.Status.ENTWURF, *Fertigungsauftrag.OFFENE_STATI}
    positionen.sort(key=lambda m: (_bedarfstermin(m.auftrag, heute), m.auftrag.termin or date.max,
                                   m.auftrag.nummer, m.position))
    kumuliert = defaultdict(lambda: NULL)
    for m in positionen:
        ua = m.unterauftrag
        if ua is not None and ua.status in unter_offen:
            # Deckung über Unterauftrag: rechtzeitig, wenn er vor dem Bedarfstermin endet
            if m.auftrag_id in zeilen:
                _unterauftrag_pruefen(zeilen[m.auftrag_id], m, ua, heute)
            continue
        kumuliert[m.artikel_id] += m.offen_menge
        if m.auftrag_id not in zeilen:
            continue
        _material_pruefen(zeilen[m.auftrag_id], m, kumuliert[m.artikel_id], bestand.get(m.artikel_id),
                          zulauf.get(m.artikel_id, []), heute)


def _unterauftrag_pruefen(z, m, ua, heute):
    bedarf = _bedarfstermin(m.auftrag, heute)
    ende = _lokal(ua.plan_ende) or ua.termin
    links = [_link(f"FA {ua.nummer}", "produktion:detail", ua.pk, modul="produktion")]
    if ende is None:
        z.hinweis(UNVOLLSTAENDIG, f"Unterauftrag {ua.nummer} für {m.artikel.artikelnummer} ohne Endtermin – "
                                  "Materialdeckung nicht prüfbar.")
    elif ende > bedarf:
        z.befund(MATERIAL, WARNUNG, f"{m.artikel.artikelnummer} {m.artikel.bezeichnung}: Unterauftrag {ua.nummer} "
                                    f"endet erst am {_d(ende)}, Bedarf ab {_d(bedarf)}.",
                 f"Unterauftrag {ua.nummer} (Fertigung)", links, ua.terminiert_am)


def _material_pruefen(z, m, kum, bestand, zulauf, heute):
    frei = (bestand or {}).get("menge")
    frei = NULL if frei is None else frei
    if kum <= frei:
        return
    artikel = m.artikel
    einheit = artikel.einheit.code
    bedarf = _bedarfstermin(m.auftrag, heute)
    stichtag = max(bedarf, heute)
    fehl = min(m.offen_menge, kum - frei)
    rechtzeitig = [bp for bp in zulauf if bp.termin and bp.termin <= stichtag]
    spaeter = [bp for bp in zulauf if bp not in rechtzeitig]
    menge_rechtzeitig = sum((bp.offen_menge for bp in rechtzeitig), NULL)
    menge_gesamt = menge_rechtzeitig + sum((bp.offen_menge for bp in spaeter), NULL)
    bestand_text = (f"frei {_menge(frei)} {einheit}" if bestand else "kein freier Lagerbestand gebucht")
    kopf = (f"{artikel.artikelnummer} {artikel.bezeichnung}: Fehlmenge {_menge(fehl)} {einheit} "
            f"({bestand_text}, Bedarf kumuliert {_menge(kum)} {einheit} bis {_d(bedarf)})")
    quelle = "Lagerbestand (frei)" + (" und offene Bestellungen" if zulauf else "")
    links = [_link(f"Lager {artikel.artikelnummer}", "lager:artikel", artikel.pk, modul="lager")]
    stand = (bestand or {}).get("stand")

    def bestellungen(liste):
        return ", ".join(f"{bp.bestellung.nummer or bp.bestellung.pk} ({_menge(bp.offen_menge)} {einheit}, "
                         f"Liefertermin {_d(bp.termin) if bp.termin else 'fehlt'})" for bp in liste[:3]) \
            + (f" und {len(liste) - 3} weitere" if len(liste) > 3 else "")

    def bestell_links(liste):
        return [_link(f"Bestellung {bp.bestellung.nummer or bp.bestellung.pk}", "einkauf:detail", bp.bestellung_id,
                      modul="einkauf") for bp in liste[:2]]

    if kum <= frei + menge_rechtzeitig:
        ueberfaellig = [bp for bp in rechtzeitig if bp.termin < heute]
        if not ueberfaellig:
            return   # rechtzeitig über offene Bestellungen gedeckt
        z.befund(MATERIAL, WARNUNG, f"{kopf} – Deckung nur durch überfällige Bestellung(en) "
                                    f"{bestellungen(ueberfaellig)}; Liefertermin mit dem Lieferanten klären.",
                 quelle, links + bestell_links(ueberfaellig), stand, veraltet=True)
    elif kum <= frei + menge_gesamt:
        ohne_termin = [bp for bp in spaeter if not bp.termin]
        if ohne_termin:
            z.hinweis(UNVOLLSTAENDIG, f"Bestellung(en) für {artikel.artikelnummer} ohne Liefertermin – "
                                      "rechtzeitige Deckung nicht prüfbar.")
        z.befund(MATERIAL, WARNUNG, f"{kopf} – offene Bestellung(en) {bestellungen(spaeter)} kommen erst nach dem "
                                    f"Bedarfstermin {_d(stichtag)}.", quelle, links + bestell_links(spaeter), stand)
    else:
        rest = (f"offene Bestellungen decken nur {_menge(menge_gesamt)} {einheit}: {bestellungen(zulauf)}"
                if zulauf else "keine offene Bestellung")
        z.befund(MATERIAL, KRITISCH, f"{kopf} – {rest}.", quelle, links + bestell_links(zulauf), stand)
