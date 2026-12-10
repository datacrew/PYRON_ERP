"""Standardberichte Intercompany (nur lesend): IC-Salden, Eliminierungsliste und IC-Verrechnungen."""
from apps.reporting.registry import Spalte, bericht


@bericht("intercompany.salden", "IC-Salden je Gesellschaft", modul="intercompany", filter=["stichtag"],
         spalten=[Spalte("kuerzel", "Kürzel"), Spalte("gesellschaft", "Gesellschaft"),
                  Spalte("ic_forderung", "IC-Forderungskonto", "geld", summe=True),
                  Spalte("ic_verbindlichkeit", "IC-Verbindlichkeitskonto", "geld", summe=True),
                  Spalte("personenkonten", "Debitor/Kreditor", "geld", summe=True),
                  Spalte("saldo", "Saldo", "geld", summe=True)],
         beschreibung="Soll − Haben je verbundener Gesellschaft zum Stichtag (positiv = Forderung gegen den Partner)")
def salden(f):
    from . import services
    from .models import Gesellschaft

    zeilen = [{"kuerzel": z["gesellschaft"].kuerzel, "gesellschaft": z["gesellschaft"].name,
               "ic_forderung": z["ic_forderung"], "ic_verbindlichkeit": z["ic_verbindlichkeit"],
               "personenkonten": z["personenkonten"], "saldo": z["saldo"]}
              for z in services.salden(Gesellschaft.objects.filter(ist_eigene=False).order_by("kuerzel"),
                                       f["stichtag"])]
    return {"zeilen": zeilen}


@bericht("intercompany.eliminierung", "Eliminierungsliste (Konsolidierungsvorbereitung)", modul="intercompany",
         filter=["von", "bis"],
         spalten=[Spalte("kuerzel", "Kürzel"), Spalte("gesellschaft", "Gesellschaft"),
                  Spalte("konsolidierung", "Konsolidierung"), Spalte("quote", "Quote %", "zahl"),
                  Spalte("forderungen", "Forderungen", "geld", summe=True),
                  Spalte("verbindlichkeiten", "Verbindlichkeiten", "geld", summe=True),
                  Spalte("innenumsatz", "Innenumsatz", "geld", summe=True),
                  Spalte("innenaufwand", "Innenaufwand", "geld", summe=True),
                  Spalte("zu_eliminieren_schulden", "Schuldenkons.", "geld", summe=True),
                  Spalte("zu_eliminieren_ergebnis", "Aufwands-/Ertragskons.", "geld", summe=True)],
         beschreibung="Salden zum Stichtag „Bis“ und Innenumsätze/-aufwand im Zeitraum, gewichtet mit der "
                      "Konsolidierungsquote")
def eliminierung(f):
    from . import services

    daten = services.eliminierungsliste(f["von"], f["bis"])
    zeilen = [{"kuerzel": z["gesellschaft"].kuerzel, "gesellschaft": z["gesellschaft"].name,
               "konsolidierung": z["gesellschaft"].get_konsolidierung_display(), "quote": z["quote"],
               **{k: z[k] for k in ("forderungen", "verbindlichkeiten", "innenumsatz", "innenaufwand",
                                    "zu_eliminieren_schulden", "zu_eliminieren_ergebnis")}}
              for z in daten["zeilen"]]
    return {"zeilen": zeilen}


@bericht("intercompany.verrechnungen", "IC-Verrechnungen nach Gesellschaft und Art", modul="intercompany",
         filter=["von", "bis"],
         spalten=[Spalte("gesellschaft", "Gesellschaft"), Spalte("richtung", "Richtung"), Spalte("art", "Art"),
                  Spalte("anzahl", "Anzahl", "zahl", summe=True), Spalte("netto", "Netto", "geld", summe=True),
                  Spalte("steuer", "Steuer", "geld", summe=True), Spalte("brutto", "Brutto", "geld", summe=True)],
         beschreibung="Gebuchte, nicht stornierte IC-Verrechnungen mit Belegdatum im Zeitraum")
def verrechnungen(f):
    from django.db.models import Count, Sum

    from .models import ICVerrechnung

    richtung = {ICVerrechnung.Richtung.FORDERUNG: "Forderung", ICVerrechnung.Richtung.VERBINDLICHKEIT:
                "Verbindlichkeit"}
    arten = dict(ICVerrechnung.Art.choices)
    qs = (ICVerrechnung.objects.filter(status=ICVerrechnung.Status.GEBUCHT, datum__gte=f["von"], datum__lte=f["bis"])
          .values("gesellschaft__kuerzel", "richtung", "art")
          .annotate(anzahl=Count("pk"), netto=Sum("betrag_netto"), steuer=Sum("betrag_steuer"),
                    brutto=Sum("betrag_brutto")).order_by("gesellschaft__kuerzel", "richtung", "art"))
    zeilen = [{"gesellschaft": z["gesellschaft__kuerzel"], "richtung": richtung.get(z["richtung"], z["richtung"]),
               "art": arten.get(z["art"], z["art"]), "anzahl": z["anzahl"], "netto": z["netto"],
               "steuer": z["steuer"], "brutto": z["brutto"]} for z in qs]
    return {"zeilen": zeilen}
