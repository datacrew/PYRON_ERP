"""Auftragsarten des Datenqualitäts-Cockpits (Job-Queue, P6 Feature D4)."""
from apps.core.permissions import hat_recht
from apps.jobs.registry import JobFehler, jobtyp


@jobtyp("datenqualitaet.pruefung", "Datenqualität prüfen", max_versuche=1, sperre="datenqualitaet_pruefung",
        zeitplanbar=True,
        beschreibung="Führt alle Prüfregeln des Datenqualitäts-Cockpits aus (Stammdaten, Einstellungen, GoBD-Trigger, "
                     "Hash-Ketten): neue Befunde anlegen, behobene automatisch schließen. Ändert keine Fachdaten.")
def pruefung(k):
    from . import services

    # Zeitplanläufe laufen ohne Benutzer (Systemlauf); manuell eingereihte Läufe prüfen das Recht erneut.
    if k.benutzer is None:
        if not k.job.zeitplan_id:
            raise JobFehler("Prüfläufe ohne Benutzer sind nur über einen Zeitplan zulässig.")
    elif not k.benutzer.is_active or not hat_recht(k.benutzer, services.MODUL, "aendern"):
        raise JobFehler("Keine Berechtigung (mehr) zum Starten der Datenqualitätsprüfung.")
    lauf = services.pruefen(benutzer=k.benutzer, fortschritt=k.fortschritt)
    return {"meldung": services.lauf_meldung(lauf), "lauf": lauf.pk, "neu": lauf.neu, "behoben": lauf.behoben,
            "offen": lauf.offen, "fehler": lauf.fehler}
