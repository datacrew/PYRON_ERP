"""Auftragsarten der Vertragsverwaltung (Job-Queue, P5 Feature E9)."""
from apps.core.permissions import hat_recht
from apps.jobs.registry import JobFehler, jobtyp


@jobtyp("vertraege.fristen", "Vertragsfristen prüfen", max_versuche=1, sperre="vertraege_fristen", zeitplanbar=True,
        beschreibung="Verlängert Verträge mit Verlängerungsautomatik, beendet abgelaufene bzw. gekündigte Verträge "
                     "und erinnert die Verantwortlichen an anstehende Fristen (E-Mail über das Standard-"
                     "Versandpostfach, Ereignis vertraege.frist_faellig, Dashboard-Hinweis).")
def fristen(k):
    from . import services

    # Zeitplanläufe laufen ohne Benutzer (Systemlauf); manuell eingereihte Läufe prüfen das Recht erneut.
    if k.benutzer is not None and (not k.benutzer.is_active or not hat_recht(k.benutzer, "vertraege", "aendern")):
        raise JobFehler("Keine Berechtigung (mehr) für die Fristenprüfung der Verträge.")
    if k.benutzer is None and not k.job.zeitplan_id:
        raise JobFehler("Fristenprüfungen ohne Benutzer sind nur über einen Zeitplan zulässig.")
    erg = services.fristen_pruefen(benutzer=k.benutzer, fortschritt=k.fortschritt)
    return {"meldung": erg.meldung, **erg.als_dict()}
