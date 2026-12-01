"""Belegempfang per E-Mail: Postfächer abrufen (z. B. alle 5 Minuten per systemd-Timer/Docker-Dienst).

Quellen: alle aktiven Postfächer mit „Für Belegempfang“ aus „E-Mail & Postfächer“ (IMAP oder Microsoft 365 über
die Graph-API) sowie – falls ERP_DMS_IMAP_HOST gesetzt ist – das per Umgebung konfigurierte IMAP-Postfach
(ERP_DMS_IMAP_HOST, _PORT, _USER, _PASSWORD bzw. _PASSWORD_FILE, _ORDNER, _ZIELORDNER, _FEHLERORDNER, _ABSENDER,
_MAX_MAILS) – siehe deploy/INSTALLATION.md. Ohne Quelle beendet sich der Befehl ohne Fehler (Abruf deaktiviert).
Fehler eines Postfachs halten die übrigen nicht auf; der Befehl endet dann mit Fehlercode.
"""
from django.core.management.base import BaseCommand, CommandError

from apps.core.sperre import advisory_sperre
from apps.dms import mailabruf as M
from apps.dms.models import Dokumentart


class Command(BaseCommand):
    help = "Ruft die Postfächer für den Belegempfang ab (IMAP/Microsoft 365) und legt Anhänge als DMS-Stapel an."

    def add_arguments(self, parser):
        parser.add_argument("--postfach", help="Nur dieses Postfach (Bezeichnung) bzw. „umgebung“ für ERP_DMS_IMAP_*")
        parser.add_argument("--ordner", help="Abrufordner (Standard: Einstellung des Postfachs)")
        parser.add_argument("--zielordner", help="Ordner für verarbeitete Mails (Standard: Einstellung des Postfachs)")
        parser.add_argument("--art", choices=Dokumentart.values, help="Dokumentart der Anhänge (Standard: ER)")
        parser.add_argument("--limit", type=int, help="Höchstens N Mails je Postfach und Lauf")
        parser.add_argument("--alle", action="store_true", help="Auch bereits gelesene Mails prüfen "
                                                                "(Dubletten werden per Message-ID übersprungen)")
        parser.add_argument("--trocken", action="store_true", help="Nur anzeigen, nichts anlegen oder markieren")
        parser.add_argument("--ohne-verarbeitung", action="store_true", help="OCR/Erkennung später ausführen")

    def handle(self, *args, **o):
        # Nie parallel zum gleichen Ablauf im Job-Worker bzw. einem zweiten Timer-Lauf (Advisory-Lock)
        with advisory_sperre("dms_mailabruf") as erhalten:
            if not erhalten:
                self.stdout.write("Mailabruf läuft bereits (Timer oder Hintergrundauftrag) – übersprungen.")
                return
            self._abrufen(o)

    def _abrufen(self, o):
        abw = {"ordner": o["ordner"], "zielordner": o["zielordner"], "art": o["art"], "max_mails": o["limit"]}
        try:
            quellen = M.konfigurationen(o["postfach"], **abw)
        except M.MailabrufFehler as exc:
            raise CommandError(str(exc)) from exc
        if not quellen:
            self.stdout.write("E-Mail-Abruf deaktiviert (kein Postfach „Für Belegempfang“ eingerichtet, "
                              "ERP_DMS_IMAP_HOST nicht gesetzt).")
            return
        fehler = []
        for k in quellen:
            try:
                erg = M.abrufen(k, trocken=o["trocken"], alle=o["alle"], verarbeiten=not o["ohne_verarbeitung"],
                                ausgabe=self.stdout.write)
            except M.MailabrufFehler as exc:
                fehler.append(f"{k['name']}: {exc}")
                self.stderr.write(self.style.ERROR(f"Mailabruf {k['name']}: {exc}"))
                continue
            for m in erg.meldungen:
                self.stdout.write(self.style.WARNING(f"  {m}"))
            self.stdout.write(self.style.SUCCESS(
                f"Mailabruf {k['name']}: {erg.mails} Mail(s), {erg.uebernommen} übernommen "
                f"({erg.dokumente} Dokumente), {erg.doppelt} bereits bekannt, {erg.ohne_anhang} ohne Anhang, "
                f"{erg.ignoriert} ignoriert, {erg.fehler} Fehler."))
        if fehler:
            raise CommandError("; ".join(fehler))
