"""Auftragsarten des Einkaufs (Job-Queue, Feature 18)."""
from apps.core.permissions import hat_recht
from apps.jobs.registry import JobFehler, jobtyp
from apps.stammdaten.models import Geschaeftspartner

from . import katalog_import


@jobtyp("einkauf.katalogimport", "Import Lieferantenpreisliste", max_versuche=1,
        beschreibung="Übernimmt eine große Lieferantenpreisliste (CSV) in den Lieferantenkatalog.")
def katalog_importieren(k):
    if k.benutzer is None or not k.benutzer.is_active or not hat_recht(k.benutzer, "einkauf", "anlegen"):
        raise JobFehler("Keine Berechtigung (mehr) für den Import in den Lieferantenkatalog.")
    lieferant = Geschaeftspartner.objects.filter(pk=k.parameter.get("lieferant"), ist_lieferant=True).first()
    if lieferant is None:
        raise JobFehler("Der Lieferant existiert nicht mehr oder ist kein Lieferant.")
    try:
        text, pfad = katalog_import.holen(k.parameter.get("kennung", ""), k.benutzer)
    except katalog_import.ImportFehler as exc:
        raise JobFehler(str(exc)) from None
    k.fortschritt(5, "Datei wird geprüft")
    try:
        erg = katalog_import.importieren(text, lieferant, fortschritt=k.fortschritt)
    except katalog_import.ImportFehler as exc:
        raise JobFehler(str(exc)) from None
    finally:
        katalog_import.entfernen(pfad)
    if erg.fehler:
        k.datei_speichern(f"fehlerbericht-preisliste-{lieferant.nummer}.csv", katalog_import.fehlerbericht_csv(erg))
    meldung = (f"Preisliste {lieferant.name}: {erg.neu} neu, {erg.geaendert} geändert, {erg.beendet} Vorgänger "
               f"beendet, {erg.uebersprungen} Artikel wegen Fehlern übersprungen.")
    return {"meldung": meldung, "lieferant": lieferant.name, **erg.als_dict()}
