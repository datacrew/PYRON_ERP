"""Klassisches Postfach: Versand über SMTP, Abruf über IMAP – jeweils SSL/TLS oder STARTTLS mit
Zertifikatsprüfung (ssl.create_default_context). Die IMAP-Logik stammt aus dem DMS-Mailabruf und wird dort
wiederverwendet (apps.dms.mailabruf)."""
import imaplib
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate

from .base import AusgehendeMail, EingangsNachricht, MailFehler, MailProvider, Testergebnis

log = logging.getLogger(__name__)


def imap_quote(ordner):
    return '"' + ordner.replace("\\", "\\\\").replace('"', '\\"') + '"'


def mime_nachricht(k, mail: AusgehendeMail):
    """RFC-5322-Nachricht (BCC bewusst nicht im Kopf)."""
    msg = EmailMessage()
    msg["From"] = formataddr((k.absender_name, k.absender)) if k.absender_name else k.absender
    msg["To"] = ", ".join(mail.an)
    if mail.cc:
        msg["Cc"] = ", ".join(mail.cc)
    if mail.antwort_an or k.antwort_an:
        msg["Reply-To"] = mail.antwort_an or k.antwort_an
    msg["Subject"] = mail.betreff
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = mail.message_id
    for name, wert in mail.kopfzeilen.items():
        msg[name] = wert
    msg.set_content(mail.text)
    for dateiname, daten, mime in mail.anhaenge:
        haupt, _, unter = (mime or "application/octet-stream").partition("/")
        msg.add_attachment(daten, maintype=haupt, subtype=unter or "octet-stream", filename=dateiname)
    return msg


