"""Auftragsarten Gefahrgut (Job-Queue, P5 Feature E4)."""
from apps.core.permissions import hat_recht
from apps.jobs.registry import JobFehler, jobtyp


@jobtyp("gefahrgut.sdb_pruefung", "Sicherheitsdatenblätter prüfen", max_versuche=1, sperre="gefahrgut_sdb",
        zeitplanbar=True,
        beschreibung="Ermittelt veraltete, fehlende und bald zu prüfende Sicherheitsdatenblätter der Gefahrgutartikel "
                     "und benachrichtigt die Benutzer mit dem Recht „Gefahrgutdaten pflegen“ per E-Mail.")
def sdb_pruefung(k):
    from . import services

    # Zeitplanläufe laufen ohne Benutzer (Systemlauf); manuell eingereihte Läufe prüfen das Recht erneut.
    if k.benutzer is not None and (not k.benutzer.is_active or not hat_recht(k.benutzer, "gefahrgut", "aendern")):
        raise JobFehler("Keine Berechtigung (mehr) für die SDB-Prüfung.")
    if k.benutzer is None and not k.job.zeitplan_id:
        raise JobFehler("SDB-Prüfungen ohne Benutzer sind nur über einen Zeitplan zulässig.")
    return services.sdb_pruefung(benutzer=k.benutzer, fortschritt=k.fortschritt)
