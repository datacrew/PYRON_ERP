"""Auftragsarten des Druckmoduls für die Job-Queue (``apps/jobs``)."""
from apps.jobs.registry import JobFehler, jobtyp

from . import services


@jobtyp("druck.senden", "Druckauftrag senden", max_versuche=1,
        beschreibung="Übergibt einen Druckauftrag an den CUPS-Server.")
def senden(k):
    try:
        auftrag = int(k.parameter["auftrag"])
    except (KeyError, TypeError, ValueError) as exc:
        raise JobFehler("Parameter „auftrag“ (ID des Druckauftrags) fehlt.") from exc
    ergebnis = services.senden(auftrag)
    if ergebnis.get("fehler"):
        raise JobFehler(ergebnis["fehler"])
    return ergebnis


@jobtyp("druck.status", "Druckstatus abgleichen", max_versuche=1, sperre="druck_status", zeitplanbar=True,
        beschreibung="Fragt den Status gesendeter Druckaufträge beim CUPS-Server ab (gedruckt, Fehler, abgebrochen).")
def status(k):
    return services.offene_abgleichen()
