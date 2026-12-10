"""Adapter-Schicht zum Druckserver (CUPS).

Auswahl über ``ERP_DRUCK_ADAPTER``:

* ``auto`` (Standard) – ``pycups``, wenn installiert, sonst die Kommandozeile ``lp``/``lpstat``/``cancel``
  (Paket ``cups-client``), sonst „aus“.
* ``pycups`` / ``lp`` – fest vorgegeben.
* ``aus`` – kein Druck aus dem ERP; es bleibt beim PDF-Download (Drucken-Schaltflächen werden ausgeblendet).

Der CUPS-Server wird über ``ERP_DRUCK_CUPS_SERVER`` eingestellt (``host``, ``host:port`` oder Socket-Pfad); leer =
lokaler Standard bzw. Umgebungsvariable ``CUPS_SERVER``. Treiberinstallation und Warteschlangen richtet der
Administrator im CUPS ein – das ERP verwaltet keine Treiber.

Jeder Adapter liefert einheitliche Statuswerte (``Drucker.Status`` bzw. ``Druckauftrag.Status``) und wirft bei
Problemen ``AdapterFehler`` mit deutscher Meldung. In Tests wird ``adapter_holen`` gemockt – es wird nie ein echter
Drucker angesprochen.
"""
import os
import re
import shutil
import subprocess
import tempfile

from django.conf import settings

BEREIT, BESCHAEFTIGT, GESTOPPT, NICHT_ERREICHBAR = "BEREIT", "BESCHAEFTIGT", "GESTOPPT", "NICHT_ERREICHBAR"
GESENDET, GEDRUCKT, FEHLER, ABGEBROCHEN = "GESENDET", "GEDRUCKT", "FEHLER", "ABGEBROCHEN"


class AdapterFehler(Exception):
    """Druckserver nicht erreichbar, Warteschlange unbekannt, Auftrag abgewiesen …"""


def cups_server():
    return (getattr(settings, "ERP_DRUCK_CUPS_SERVER", "") or "").strip()


def timeout():
    return int(getattr(settings, "ERP_DRUCK_TIMEOUT", 30))


def optionen(kopien=1, papierformat="", schacht="", duplex=False, raw=False):
    """CUPS-Druckoptionen (gemeinsam für pycups und lp)."""
    opt = {"copies": str(max(1, int(kopien)))}
    if raw:
        opt["raw"] = "true"
        return opt
    if papierformat:
        opt["media"] = papierformat
    if schacht:
        opt["InputSlot"] = schacht
    opt["sides"] = "two-sided-long-edge" if duplex else "one-sided"
    return opt


class Adapter:
    name = "aus"
    beschreibung = "Kein Druckserver – Belege werden als PDF heruntergeladen."
    verfuegbar = False

    def drucker_liste(self):
        """[{'name', 'status', 'text', 'beschreibung'}] – alle Warteschlangen des Servers."""
        raise AdapterFehler("Kein Druckserver eingerichtet (ERP_DRUCK_ADAPTER=aus bzw. weder pycups noch lp).")

    def drucker_status(self, warteschlange):
        """→ (status, text)"""
        raise AdapterFehler("Kein Druckserver eingerichtet.")

    def drucken(self, warteschlange, daten, titel, opt):
        """Sendet ``daten`` (bytes) → CUPS-Auftrags-ID (str)."""
        raise AdapterFehler("Kein Druckserver eingerichtet – bitte das PDF herunterladen und lokal drucken.")

    def auftrag_status(self, warteschlange, auftrag_id):
        """→ (status, text) mit status ∈ GESENDET, GEDRUCKT, FEHLER, ABGEBROCHEN."""
        raise AdapterFehler("Kein Druckserver eingerichtet.")

    def abbrechen(self, auftrag_id):
        raise AdapterFehler("Kein Druckserver eingerichtet.")


# ------------------------------------------------------------------ pycups

