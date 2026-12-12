"""Auftragsarten Prüfmittel & QS-Dokumentation (Job-Queue, P5 Feature E6)."""
from apps.core.permissions import hat_recht
from apps.jobs.registry import JobFehler, jobtyp


@jobtyp("pruefmittel.faelligkeit", "Kalibrierfälligkeiten prüfen", max_versuche=1,
        sperre="pruefmittel_faelligkeit", zeitplanbar=True,
        beschreibung="Prüft alle aktiven Prüfmittel: überfällige werden gesperrt (nicht mehr verwendbar), bald "
                     "fällige werden gemeldet (Benachrichtigung über das Ereignis pruefmittel.faellig).")
def faelligkeit(k):
    from . import services

    # Zeitplanläufe laufen ohne Benutzer (Systemlauf); manuell eingereihte Läufe prüfen das Recht erneut.
    if k.benutzer is not None and (not k.benutzer.is_active or not hat_recht(k.benutzer, "pruefmittel", "aendern")):
        raise JobFehler("Keine Berechtigung (mehr) für die Fälligkeitsprüfung.")
    if k.benutzer is None and not k.job.zeitplan_id:
        raise JobFehler("Fälligkeitsprüfungen ohne Benutzer sind nur über einen Zeitplan zulässig.")
    erg = services.faelligkeiten_pruefen(benutzer=k.benutzer, fortschritt=k.fortschritt)
    return {"meldung": erg.meldung, **erg.als_dict()}
