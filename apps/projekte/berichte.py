"""Standardbericht Projekte: Budget vs. Ist je Projekt (nur lesend)."""
from apps.reporting.registry import Spalte, bericht


@bericht("projekte.budget", "Projekte Budget vs. Ist", modul="projekte", filter=["von", "bis", "kunde"],
         spalten=[Spalte("nummer", "Projekt"), Spalte("titel", "Titel"), Spalte("kunde", "Kunde"),
                  Spalte("status", "Status"), Spalte("start", "Start"), Spalte("ende", "Ende"),
                  Spalte("budget", "Budget", "geld", summe=True), Spalte("ist", "Ist", "geld", summe=True),
                  Spalte("obligo", "Obligo", "geld", summe=True), Spalte("rest", "Rest", "geld", summe=True),
                  Spalte("verbrauch", "Verbrauch", "prozent"),
                  Spalte("auftragswert", "Auftragswert", "geld", summe=True)],
         beschreibung="Projekte (ohne abgebrochene), deren Laufzeit den Zeitraum von–bis berührt: Budget, Ist "
                      "(Rechnungen, FA-Material und -Zeiten, Projektbuchungen), Obligo (bestellt, noch nicht "
                      "berechnet), Rest und Verbrauch in % (Ist + Obligo)")
def budget(f):
    from .auswertung import kennzahlen
    from .models import Projekt

    qs = Projekt.objects.exclude(status=Projekt.Status.ABGEBROCHEN).filter(start__lte=f["bis"], ende__gte=f["von"])
    if f.get("kunde"):
        qs = qs.filter(kunde=f["kunde"])
    projekte = list(qs.select_related("kunde").order_by("start", "nummer"))
    kz = kennzahlen(projekte)
    return {"zeilen": [{"nummer": p.nummer, "titel": p.titel, "kunde": p.kunde.name if p.kunde else "",
                        "status": p.get_status_display(), "start": p.start.strftime("%d.%m.%Y"),
                        "ende": p.ende.strftime("%d.%m.%Y"), "budget": kz[p.pk].budget_summe,
                        "ist": kz[p.pk].ist_summe, "obligo": kz[p.pk].obligo_summe, "rest": kz[p.pk].rest,
                        "verbrauch": kz[p.pk].verbrauch, "auftragswert": kz[p.pk].auftragswert}
                       for p in projekte]}
