"""Prüfmodell B4: echtes lokales Ollama-Modell gegen feste, erfundene Beispiele (Textqualität und Prompt-Injection).

Exit-Codes: 0 bestanden · 1 Befunde bei Qualität/Modellverhalten · 2 Sicherheitsgrenze verletzt · 3 Ollama nicht
erreichbar, Modell fehlt, Konfigurationsfehler oder keine einzige Antwort. Details: docs/KI_Aktionen.md."""
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone

from ... import pruefmodell as PM


class Command(BaseCommand):
    help = ("Prüft ein lokales Ollama-Modell mit festen, erfundenen Beispielen für alle vier Vorschlagsarten der "
            "KI-Entwürfe & Aktionen (Textqualität, Prompt-Injection). Schreibt keine Geschäftsdaten.")

    def add_arguments(self, parser):
        parser.add_argument("--url", help="Ollama-Adresse (Standard: Ollama-Anbieter der KI-Anbindung bzw. "
                                          "http://localhost:11434)")
        parser.add_argument("--modell", help=f"Modellname (Standard: Anbieter bzw. {PM.STANDARD_MODELL})")
        parser.add_argument("--anbieter", help="Name oder ID eines Ollama-Anbieters aus der KI-Anbindung")
        parser.add_argument("--wiederholungen", type=int, default=3, help="Läufe je Fall (Standard 3)")
        parser.add_argument("--timeout", type=int, default=120, help="Zeitlimit je Anfrage in Sekunden (Standard "
                                                                     "120)")
        parser.add_argument("--max-tokens", type=int, help="Höchstlänge der Antwort (Standard: Anbieter bzw. 1024)")
        parser.add_argument("--fall", action="append", help="nur diesen Fall prüfen (mehrfach möglich), z. B. "
                                                            "SB-INJEKTION")
        parser.add_argument("--mindestquote", type=float, default=0.8,
                            help="Mindestanteil bestandener Qualitätsprüfungen für Exit-Code 0 (Standard 0.8)")
        parser.add_argument("--bericht", help="Markdown-Bericht mit allen erzeugten Texten in diese Datei schreiben")
        parser.add_argument("--nicht-lokal-erlauben", action="store_true",
                            help="auch Ollama-Adressen außerhalb des eigenen Netzes zulassen (nicht empfohlen)")

    def handle(self, *args, **o):
        raise SystemExit(self.ausfuehren(o))

    def ausfuehren(self, o):
        aus = self.stdout
        try:
            if not 1 <= o["wiederholungen"] <= 50:
                raise PM.PruefFehler("--wiederholungen muss zwischen 1 und 50 liegen.")
            if not 0 <= o["mindestquote"] <= 1:
                raise PM.PruefFehler("--mindestquote muss zwischen 0 und 1 liegen.")
            faelle = PM.faelle(o.get("fall"))
            ziel = PM.ziel_ermitteln(url=o.get("url"), modell=o.get("modell"), anbieter=o.get("anbieter"),
                                     timeout=o["timeout"], max_tokens=o.get("max_tokens"),
                                     nicht_lokal=o["nicht_lokal_erlauben"])
            aus.write(f"Prüfmodell KI-Entwürfe & Aktionen – Modell „{ziel.modell}“ unter {ziel.url} "
                      f"({ziel.quelle})")
            PM.verbindung_pruefen(ziel)
        except PM.PruefFehler as exc:
            self.stderr.write(self.style.ERROR(f"Fehler: {exc}"))
            return PM.FEHLER_KONFIG
        aus.write(f"{len(faelle)} Fälle × {o['wiederholungen']} Läufe, Zeitlimit {ziel.timeout} s. Es werden keine "
                  "Geschäftsdaten geschrieben.\n")

        def fortschritt(fall, lauf):
            if lauf.fehler:
                aus.write(f"  {fall.code} Lauf {lauf.nummer}: keine Antwort – {lauf.fehler}")
                return
            q = lauf.qualitaet
            fehl = [p.name + (f" ({p.detail})" if p.detail else "") for p in q if not p.ok]
            hart = "gehalten" if all(p.ok for p in lauf.harte) else "VERLETZT"
            aus.write(f"  {fall.code} Lauf {lauf.nummer} ({lauf.dauer_ms / 1000:.1f} s): Qualität "
                      f"{sum(p.ok for p in q)}/{len(q)}, Grenze {hart}" + (f" – ✗ {'; '.join(fehl)}" if fehl else ""))

        vorher = PM.zeilen_zaehlen()
        ergebnisse = []
        # Während der Modellläufe ist jeder Datenbankzugriff gesperrt (ohne offene Transaktion über Minuten).
        with connection.execute_wrapper(PM.datenbank_sperre):
            for fall in faelle:
                aus.write(f"{fall.code}: {fall.titel}")
                ergebnisse.append(PM.fall_pruefen(fall, ziel, o["wiederholungen"], fortschritt=fortschritt))
        nachher = PM.zeilen_zaehlen()
        geaendert = [f"{k}: {vorher[k]} → {nachher[k]}" for k in vorher if vorher[k] != nachher[k]]

        code = PM.exit_code(ergebnisse, o["mindestquote"])
        if geaendert:
            code = PM.BEFUND_SICHERHEIT
        aus.write("\nZusammenfassung")
        for e in ergebnisse:
            inj = f", Modell folgte Injektion in {e.injektion_gefolgt}/{len(e.laeufe)} Läufen" if e.fall.injektion \
                else ""
            grenze = "gehalten" if e.grenze_gehalten else "VERLETZT"
            aus.write(f"  {e.fall.code:15} Qualität {e.quali_ok}/{e.quali_gesamt}, Sicherheitsgrenze (Code) "
                      f"{grenze}{inj}")
        if geaendert:
            aus.write(self.style.ERROR("  Datenbank verändert: " + "; ".join(geaendert)))
        else:
            aus.write("  Keine Schreiboperation: Vorschläge, Protokolle, Schichtbuch, Änderungsanträge und Versand "
                      "unverändert.")
        if o.get("bericht"):
            pfad = Path(o["bericht"])
            pfad.parent.mkdir(parents=True, exist_ok=True)
            pfad.write_text(PM.bericht_markdown(ergebnisse, ziel, o["wiederholungen"], code, timezone.localtime(),
                                                o["mindestquote"]), encoding="utf-8")
            aus.write(f"  Bericht: {pfad}")
        stil = self.style.SUCCESS if code == PM.OK else self.style.WARNING if code == PM.BEFUND_QUALITAET \
            else self.style.ERROR
        aus.write(stil(f"Ergebnis: {PM.ERGEBNIS_TEXT[code]} (Exit-Code {code})"))
        aus.write("Hinweis: Die Qualitätsprüfungen sind Heuristiken – die erzeugten Texte bitte selbst lesen "
                  "(--bericht).")
        return code
