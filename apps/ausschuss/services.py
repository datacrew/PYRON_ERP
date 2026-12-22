"""Geschäftslogik der Ausschuss- und Nacharbeitsanalyse (P6 Feature D1).

Mengenquelle ist ausschließlich ``produktion.Rueckmeldung`` (Gut-, Ausschuss-, Nacharbeitsmenge, Ausschussgrund,
Zeitpunkt, Arbeitsgang → Auftrag → Artikel, Arbeitsplatz). Das Modul speichert keine Mengen; Befunde ergänzen eine
Rückmeldung nur um Fehlerart, Ursache, Maßnahme und Verknüpfungen (8D-Report, Lieferantenreklamation).

Rechenregeln (gleiche Formeln wie Kennzahl „Ausschussquote“ und Bericht „Ausschussauswertung“, ``apps.kennzahlen``):

* Ausschussquote  = Ausschuss / (Gut + Ausschuss) × 100 – Nacharbeit zählt nicht als Ausschuss.
* Nacharbeitsquote = Nacharbeit / (Gut + Ausschuss) × 100 (bezogen auf die gefertigte Menge).
* Der Nenner (Gut + Ausschuss) wird immer über **alle** Rückmeldungen der Gruppe gebildet, auch wenn nach Grund oder
  Fehlerart gefiltert wird; bei Gruppierung nach Grund bzw. Fehlerart ist der Nenner die gesamte gefertigte Menge des
  Filters. Ohne Grund-/Fehlerartfilter entspricht die Gesamtquote damit exakt der Kennzahl „Ausschussquote“.
* Wirksamer Grund einer Rückmeldung = Ausschussgrund der Rückmeldung, bei reiner Nacharbeit der Grund der Fehlerart
  des Befunds, sonst „ungeklärt“.
* Linie = ``hallenmonitor.Produktionslinie`` über die Arbeitsplatz-Zuordnung. Gehört ein Arbeitsplatz mehreren
  Linien an, erscheint seine Menge bei jeder dieser Linien (Summen werden immer ohne Mehrfachzählung gebildet).

Alle Auswertungen arbeiten mit einer festen Zahl von Aggregat-Abfragen. Das Feld ``Rueckmeldung.mitarbeiter`` wird nie
gelesen – es gibt keine Auswertungen je Person.
"""
import csv
import io
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import CharField, Count, F, Q, Sum, Value
from django.db.models.functions import Coalesce, NullIf, TruncDay, TruncMonth, TruncWeek
from django.utils import timezone

from apps.kennzahlen import formeln
from apps.produktion.models import Rueckmeldung
from apps.produktion.services import _zeitraum

from .models import AusschussFehler, Befund, Befundprotokoll, Fehlerart

MODUL = "ausschuss"
NULL = Decimal(0)
S = Befund.Status
P = Befundprotokoll.Aktion

#: Standardwerte (überschreibbar per ``settings.ERP_AUSSCHUSS_<NAME>``)
STANDARDS = {
    "STANDARD_TAGE": 30,        # Standardzeitraum: die letzten 30 Tage bis heute
    "MAX_ZEITRAUM_TAGE": 366,   # längster wählbarer Zeitraum
    "MAX_ZEILEN": 200,          # höchstens so viele Gruppen in Anzeige und CSV (Rest als Hinweis)
}

GRUPPIERUNGEN = {
    "artikel": "Artikel",
    "linie": "Produktionslinie",
    "arbeitsplatz": "Arbeitsplatz",
    "auftrag": "Fertigungsauftrag",
    "grund": "Ausschussgrund",
    "fehlerart": "Fehlerart",
    "tag": "Tag",
    "woche": "Kalenderwoche",
    "monat": "Monat",
}
ZEIT_GRUPPIERUNGEN = {"tag": TruncDay, "woche": TruncWeek, "monat": TruncMonth}
BEZUEGE = {"ausschuss": "Ausschuss", "nacharbeit": "Nacharbeit"}
UNGEKLAERT = "Ohne Befund / ungeklärt"


def einstellung(name):
    return int(getattr(settings, f"ERP_AUSSCHUSS_{name}", STANDARDS[name]))


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


# ------------------------------------------------------------------ Filter

