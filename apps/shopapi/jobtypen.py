"""Auftragsarten der Marktplatz-Anbindung (Job-Queue, Feature 18).

Wiederholbare Kanalfehler (Rate-Limit, Zeitüberschreitung, Serverfehler) werden als normale Exception
weitergereicht → die Queue plant mit Backoff erneut ein (30 s · 2^n, höchstens 1 h). Fachliche Fehler
(Zugangsdaten, abgelehnte Anfrage) beenden den Job sofort (JobFehler).
"""
from apps.core.permissions import hat_recht
from apps.jobs.registry import JobFehler, jobtyp

from . import sync
from .adapter.base import KanalFehler
from .models import Verkaufskanal


def _kanal(k):
    if k.benutzer is not None and (not k.benutzer.is_active or not hat_recht(k.benutzer, "shopapi", "aendern")):
        raise JobFehler("Keine Berechtigung (mehr) zum Synchronisieren der Verkaufskanäle.")
    kanal = Verkaufskanal.objects.filter(pk=k.parameter.get("kanal")).first()
    if kanal is None:
        raise JobFehler("Der Verkaufskanal existiert nicht mehr.")
    if not kanal.aktiv:
        raise JobFehler(f"Der Verkaufskanal „{kanal.name}“ ist inaktiv.")
    return kanal


def _ausfuehren(k, funktion, **kwargs):
    kanal = _kanal(k)
    k.fortschritt(5, f"{kanal.name}: Verbindung wird aufgebaut")
    try:
        lauf = funktion(kanal, benutzer=k.benutzer, job=k.job, **kwargs)
    except KanalFehler as exc:
        if exc.wiederholbar:
            raise
        raise JobFehler(str(exc)) from None
    return {"meldung": lauf.meldungen[0]["text"] if lauf.meldungen else lauf.get_status_display(),
            "lauf": lauf.pk, "status": lauf.status, "verarbeitet": lauf.anzahl_ok, "fehler": lauf.anzahl_fehler,
            "klaerfaelle": lauf.anzahl_klaerfaelle}


@jobtyp("shopapi.bestellungen", "Marktplatz: Bestellungen abrufen", max_versuche=5,
        beschreibung="Ruft neue/geänderte Bestellungen eines Verkaufskanals ab und legt Kundenaufträge an.")
def bestellungen(k):
    return _ausfuehren(k, sync.bestellungen_synchronisieren)


@jobtyp("shopapi.bestand", "Marktplatz: Bestand melden", max_versuche=5,
        beschreibung="Meldet den verfügbaren Bestand (abzgl. Reservierungen und Puffer) an einen Verkaufskanal.")
def bestand(k):
    return _ausfuehren(k, sync.bestand_synchronisieren, voll=bool(k.parameter.get("voll")))


@jobtyp("shopapi.versand", "Marktplatz: Versand melden", max_versuche=5,
        beschreibung="Überträgt Versandmeldungen mit Trackingnummer an einen Verkaufskanal.")
def versand(k):
    return _ausfuehren(k, sync.versand_synchronisieren)


@jobtyp("shopapi.planer", "Marktplätze & Shops synchronisieren", max_versuche=1, sperre="shopapi.planer",
        zeitplanbar=True,
        beschreibung="Reiht je aktivem Verkaufskanal fällige Bestellabrufe, Bestandsabgleiche und "
                     "Versandmeldungen gemäß den Intervallen des Kanals ein.")
def planer(k):
    jobs = sync.faellige_einreihen()
    return {"meldung": f"{len(jobs)} Synchronisation(en) eingereiht.", "jobs": [j.pk for j in jobs]}
