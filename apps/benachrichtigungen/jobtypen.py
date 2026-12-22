"""Auftragsarten der Benachrichtigungszentrale (Job-Queue, P6 Feature D3)."""
from apps.core.permissions import hat_recht
from apps.jobs.registry import JobFehler, jobtyp


@jobtyp("benachrichtigungen.abgleich", "Benachrichtigungen abgleichen", max_versuche=1,
        sperre="benachrichtigungen_abgleich", zeitplanbar=True,
        beschreibung="Gleicht die Benachrichtigungszentrale aller berechtigten Benutzer mit den Quellmodulen ab "
                     "(Fehlteile, Freigaben, Wartung, Qualifikationen, Vertragsfristen, Schichtbuch): neue Hinweise "
                     "anlegen, erledigte Vorgänge kennzeichnen, optional E-Mail-Zusammenfassung.")
def abgleich(k):
    from . import services

    # Zeitplanläufe laufen ohne Benutzer (Systemlauf); manuell eingereihte Läufe prüfen das Recht erneut.
    if k.benutzer is None:
        if not k.job.zeitplan_id:
            raise JobFehler("Abgleiche ohne Benutzer sind nur über einen Zeitplan zulässig.")
        erg = services.alle_abgleichen(fortschritt=k.fortschritt)
    elif not k.benutzer.is_active or not hat_recht(k.benutzer, services.MODUL, "lesen"):
        raise JobFehler("Keine Berechtigung (mehr) für die Benachrichtigungszentrale.")
    elif hat_recht(k.benutzer, services.MODUL, "freigeben"):
        erg = services.alle_abgleichen(ausgeloest_von=k.benutzer, fortschritt=k.fortschritt)
    else:
        erg = services.alle_abgleichen(ausgeloest_von=k.benutzer, fortschritt=k.fortschritt,
                                       benutzer_liste=[k.benutzer])
    return {"meldung": erg.meldung, **erg.als_dict()}