@dataclass(frozen=True)
class AnalyseFilter:
    von: date
    bis: date
    linie: int | None = None
    arbeitsplatz: int | None = None
    artikel: int | None = None
    auftrag: int | None = None
    grund: str = ""
    fehlerart: int | None = None

    @classmethod
    def standard(cls, heute=None, **werte):
        bis = heute or timezone.localdate()
        return cls(von=bis - timedelta(days=einstellung("STANDARD_TAGE") - 1), bis=bis, **werte)

    def pruefen(self):
        if self.bis < self.von:
            raise AusschussFehler("„Bis“ darf nicht vor „Von“ liegen.")
        if (self.bis - self.von).days >= einstellung("MAX_ZEITRAUM_TAGE"):
            raise AusschussFehler(f"Höchstens {einstellung('MAX_ZEITRAUM_TAGE')} Tage je Auswertung.")
        if self.grund and self.grund not in Rueckmeldung.Grund.values:
            raise AusschussFehler(f"Unbekannter Ausschussgrund „{self.grund}“.")
        return self


def _grund_ausdruck():
    """Wirksamer Grund: Ausschussgrund der Rückmeldung, sonst Grund der Fehlerart des Befunds, sonst ''."""
    return Coalesce(NullIf("ausschuss_grund", Value("")), "befund__fehlerart__grund", Value(""),
                    output_field=CharField())


def basis(f):
    """Alle Rückmeldungen im Zeitraum mit Linien-, Arbeitsplatz-, Artikel- und Auftragsfilter (Nenner)."""
    anfang, ende = _zeitraum(f.von, f.bis)
    qs = Rueckmeldung.objects.filter(zeitpunkt__gte=anfang, zeitpunkt__lt=ende)
    if f.linie:
        from apps.stammdaten.models import Arbeitsplatz
        qs = qs.filter(arbeitsgang__arbeitsplatz__in=Arbeitsplatz.objects.filter(
            produktionslinien=f.linie).values("pk"))
    if f.arbeitsplatz:
        qs = qs.filter(arbeitsgang__arbeitsplatz_id=f.arbeitsplatz)
    if f.artikel:
        qs = qs.filter(arbeitsgang__auftrag__artikel_id=f.artikel)
    if f.auftrag:
        qs = qs.filter(arbeitsgang__auftrag_id=f.auftrag)
    return qs


def betroffene(f):
    """Rückmeldungen mit Ausschuss oder Nacharbeit, zusätzlich nach Grund/Fehlerart gefiltert (Zähler)."""
    qs = basis(f).filter(Q(ausschuss_menge__gt=0) | Q(nacharbeit_menge__gt=0))
    if f.grund:
        qs = qs.annotate(grund_wirksam=_grund_ausdruck()).filter(grund_wirksam=f.grund)
    if f.fehlerart:
        qs = qs.filter(befund__fehlerart_id=f.fehlerart)
    return qs


# ------------------------------------------------------------------ Auswertung

_SCHLUESSEL = {
    "artikel": "arbeitsgang__auftrag__artikel_id",
    "linie": "arbeitsgang__arbeitsplatz__produktionslinien",
    "arbeitsplatz": "arbeitsgang__arbeitsplatz_id",
    "auftrag": "arbeitsgang__auftrag_id",
    "fehlerart": "befund__fehlerart_id",
}


def _gruppiert(qs, gruppierung, felder):
    if gruppierung in ZEIT_GRUPPIERUNGEN:
        qs = qs.annotate(gruppe=ZEIT_GRUPPIERUNGEN[gruppierung]("zeitpunkt"))
    elif gruppierung == "grund":
        qs = qs.annotate(gruppe=_grund_ausdruck())
    else:
        qs = qs.annotate(gruppe=F(_SCHLUESSEL[gruppierung]))
    return {z["gruppe"]: z for z in qs.order_by().values("gruppe").annotate(**felder)}


def _zeitspanne(gruppierung, k):
    tag = timezone.localtime(k).date() if hasattr(k, "hour") else k
    if gruppierung == "woche":
        jahr, kw, _ = tag.isocalendar()
        return f"KW {kw:02d}/{jahr}", tag, tag + timedelta(days=6)
    if gruppierung == "monat":
        folge = (tag.replace(day=28) + timedelta(days=4)).replace(day=1)
        return f"{tag:%m/%Y}", tag, folge - timedelta(days=1)
    return f"{tag:%d.%m.%Y}", tag, tag


