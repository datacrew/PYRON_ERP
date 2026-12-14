"""Schlüsselwechsel für die TOTP-Geheimnisse der Zwei-Faktor-Anmeldung (P5 E10).

Ablauf: neuen Schlüssel vorne in ERP_2FA_SCHLUESSEL eintragen, alten dahinter (``neu,alt``; war bisher nichts
gesetzt, ist „alt" der DJANGO_SECRET_KEY), Dienste neu starten, dann

    python manage.py erp_2fa_schluessel

ausführen. Danach kann der alte Schlüssel aus der Liste entfernt werden.
"""
from django.core.management.base import BaseCommand

from apps.core import sicherheit


class Command(BaseCommand):
    help = "Verschlüsselt alle TOTP-Geheimnisse mit dem ersten Schlüssel aus ERP_2FA_SCHLUESSEL neu."

    def handle(self, *args, **opt):
        ok, kaputt = sicherheit.geheimnisse_neu_verschluesseln()
        self.stdout.write(f"TOTP-Geräte neu verschlüsselt: {ok}, nicht lesbar: {kaputt}")
        if kaputt:
            self.stderr.write("Nicht lesbare Geräte: Schlüssel prüfen oder die 2FA der Benutzer zurücksetzen.")
        else:
            self.stdout.write(self.style.SUCCESS("Schlüsselwechsel abgeschlossen."))
