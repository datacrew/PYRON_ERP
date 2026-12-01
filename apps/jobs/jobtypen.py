"""Auftragsarten für die bisher per systemd-Timer gestarteten Abläufe und das Aufräumen.

Die Aufträge rufen dieselben Management-Commands auf wie die Timer – das Verhalten ist identisch, die Ausgabe
steht anschließend im Ergebnis des Auftrags. Timer und Worker schließen sich über gleichnamige Advisory-Locks
gegenseitig aus (siehe ``apps/core/sperre.py``).
"""
from io import StringIO

from django.conf import settings
from django.core.management import CommandError, call_command

from . import queue
from .registry import JobFehler, jobtyp

AUSGABE_MAX = 20000


def _befehl(*befehle):
    puffer = StringIO()
    try:
        for name, args in befehle:
            call_command(name, *args, stdout=puffer, stderr=puffer)
    except CommandError as exc:
        raise RuntimeError(f"{exc}\n\nAusgabe:\n{puffer.getvalue()[-AUSGABE_MAX:]}") from exc
    return {"ausgabe": puffer.getvalue()[-AUSGABE_MAX:]}


@jobtyp("dms.mailabruf", "Belegempfang per E-Mail", max_versuche=1, sperre="dms_mailabruf", zeitplanbar=True,
        beschreibung="Ruft die Postfächer „Für Belegempfang“ ab (wie Timer erp-dms-mailabruf).")
def mailabruf(k):
    return _befehl(("dms_mailabruf", []))


@jobtyp("postfach.wiederholen", "E-Mail-Versand wiederholen", max_versuche=1, sperre="mail_versand_wiederholen",
        zeitplanbar=True, beschreibung="Wiederholt fehlgeschlagene Belegmails (wie Timer erp-mail-wiederholen).")
def versand_wiederholen(k):
    max_versuche = int(k.parameter.get("max_versuche", 3))
    wartezeit = int(k.parameter.get("wartezeit", 10))
    return _befehl(("mail_versand_wiederholen", ["--max-versuche", str(max_versuche), "--wartezeit", str(wartezeit)]))


@jobtyp("dms.eingang", "DMS-Eingangsordner und Texterkennung", max_versuche=1, sperre="dms_verarbeiten",
        zeitplanbar=True, beschreibung="Liest den Eingangsordner ein und arbeitet die OCR-Warteschlange ab "
                                       "(wie Timer erp-dms-eingang).")
def dms_eingang(k):
    limit = str(int(k.parameter.get("limit", 200)))
    return _befehl(("dms_eingang", []), ("dms_verarbeiten", ["--limit", limit]))


@jobtyp("dms.verarbeiten", "DMS-Texterkennung", max_versuche=1, sperre="dms_verarbeiten", zeitplanbar=True,
        beschreibung="Arbeitet nur die OCR-/Erkennungs-Warteschlange des DMS ab.")
def dms_verarbeiten(k):
    return _befehl(("dms_verarbeiten", ["--limit", str(int(k.parameter.get("limit", 200)))]))


@jobtyp("jobs.aufraeumen", "Erledigte Aufträge aufräumen", max_versuche=1, sperre="jobs_aufraeumen",
        zeitplanbar=True, beschreibung="Löscht alte beendete Aufträge und ihre Ergebnisdateien.")
def aufraeumen(k):
    try:
        tage_erledigt = int(k.parameter.get("tage_erledigt", getattr(settings, "ERP_JOBS_AUFBEWAHRUNG_TAGE", 30)))
        tage_fehler = int(k.parameter.get("tage_fehler",
                                          getattr(settings, "ERP_JOBS_AUFBEWAHRUNG_FEHLER_TAGE", 90)))
    except (TypeError, ValueError) as exc:
        raise JobFehler("Parameter tage_erledigt/tage_fehler müssen ganze Zahlen sein.") from exc
    return {"geloescht": queue.aufraeumen(tage_erledigt, tage_fehler)}