def _bezeichnungen(gruppierung, schluessel, f):
    """Anzeige und Drilldown-Parameter (für die Rückmeldungsliste) je Gruppe – höchstens eine Abfrage."""
    ids = [k for k in schluessel if k is not None]
    if gruppierung == "grund":
        namen = dict(Rueckmeldung.Grund.choices)
        return {k: (namen.get(k, UNGEKLAERT) if k else UNGEKLAERT, {"grund": k} if k else None) for k in schluessel}
    if gruppierung in ZEIT_GRUPPIERUNGEN:
        ergebnis = {}
        for k in schluessel:
            text, von, bis = _zeitspanne(gruppierung, k)
            ergebnis[k] = (text, {"von": max(von, f.von).isoformat(), "bis": min(bis, f.bis).isoformat()})
        return ergebnis
    namen = {}
    if gruppierung == "artikel":
        from apps.stammdaten.models import Artikel
        namen = {a.pk: (f"{a.artikelnummer} {a.bezeichnung}", {"artikel": a.artikelnummer})
                 for a in Artikel.objects.filter(pk__in=ids)}
    elif gruppierung == "arbeitsplatz":
        from apps.stammdaten.models import Arbeitsplatz
        namen = {a.pk: (str(a), {"arbeitsplatz": a.pk}) for a in Arbeitsplatz.objects.filter(pk__in=ids)}
    elif gruppierung == "linie":
        from apps.hallenmonitor.models import Produktionslinie
        namen = {li.pk: (str(li), {"linie": li.pk}) for li in Produktionslinie.objects.filter(pk__in=ids)}
    elif gruppierung == "auftrag":
        from apps.produktion.models import Fertigungsauftrag
        namen = {fa.pk: (f"{fa.nummer} – {fa.artikel.artikelnummer}", {"auftrag": fa.nummer})
                 for fa in Fertigungsauftrag.objects.filter(pk__in=ids).select_related("artikel")}
    elif gruppierung == "fehlerart":
        namen = {fa.pk: (str(fa), {"fehlerart": fa.pk}) for fa in Fehlerart.objects.filter(pk__in=ids)}
    leer = {"fehlerart": (UNGEKLAERT, {"ohne_befund": "1"}), "linie": ("Keiner Linie zugeordnet", None)}.get(
        gruppierung, ("–", None))
    return {k: namen.get(k, (f"#{k}", None)) if k is not None else leer for k in schluessel}