class SmtpImapProvider(MailProvider):
    name = "SMTP/IMAP"

    def __init__(self, konfig):
        super().__init__(konfig)
        self.conn = None
        self._geloescht = False

    # ---------------------------------------------------------------- SMTP
    def _smtp(self):
        k = self.k
        if not k.smtp_host:
            raise MailFehler("Kein SMTP-Server konfiguriert.", voruebergehend=False)
        try:
            if k.smtp_sicherheit == "SSL":
                s = smtplib.SMTP_SSL(k.smtp_host, int(k.smtp_port), timeout=k.timeout,
                                     context=ssl.create_default_context())
            else:
                s = smtplib.SMTP(k.smtp_host, int(k.smtp_port), timeout=k.timeout)
                if k.smtp_sicherheit == "STARTTLS":
                    s.starttls(context=ssl.create_default_context())
            if k.smtp_benutzer:
                s.login(k.smtp_benutzer, k.smtp_passwort)
        except smtplib.SMTPAuthenticationError as exc:
            raise MailFehler(f"SMTP-Anmeldung als {k.smtp_benutzer} fehlgeschlagen ({exc.smtp_code}).") from exc
        except (OSError, smtplib.SMTPException) as exc:
            raise MailFehler(f"SMTP-Verbindung zu {k.smtp_host}:{k.smtp_port} fehlgeschlagen: {exc}") from exc
        return s

    def senden(self, mail):
        msg = mime_nachricht(self.k, mail)
        empfaenger = list(dict.fromkeys(a for a in [*mail.an, *mail.cc, *mail.bcc] if a))
        s = self._smtp()
        try:
            abgelehnt = s.send_message(msg, from_addr=self.k.absender, to_addrs=empfaenger)
        except smtplib.SMTPRecipientsRefused as exc:
            raise MailFehler("Empfänger abgelehnt: " + ", ".join(exc.recipients), voruebergehend=False) from exc
        except smtplib.SMTPSenderRefused as exc:
            raise MailFehler(f"Absender {exc.sender} abgelehnt ({exc.smtp_code}).",
                             voruebergehend=exc.smtp_code < 500) from exc
        except smtplib.SMTPResponseException as exc:
            raise MailFehler(f"SMTP-Fehler {exc.smtp_code}: {exc.smtp_error!r}",
                             voruebergehend=exc.smtp_code < 500) from exc
        except (OSError, smtplib.SMTPException) as exc:
            raise MailFehler(f"SMTP-Versand fehlgeschlagen: {exc}") from exc
        finally:
            try:
                s.quit()
            except Exception:  # noqa: BLE001 – Abmelden ist nur Aufräumen
                pass
        if abgelehnt:
            log.warning("SMTP: teilweise abgelehnt: %s", ", ".join(abgelehnt))
        return mail.message_id

    # ---------------------------------------------------------------- IMAP
    def oeffnen(self, ordner=None):
        k = self.k
        ordner = ordner or k.ordner
        if not k.imap_host:
            raise MailFehler("Kein IMAP-Server konfiguriert.", voruebergehend=False)
        try:
            if k.imap_sicherheit == "SSL":
                conn = imaplib.IMAP4_SSL(k.imap_host, int(k.imap_port), ssl_context=ssl.create_default_context(),
                                         timeout=k.timeout)
            else:
                conn = imaplib.IMAP4(k.imap_host, int(k.imap_port), timeout=k.timeout)
                if k.imap_sicherheit == "STARTTLS":
                    conn.starttls(ssl_context=ssl.create_default_context())
        except (OSError, imaplib.IMAP4.error) as exc:
            raise MailFehler(f"Verbindung zu {k.imap_host}:{k.imap_port} fehlgeschlagen: {exc}") from exc
        try:
            conn.login(k.imap_benutzer, k.imap_passwort)
        except imaplib.IMAP4.error as exc:
            self._abmelden(conn)
            raise MailFehler(f"Anmeldung am Postfach {k.imap_benutzer} fehlgeschlagen: {exc}") from exc
        typ, daten = conn.select(imap_quote(ordner))
        if typ != "OK":
            self._abmelden(conn)
            raise MailFehler(f"Ordner „{ordner}“ nicht vorhanden: {daten}", voruebergehend=False)
        self.conn, self._geloescht = conn, False
        return self

    @staticmethod
    def _abmelden(conn):
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass

    def nachrichten(self, alle=False, limit=50):
        typ, daten = self.conn.uid("SEARCH", None, "ALL" if alle else "UNSEEN")
        if typ != "OK":
            raise MailFehler(f"Suche im Postfach fehlgeschlagen: {daten}")
        for uid in (daten[0] or b"").split()[:limit]:
            typ, teile = self.conn.uid("FETCH", uid, "(BODY.PEEK[])")
            roh = next((t[1] for t in teile or [] if isinstance(t, tuple) and len(t) > 1), None)
            yield EingangsNachricht(kennung=uid.decode(), roh=roh if typ == "OK" and roh else b"")

    def kennzeichnen(self, kennung, ziel=""):
        conn = self.conn
        try:
            if ziel:
                faehig = {c if isinstance(c, bytes) else c.encode() for c in getattr(conn, "capabilities", ())}
                if b"MOVE" in faehig:
                    typ, _ = conn.uid("MOVE", kennung, imap_quote(ziel))
                    if typ == "OK":
                        self._geloescht = True
                        return "verschoben"
                typ, _ = conn.uid("COPY", kennung, imap_quote(ziel))
                if typ == "OK":
                    conn.uid("STORE", kennung, "+FLAGS", r"(\Seen \Deleted)")
                    self._geloescht = True
                    return "verschoben"
                log.warning("Zielordner %s nicht erreichbar – Mail nur als gelesen markiert.", ziel)
            conn.uid("STORE", kennung, "+FLAGS", r"(\Seen)")
        except (imaplib.IMAP4.error, OSError) as exc:
            raise MailFehler(f"Kennzeichnen fehlgeschlagen ({exc})") from exc
        return "gelesen"

    def schliessen(self):
        if self.conn is None:
            return
        try:
            if self._geloescht:
                self.conn.expunge()
        except (imaplib.IMAP4.error, OSError):
            pass
        self._abmelden(self.conn)
        self.conn = None

    # ---------------------------------------------------------------- Test
    def verbindungstest(self, versand=True, empfang=True):
        ergebnisse = []
        if versand:
            try:
                s = self._smtp()
                s.noop()
                s.quit()
                ergebnisse.append(Testergebnis("Versand", True, f"SMTP {self.k.smtp_host}:{self.k.smtp_port} "
                                                                f"({self.k.smtp_sicherheit}) – Anmeldung erfolgreich."))
            except MailFehler as exc:
                ergebnisse.append(Testergebnis("Versand", False, str(exc)))
        if empfang:
            try:
                self.oeffnen()
                ergebnisse.append(Testergebnis("Empfang", True, f"IMAP {self.k.imap_host}:{self.k.imap_port} "
                                                                f"({self.k.imap_sicherheit}) – Ordner „{self.k.ordner}“ "
                                                                "geöffnet."))
            except MailFehler as exc:
                ergebnisse.append(Testergebnis("Empfang", False, str(exc)))
            finally:
                self.schliessen()
        return ergebnisse