class PycupsAdapter(Adapter):
    name = "pycups"
    beschreibung = "CUPS über die Python-Bibliothek pycups"
    verfuegbar = True
    # IPP printer-state: 3 idle, 4 processing, 5 stopped; job-state: 3 pending … 9 completed
    DRUCKER_STATUS = {3: BEREIT, 4: BESCHAEFTIGT, 5: GESTOPPT}
    AUFTRAG_STATUS = {3: GESENDET, 4: GESENDET, 5: GESENDET, 6: FEHLER, 7: ABGEBROCHEN, 8: FEHLER, 9: GEDRUCKT}

    def _verbindung(self):
        import cups  # noqa: PLC0415 – optionale Abhängigkeit

        if cups_server():
            cups.setServer(cups_server())
        try:
            return cups.Connection()
        except Exception as exc:  # noqa: BLE001 – cups.IPPError/RuntimeError
            raise AdapterFehler(f"CUPS-Server „{cups_server() or 'lokal'}“ nicht erreichbar: {exc}") from exc

    def drucker_liste(self):
        try:
            drucker = self._verbindung().getPrinters()
        except AdapterFehler:
            raise
        except Exception as exc:  # noqa: BLE001
            raise AdapterFehler(f"Druckerliste nicht abrufbar: {exc}") from exc
        return [{"name": name, "status": self.DRUCKER_STATUS.get(a.get("printer-state"), NICHT_ERREICHBAR),
                 "text": a.get("printer-state-message", ""), "beschreibung": a.get("printer-info", "")}
                for name, a in sorted(drucker.items())]

    def drucker_status(self, warteschlange):
        for d in self.drucker_liste():
            if d["name"] == warteschlange:
                return d["status"], d["text"]
        return NICHT_ERREICHBAR, f"Warteschlange „{warteschlange}“ ist im CUPS-Server unbekannt."

    def drucken(self, warteschlange, daten, titel, opt):
        verbindung = self._verbindung()
        with tempfile.NamedTemporaryFile(prefix="erp-druck-", delete=False) as datei:
            datei.write(daten)
            pfad = datei.name
        try:
            return str(verbindung.printFile(warteschlange, pfad, titel[:120], opt))
        except Exception as exc:  # noqa: BLE001
            raise AdapterFehler(f"CUPS hat den Auftrag abgewiesen: {exc}") from exc
        finally:
            os.unlink(pfad)

    def auftrag_status(self, warteschlange, auftrag_id):
        try:
            attr = self._verbindung().getJobAttributes(int(auftrag_id))
        except AdapterFehler:
            raise
        except Exception as exc:  # noqa: BLE001
            raise AdapterFehler(f"Status von Auftrag {auftrag_id} nicht abrufbar: {exc}") from exc
        return (self.AUFTRAG_STATUS.get(attr.get("job-state"), GESENDET),
                ", ".join(attr.get("job-printer-state-reasons", []) or []) if isinstance(
                    attr.get("job-printer-state-reasons"), list) else str(attr.get("job-state-reasons", "")))

    def abbrechen(self, auftrag_id):
        try:
            self._verbindung().cancelJob(int(auftrag_id))
        except AdapterFehler:
            raise
        except Exception as exc:  # noqa: BLE001
            raise AdapterFehler(f"Auftrag {auftrag_id} konnte nicht abgebrochen werden: {exc}") from exc


# ------------------------------------------------------------------ lp/lpstat-Kommandozeile