def auswerten(f, gruppierung="artikel", bezug="ausschuss"):
    """Auswertung je Gruppe mit Summen, Quoten und Pareto (kumulierter Anteil am Ausschuss bzw. an der Nacharbeit).

    Feste Zahl von Abfragen: Summen Nenner, Summen Zähler, Gruppen Nenner, Gruppen Zähler, Bezeichnungen.
    """
    f.pruefen()
    if gruppierung not in GRUPPIERUNGEN:
        raise AusschussFehler(f"Unbekannte Gruppierung „{gruppierung}“.")
    if bezug not in BEZUEGE:
        raise AusschussFehler(f"Unbekannter Bezug „{bezug}“.")
    nenner_qs, zaehler_qs = basis(f), betroffene(f)
    n = nenner_qs.aggregate(gut=Sum("gut_menge"), ausschuss=Sum("ausschuss_menge"))
    z = zaehler_qs.aggregate(ausschuss=Sum("ausschuss_menge"), nacharbeit=Sum("nacharbeit_menge"),
                             anzahl=Count("pk"), mit_befund=Count("befund"),
                             offen=Count("befund", filter=Q(befund__status=S.OFFEN)))
    gefertigt = (n["gut"] or NULL) + (n["ausschuss"] or NULL)
    summe = {
        "gut": n["gut"] or NULL, "gefertigt": gefertigt,
        "ausschuss": z["ausschuss"] or NULL, "nacharbeit": z["nacharbeit"] or NULL,
        "anzahl": z["anzahl"], "mit_befund": z["mit_befund"], "ohne_befund": z["anzahl"] - z["mit_befund"],
        "befunde_offen": z["offen"],
    }
    summe["ausschussquote"] = formeln.runden(formeln.quote(summe["ausschuss"], gefertigt), 2)
    summe["nacharbeitsquote"] = formeln.runden(formeln.quote(summe["nacharbeit"], gefertigt), 2)
    summe["befundquote"] = formeln.runden(formeln.quote(z["mit_befund"], z["anzahl"]), 1)

    zaehler = _gruppiert(zaehler_qs, gruppierung, {
        "ausschuss": Sum("ausschuss_menge"), "nacharbeit": Sum("nacharbeit_menge"), "anzahl": Count("pk"),
        "mit_befund": Count("befund")})
    gesamt_nenner = gruppierung in ("grund", "fehlerart")
    nenner = {} if gesamt_nenner else _gruppiert(nenner_qs, gruppierung, {
        "gut": Sum("gut_menge"), "ausschuss": Sum("ausschuss_menge")})
    zeilen = []
    for key, werte in zaehler.items():
        if gesamt_nenner:
            gef = gefertigt
        else:
            nz = nenner.get(key, {})
            gef = (nz.get("gut") or NULL) + (nz.get("ausschuss") or NULL)
        zeilen.append({
            "schluessel": key, "gefertigt": gef,
            "ausschuss": werte["ausschuss"] or NULL, "nacharbeit": werte["nacharbeit"] or NULL,
            "anzahl": werte["anzahl"], "ohne_befund": werte["anzahl"] - werte["mit_befund"],
            "ausschussquote": formeln.runden(formeln.quote(werte["ausschuss"] or NULL, gef), 2),
            "nacharbeitsquote": formeln.runden(formeln.quote(werte["nacharbeit"] or NULL, gef), 2),
        })
    if gruppierung in ZEIT_GRUPPIERUNGEN:
        zeilen.sort(key=lambda r: r["schluessel"])
    else:
        zeilen.sort(key=lambda r: (-r[bezug], -r["ausschuss" if bezug == "nacharbeit" else "nacharbeit"],
                                   str(r["schluessel"])))
    max_zeilen = einstellung("MAX_ZEILEN")
    weitere = max(len(zeilen) - max_zeilen, 0)
    zeilen = zeilen[:max_zeilen]
    namen = _bezeichnungen(gruppierung, [r["schluessel"] for r in zeilen], f)
    basis_bezug, kumuliert = summe[bezug], NULL
    for r in zeilen:
        r["bezeichnung"], r["drill"] = namen[r["schluessel"]]
        r["anteil"] = formeln.runden(formeln.quote(r[bezug], basis_bezug), 1)
        kumuliert += r[bezug]
        r["kumuliert"] = formeln.runden(formeln.quote(kumuliert, basis_bezug), 1)
    return {"filter": f, "gruppierung": gruppierung, "gruppierung_text": GRUPPIERUNGEN[gruppierung],
            "bezug": bezug, "bezug_text": BEZUEGE[bezug], "summe": summe, "zeilen": zeilen, "weitere": weitere,
            "mehrfach_linie": gruppierung == "linie"}


def als_csv(ergebnis):
    """CSV (Semikolon, UTF-8 mit BOM, deutsches Dezimalkomma) der Auswertung."""
    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";")

    def zahl(wert):
        return "" if wert is None else f"{Decimal(wert).normalize():f}".replace(".", ",")

    f = ergebnis["filter"]
    w.writerow([f"Ausschuss- und Nacharbeitsanalyse {f.von:%d.%m.%Y}–{f.bis:%d.%m.%Y}",
                f"Gruppierung: {ergebnis['gruppierung_text']}", f"Pareto nach: {ergebnis['bezug_text']}"])
    w.writerow([ergebnis["gruppierung_text"], "Gefertigt (Gut+Ausschuss)", "Ausschuss", "Ausschussquote %",
                "Nacharbeit", "Nacharbeitsquote %", "Rückmeldungen", "davon ohne Befund", "Anteil %",
                "kumuliert %"])
    for r in ergebnis["zeilen"]:
        w.writerow([r["bezeichnung"], zahl(r["gefertigt"]), zahl(r["ausschuss"]), zahl(r["ausschussquote"]),
                    zahl(r["nacharbeit"]), zahl(r["nacharbeitsquote"]), r["anzahl"], r["ohne_befund"],
                    zahl(r["anteil"]), zahl(r["kumuliert"])])
    s = ergebnis["summe"]
    w.writerow(["Summe", zahl(s["gefertigt"]), zahl(s["ausschuss"]), zahl(s["ausschussquote"]),
                zahl(s["nacharbeit"]), zahl(s["nacharbeitsquote"]), s["anzahl"], s["ohne_befund"], "", ""])
    if ergebnis["weitere"]:
        w.writerow([f"{ergebnis['weitere']} weitere Gruppen nicht ausgegeben (Höchstzahl erreicht)."])
    return "\ufeff" + puffer.getvalue()


