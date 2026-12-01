"""Auftragsarten der Produktion (Job-Queue): Kapazitäts-Neuplanung vieler Aufträge im Hintergrund."""
from apps.core.permissions import hat_recht
from apps.jobs.registry import JobFehler, jobtyp

from . import planung


@jobtyp("produktion.neuplanung", "Kapazitäts-Neuplanung", max_versuche=1, sperre="kapazitaet_neuplanung",
        beschreibung="Terminiert alle offenen Fertigungsaufträge nach Endtermin neu (fixierte Arbeitsgänge bleiben).")
def neuplanung(k):
    if k.benutzer is None or not k.benutzer.is_active or not hat_recht(k.benutzer, "produktion", "aendern"):
        raise JobFehler("Keine Berechtigung (mehr) für die Kapazitätsplanung.")
    richtung = k.parameter.get("richtung", planung.VORWAERTS)
    if richtung not in planung.RICHTUNGEN:
        raise JobFehler("Unbekannte Terminierungsrichtung.")
    k.fortschritt(1, "Aufträge werden gelesen")
    erg = planung.neuplanung(k.parameter.get("auftraege"), richtung, bool(k.parameter.get("begrenzt", True)),
                             benutzer=k.benutzer, fortschritt=k.fortschritt)
    erg["meldung"] = (f"{erg['geplant']} von {erg['auftraege']} Aufträgen terminiert, {erg['gefaehrdet']} mit "
                      f"gefährdetem Endtermin, {len(erg['fehler'])} Fehler.")
    return erg