class LpAdapter(Adapter):
    name = "lp"
    beschreibung = "CUPS über die Kommandozeile lp/lpstat/cancel (Paket cups-client)"
    verfuegbar = True
    ID_MUSTER = re.compile(r"request id is (\S+)")

    def _server(self):
        return ["-h", cups_server()] if cups_server() else []

    def _ausfuehren(self, befehl, eingabe=None):
        try:
            erg = subprocess.run(befehl, input=eingabe, capture_output=True, timeout=timeout(), check=False,
                                 env={**os.environ, "LC_ALL": "C", "LANG": "C"})
        except FileNotFoundError as exc:
            raise AdapterFehler(f"Programm „{befehl[0]}“ fehlt – bitte das Paket cups-client installieren.") from exc
        except subprocess.TimeoutExpired as exc:
            raise AdapterFehler(f"Zeitüberschreitung beim Aufruf von „{befehl[0]}“ ({timeout()} s).") from exc
        aus = erg.stdout.decode("utf-8", "replace")
        if erg.returncode != 0:
            text = (erg.stderr.decode("utf-8", "replace") or aus).strip()
            raise AdapterFehler(f"{befehl[0]}: {text or f'Rückgabewert {erg.returncode}'}")
        return aus

    def drucker_liste(self):
        aus = self._ausfuehren(["lpstat", *self._server(), "-p"])
        liste = []
        for zeile in aus.splitlines():
            m = re.match(r"printer (\S+) (.*)", zeile)
            if m:
                liste.append({"name": m.group(1), "status": self._status(m.group(2)), "text": m.group(2).strip(),
                              "beschreibung": ""})
        return liste

    @staticmethod
    def _status(text):
        text = text.lower()
        if "disabled" in text:
            return GESTOPPT
        if "printing" in text or "now printing" in text:
            return BESCHAEFTIGT
        if "idle" in text:
            return BEREIT
        return NICHT_ERREICHBAR

    def drucker_status(self, warteschlange):
        try:
            aus = self._ausfuehren(["lpstat", *self._server(), "-p", warteschlange])
        except AdapterFehler as exc:
            if "invalid destination" in str(exc).lower() or "unknown" in str(exc).lower():
                return NICHT_ERREICHBAR, f"Warteschlange „{warteschlange}“ ist im CUPS-Server unbekannt."
            raise
        zeile = aus.strip().splitlines()[0] if aus.strip() else ""
        return self._status(zeile), zeile[:255]

    def drucken(self, warteschlange, daten, titel, opt):
        befehl = ["lp", *self._server(), "-d", warteschlange, "-t", titel[:120], "-n", opt.get("copies", "1")]
        for k, v in opt.items():
            if k == "copies":
                continue
            befehl += ["-o", k if k == "raw" else f"{k}={v}"]
        aus = self._ausfuehren(befehl + ["--", "-"], eingabe=daten)
        m = self.ID_MUSTER.search(aus)
        if not m:
            raise AdapterFehler(f"lp hat keine Auftrags-ID geliefert: {aus.strip()[:200]}")
        return m.group(1)

    def auftrag_status(self, warteschlange, auftrag_id):
        offen = self._ausfuehren(["lpstat", *self._server(), "-o", warteschlange])
        if any(z.split()[:1] == [auftrag_id] for z in offen.splitlines()):
            return GESENDET, "In der Warteschlange"
        erledigt = self._ausfuehren(["lpstat", *self._server(), "-W", "completed", "-o", warteschlange])
        if any(z.split()[:1] == [auftrag_id] for z in erledigt.splitlines()):
            return GEDRUCKT, "Abgeschlossen"
        # Nicht mehr in CUPS bekannt (Verlauf bereinigt) → als gedruckt werten
        return GEDRUCKT, "Nicht mehr in der Warteschlange"

    def abbrechen(self, auftrag_id):
        self._ausfuehren(["cancel", *self._server(), auftrag_id])


# ------------------------------------------------------------------ Auswahl

def _pycups_vorhanden():
    try:
        import cups  # noqa: F401, PLC0415
    except ImportError:
        return False
    return True


def adapter_holen():
    """Liefert den konfigurierten Adapter (``Adapter`` ohne Funktion, wenn kein Druckserver eingerichtet ist)."""
    wahl = (getattr(settings, "ERP_DRUCK_ADAPTER", "auto") or "auto").strip().lower()
    if wahl == "pycups" or (wahl == "auto" and _pycups_vorhanden()):
        return PycupsAdapter()
    if wahl == "lp" or (wahl == "auto" and shutil.which("lp")):
        return LpAdapter()
    return Adapter()