# ------------------------------------------------------------------ Befunde

BEFUND_FELDER = ("fehlerart", "ursache", "massnahme", "achtd", "abweichung")


def _text(wert):
    if wert is None or wert == "":
        return ""
    return str(wert)


def _fehlerart_pruefen(rm, fehlerart, neu=True):
    if fehlerart is None:
        raise AusschussFehler("Bitte eine Fehlerart wählen.")
    if neu and not fehlerart.aktiv:
        raise AusschussFehler(f"Die Fehlerart {fehlerart.code} ist inaktiv.")
    if rm.ausschuss_menge > 0 and fehlerart.grund != rm.ausschuss_grund:
        raise AusschussFehler(
            f"Die Fehlerart {fehlerart.code} gehört zum Grund „{fehlerart.get_grund_display()}“, die Rückmeldung "
            f"wurde mit „{rm.get_ausschuss_grund_display()}“ erfasst. Bitte eine passende Fehlerart wählen "
            "(der Grund selbst wird in der Rückmeldung geführt).")


def befund_anlegen(rm, benutzer=None, **daten):
    """Legt den Befund zu einer Rückmeldung mit Ausschuss oder Nacharbeit an."""
    unbekannt = set(daten) - set(BEFUND_FELDER)
    if unbekannt:
        raise AusschussFehler(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}")
    with transaction.atomic():
        rm = Rueckmeldung.objects.select_for_update().get(pk=rm.pk)
        if rm.ausschuss_menge <= 0 and rm.nacharbeit_menge <= 0:
            raise AusschussFehler("Befunde sind nur für Rückmeldungen mit Ausschuss oder Nacharbeit möglich.")
        if Befund.objects.filter(rueckmeldung=rm).exists():
            raise AusschussFehler("Zu dieser Rückmeldung gibt es bereits einen Befund.")
        _fehlerart_pruefen(rm, daten.get("fehlerart"))
        b = Befund.objects.create(rueckmeldung=rm, erstellt_von=_benutzer(benutzer),
                                  fehlerart=daten["fehlerart"], ursache=(daten.get("ursache") or "").strip(),
                                  massnahme=(daten.get("massnahme") or "").strip(), achtd=daten.get("achtd"),
                                  abweichung=daten.get("abweichung"))
        Befundprotokoll.objects.create(befund=b, benutzer=_benutzer(benutzer), aktion=P.ANGELEGT,
                                       text=f"Fehlerart {b.fehlerart.code}")
    return b


def _sperren(befund):
    return Befund.objects.select_for_update().select_related("rueckmeldung", "fehlerart").get(pk=befund.pk)


def befund_aendern(befund, benutzer=None, **daten):
    """Ändert einen offenen Befund; jede Änderung wird mit Vorher/Nachher protokolliert."""
    unbekannt = set(daten) - set(BEFUND_FELDER)
    if unbekannt:
        raise AusschussFehler(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}")
    with transaction.atomic():
        b = _sperren(befund)
        if not b.ist_offen:
            raise AusschussFehler("Der Befund ist abgeschlossen – bitte zuerst wiedereröffnen.")
        aenderungen = {}
        for feld, neu in daten.items():
            if feld in ("ursache", "massnahme"):
                neu = (neu or "").strip()
            alt = getattr(b, feld)
            if alt != neu:
                if feld == "fehlerart":
                    _fehlerart_pruefen(b.rueckmeldung, neu, neu=neu != alt)
                aenderungen[feld] = [_text(alt), _text(neu)]
                setattr(b, feld, neu)
        if not aenderungen:
            return b
        b.save()
        Befundprotokoll.objects.create(befund=b, benutzer=_benutzer(benutzer), aktion=P.GEAENDERT,
                                       aenderungen=aenderungen, text=", ".join(sorted(aenderungen)))
    return b


