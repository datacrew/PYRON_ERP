"""Auftragsarten der Zeiterfassungs-Compliance (Job-Queue): täglicher ArbZG-Prüflauf und Löschfristen."""
from datetime import date

from apps.jobs.registry import JobFehler, jobtyp

from . import services
from .models import ZeitFehler


def _datum(wert):
    try:
        return date.fromisoformat(wert) if wert else None
    except ValueError as exc:
        raise JobFehler(f"Ungültiges Datum „{wert}“.") from exc


@jobtyp("zeiterfassung.arbzg_pruefung", "ArbZG-Prüfung der Stempelzeiten", max_versuche=2,
        sperre="zeiterfassung_pruefung", zeitplanbar=True,
        beschreibung="Prüft die abgeschlossenen Anwesenheiten der letzten Tage auf Höchstarbeitszeit, Ruhezeit, "
                     "Pausen sowie Sonn- und Feiertagsarbeit und gleicht die Befunde ab.")
def arbzg_pruefung(k):
    try:
        lauf = services.pruefung_ausfuehren(_datum(k.parameter.get("von")), _datum(k.parameter.get("bis")),
                                            benutzer=k.benutzer)
    except ZeitFehler as exc:
        raise JobFehler(str(exc)) from exc
    return {"meldung": f"{lauf.tage} Arbeitstag(e) geprüft, {lauf.neu} neue(r) Befund(e), {lauf.entfallen} "
                       f"entfallen.", "lauf": lauf.pk, "neu": lauf.neu, "entfallen": lauf.entfallen}


@jobtyp("zeiterfassung.loeschfristen", "Löschfristen Zeitdaten", max_versuche=1, sperre="zeiterfassung_loeschen",
        zeitplanbar=True,
        beschreibung="Löscht Anwesenheiten, ArbZG-Befunde, Zugriffs- und Korrekturprotokoll nach Ablauf der "
                     "Aufbewahrungsfristen der aktiven Betriebsvereinbarung (ohne Vereinbarung: keine Löschung).")
def loeschfristen(k):
    if services.aktive_bv() is None:
        return {"meldung": "Keine Betriebsvereinbarung in Kraft – keine Löschung."}
    lauf = services.loeschlauf(benutzer=k.benutzer)
    return {"meldung": f"{lauf.summe} Datensatz/-sätze gelöscht.", "lauf": lauf.pk, **lauf.anzahl}
