"""Registry der E-Mail-Provider. Weitere Anbieter: Klasse von base.MailProvider ableiten und hier eintragen."""
from .base import AusgehendeMail, EingangsNachricht, MailFehler, MailProvider, PostfachKonfig, Testergebnis
from .graph import GraphProvider
from .smtp_imap import SmtpImapProvider

PROVIDER = {
    "SMTP_IMAP": SmtpImapProvider,
    "M365_GRAPH": GraphProvider,
}


def provider_fuer(konfig_oder_postfach) -> MailProvider:
    """Provider zu einem Postfach-Objekt oder einer PostfachKonfig."""
    konfig = konfig_oder_postfach.konfig() if hasattr(konfig_oder_postfach, "konfig") else konfig_oder_postfach
    try:
        klasse = PROVIDER[konfig.anbindung]
    except KeyError as exc:
        raise MailFehler(f"Unbekannte Anbindung „{konfig.anbindung}“", voruebergehend=False) from exc
    return klasse(konfig)


__all__ = ["PROVIDER", "provider_fuer", "MailProvider", "MailFehler", "PostfachKonfig", "AusgehendeMail",
           "EingangsNachricht", "Testergebnis", "SmtpImapProvider", "GraphProvider"]