def befund_abschliessen(befund, benutzer=None):
    with transaction.atomic():
        b = _sperren(befund)
        if not b.ist_offen:
            raise AusschussFehler("Der Befund ist bereits abgeschlossen.")
        fehlend = [n for n, w in (("Ursache", b.ursache), ("Maßnahme", b.massnahme)) if not w.strip()]
        if fehlend:
            raise AusschussFehler(f"Zum Abschluss fehlt: {', '.join(fehlend)}.")
        b.status, b.abgeschlossen_am, b.abgeschlossen_von = S.ABGESCHLOSSEN, timezone.now(), _benutzer(benutzer)
        b.save()
        Befundprotokoll.objects.create(befund=b, benutzer=_benutzer(benutzer), aktion=P.ABGESCHLOSSEN)
    return b


def befund_wiedereroeffnen(befund, benutzer=None, grund=""):
    grund = (grund or "").strip()
    if not grund:
        raise AusschussFehler("Bitte einen Grund für das Wiedereröffnen angeben.")
    with transaction.atomic():
        b = _sperren(befund)
        if b.ist_offen:
            raise AusschussFehler("Der Befund ist nicht abgeschlossen.")
        b.status, b.abgeschlossen_am, b.abgeschlossen_von = S.OFFEN, None, None
        b.save()
        Befundprotokoll.objects.create(befund=b, benutzer=_benutzer(benutzer), aktion=P.WIEDEREROEFFNET,
                                       text=grund[:500])
    return b


def achtd_aus_befund(befund, benutzer=None):
    """Legt einen internen 8D-Report (Nummer über den Nummernkreis ACHTD) an und verknüpft ihn mit dem Befund.

    D2 wird aus Rückmeldung und Befund vorbelegt; weitere Befunde können denselben 8D-Report referenzieren.
    """
    from apps.pruefmittel import services as pruefmittel
    from apps.pruefmittel.models import AchtDReport

    with transaction.atomic():
        b = _sperren(befund)
        if not b.ist_offen:
            raise AusschussFehler("Der Befund ist abgeschlossen – bitte zuerst wiedereröffnen.")
        if b.achtd_id:
            raise AusschussFehler("Der Befund ist bereits mit einem 8D-Report verknüpft.")
        rm = Rueckmeldung.objects.select_related("arbeitsgang__auftrag__artikel", "arbeitsgang__arbeitsplatz").get(
            pk=b.rueckmeldung_id)
        ag, fa = rm.arbeitsgang, rm.arbeitsgang.auftrag
        problem = (f"{b.fehlerart} am Arbeitsgang {ag.code} von Fertigungsauftrag {fa.nummer} "
                   f"({fa.artikel.artikelnummer} {fa.artikel.bezeichnung}), Rückmeldung vom "
                   f"{timezone.localtime(rm.zeitpunkt):%d.%m.%Y %H:%M}: "
                   f"Ausschuss {rm.ausschuss_menge.normalize():f}, Nacharbeit {rm.nacharbeit_menge.normalize():f}.")
        if b.ursache:
            problem += f"\nUrsache laut Befund: {b.ursache}"
        r = pruefmittel.achtd_anlegen(benutzer, art=AchtDReport.Art.INTERN, artikel=fa.artikel,
                                      titel=f"Ausschuss {b.fehlerart.code} – {fa.artikel.artikelnummer}"[:200],
                                      referenz=fa.nummer[:80], d2_problem=problem, d3_sofort=b.massnahme)
        b.achtd = r
        b.save()
        Befundprotokoll.objects.create(befund=b, benutzer=_benutzer(benutzer), aktion=P.ACHTD,
                                       aenderungen={"achtd": ["", r.nummer]}, text=f"8D-Report {r.nummer}")
    return r


def offene_rueckmeldungen(f):
    """Rückmeldungen mit Ausschuss oder Nacharbeit ohne Befund (Arbeitsvorrat der Qualitätssicherung)."""
    return betroffene(f).filter(befund__isnull=True)
