"""Dienste rund um Postfächer: Verbindungstest (mit optionaler Testmail)."""
from email.utils import make_msgid

from django.utils import timezone

from .provider import AusgehendeMail, MailFehler, Testergebnis, provider_fuer

__all__ = ["MailFehler", "verbindung_testen", "neue_message_id"]


def neue_message_id(absender):
    domain = (absender or "").rpartition("@")[2] or "pyron-erp.local"
    return make_msgid(idstring="pyron", domain=domain)


def verbindung_testen(postfach, testmail_an="", benutzer=None):
    """Prüft Anmeldung/Versand/Empfang und speichert das Ergebnis am Postfach (ohne Geheimnisse)."""
    try:
        provider = provider_fuer(postfach)
        ergebnisse = provider.verbindungstest(versand=postfach.fuer_versand,
                                              empfang=postfach.fuer_empfang or not postfach.fuer_versand)
    except MailFehler as exc:
        provider, ergebnisse = None, [Testergebnis("Konfiguration", False, str(exc))]
    if testmail_an and provider and all(e.ok for e in ergebnisse):
        try:
            mid = provider.senden(AusgehendeMail(
                an=[testmail_an], message_id=neue_message_id(postfach.absender_adresse),
                betreff=f"Testmail aus dem ERP – Postfach {postfach.name}",
                text=f"Diese Testmail wurde von {benutzer or 'dem ERP'} am {timezone.localtime():%d.%m.%Y %H:%M} "
                     f"über das Postfach „{postfach.name}“ ({postfach.get_anbindung_display()}) gesendet."))
            ergebnisse.append(Testergebnis("Testmail", True, f"Testmail an {testmail_an} gesendet ({mid})."))
        except MailFehler as exc:
            ergebnisse.append(Testergebnis("Testmail", False, str(exc)))
    postfach.letzter_test_am = timezone.now()
    postfach.letzter_test_ok = all(e.ok for e in ergebnisse)
    postfach.letzter_test_meldung = "\n".join(f"{'✔' if e.ok else '✘'} {e.bereich}: {e.meldung}"
                                              for e in ergebnisse)[:5000]
    postfach.save(update_fields=["letzter_test_am", "letzter_test_ok", "letzter_test_meldung"])
    return ergebnisse
