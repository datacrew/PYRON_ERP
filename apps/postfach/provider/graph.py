"""Microsoft 365 / Exchange Online über die Microsoft Graph-API (v1.0) mit OAuth2-Client-Credentials.

Voraussetzung: App-Registrierung in Microsoft Entra ID mit Anwendungsberechtigungen Mail.Send und
Mail.ReadWrite (Administratorzustimmung), Zugriff empfohlen per ApplicationAccessPolicy bzw. RBAC for
Applications auf die benötigten Postfächer beschränkt – siehe deploy/INSTALLATION.md.

* Versand: POST /users/{postfach}/sendMail (Anhänge bis 3 MB inline); größere Anhänge über Entwurf +
  createUploadSession (Stücke à 3,125 MiB) und anschließend /send.
* Abruf: ungelesene Nachrichten des Ordners, Rohmail (MIME) über /messages/{id}/$value – dadurch läuft die
  Übernahme ins DMS identisch zum IMAP-Weg. Kennzeichnen: isRead=true bzw. /move in den Zielordner.
"""
import base64
import logging
import threading
import time
from urllib.parse import quote

import requests
from django.conf import settings

from .base import EingangsNachricht, MailFehler, MailProvider, Testergebnis

log = logging.getLogger(__name__)

INLINE_GRENZE = 3 * 1024 * 1024
STUECK = 10 * 320 * 1024  # Upload-Stücke müssen Vielfache von 320 KiB sein
BEKANNTE_ORDNER = {"inbox", "archive", "deleteditems", "junkemail", "drafts", "sentitems", "outbox"}
_token_cache = {}
_token_sperre = threading.Lock()


def token_cache_leeren():
    with _token_sperre:
        _token_cache.clear()


class GraphProvider(MailProvider):
    name = "Microsoft Graph"

    def __init__(self, konfig):
        super().__init__(konfig)
        self.http = requests.Session()
        self._ordner_ids = {}
        self._ordner_id = None

    # ---------------------------------------------------------------- HTTP/OAuth2
    @property
    def basis(self):
        return settings.ERP_MAIL_GRAPH_BASIS.rstrip("/")

    @property
    def nutzer(self):
        return f"{self.basis}/users/{quote(self.k.graph_postfach)}"

    def _token(self, neu=False):
        k = self.k
        if not (k.tenant_id and k.client_id and k.client_secret):
            raise MailFehler("Microsoft 365: Tenant-ID, Client-ID und Client-Secret erforderlich.",
                             voruebergehend=False)
        schluessel = (k.tenant_id, k.client_id, k.client_secret)
        with _token_sperre:
            eintrag = _token_cache.get(schluessel)
            if eintrag and not neu and eintrag[1] > time.time() + 60:
                return eintrag[0]
        url = f"{settings.ERP_MAIL_GRAPH_LOGIN.rstrip('/')}/{quote(k.tenant_id)}/oauth2/v2.0/token"
        try:
            r = self.http.request("POST", url, timeout=k.timeout, data={
                "client_id": k.client_id, "client_secret": k.client_secret, "grant_type": "client_credentials",
                "scope": "https://graph.microsoft.com/.default"})
        except requests.RequestException as exc:
            raise MailFehler(f"Anmeldung bei Microsoft Entra ID nicht erreichbar: {exc}") from exc
        if r.status_code != 200:
            raise MailFehler(f"OAuth2-Anmeldung fehlgeschlagen ({r.status_code}): {self._fehlertext(r)}",
                             voruebergehend=r.status_code >= 500)
        daten = r.json()
        with _token_sperre:
            _token_cache[schluessel] = (daten["access_token"], time.time() + int(daten.get("expires_in", 3600)))
        return daten["access_token"]

    @staticmethod
    def _fehlertext(r):
        try:
            d = r.json()
        except ValueError:
            return (r.text or "")[:300]
        f = d.get("error")
        if isinstance(f, dict):
            return f"{f.get('code', '')}: {f.get('message', '')}"[:300]
        return f"{f or ''}: {d.get('error_description', '')}"[:300]  # OAuth2-Fehler (keine Geheimnisse)

    def _anfrage(self, methode, url, erwartet=(200,), **kw):
        for versuch in (1, 2):
            kopf = {"Authorization": f"Bearer {self._token(neu=versuch == 2)}", **kw.pop("headers", {})}
            try:
                r = self.http.request(methode, url, headers=kopf, timeout=self.k.timeout, **kw)
            except requests.RequestException as exc:
                raise MailFehler(f"Graph-API nicht erreichbar: {exc}") from exc
            if r.status_code == 401 and versuch == 1:
                continue  # Token abgelaufen/widerrufen → einmal neu anfordern
            break
        if r.status_code not in erwartet:
            hinweis = ""
            if r.status_code == 403:
                hinweis = " – fehlt die Anwendungsberechtigung (Mail.Send/Mail.ReadWrite) oder die Zustimmung?"
            elif r.status_code == 429:
                hinweis = f" – gedrosselt, erneut nach {r.headers.get('Retry-After', '?')} s"
            raise MailFehler(f"Graph {methode} {url.replace(self.basis, '')} → {r.status_code}: "
                             f"{self._fehlertext(r)}{hinweis}",
                             voruebergehend=r.status_code in (401, 403, 408, 429) or r.status_code >= 500)
        return r

    # ---------------------------------------------------------------- Versand
    @staticmethod
    def _empfaenger(adressen):
        return [{"emailAddress": {"address": a}} for a in adressen if a]

    def _nachricht(self, mail, mit_anhaengen=True):
        n = {"subject": mail.betreff, "body": {"contentType": "Text", "content": mail.text},
             "toRecipients": self._empfaenger(mail.an), "ccRecipients": self._empfaenger(mail.cc),
             "bccRecipients": self._empfaenger(mail.bcc), "internetMessageId": mail.message_id}
        antwort = mail.antwort_an or self.k.antwort_an
        if antwort:
            n["replyTo"] = self._empfaenger([antwort])
        if mail.kopfzeilen:
            n["internetMessageHeaders"] = [{"name": k, "value": v} for k, v in list(mail.kopfzeilen.items())[:5]]
        if mit_anhaengen:
            n["attachments"] = [self._anhang(*a) for a in mail.anhaenge]
        return n

    @staticmethod
    def _anhang(name, daten, mime):
        return {"@odata.type": "#microsoft.graph.fileAttachment", "name": name,
                "contentType": mime or "application/octet-stream",
                "contentBytes": base64.b64encode(daten).decode()}

    def senden(self, mail):
        groesse = sum(len(a[1]) for a in mail.anhaenge)
        if groesse <= INLINE_GRENZE:
            self._anfrage("POST", f"{self.nutzer}/sendMail", erwartet=(202,),
                          json={"message": self._nachricht(mail), "saveToSentItems": True})
            return mail.message_id
        entwurf = self._anfrage("POST", f"{self.nutzer}/messages", erwartet=(201,),
                                json=self._nachricht(mail, mit_anhaengen=False)).json()
        nachricht_url = f"{self.nutzer}/messages/{quote(entwurf['id'])}"
        for name, daten, mime in mail.anhaenge:
            if len(daten) <= INLINE_GRENZE:
                self._anfrage("POST", f"{nachricht_url}/attachments", erwartet=(201,),
                              json=self._anhang(name, daten, mime))
            else:
                self._hochladen(nachricht_url, name, daten, mime)
        self._anfrage("POST", f"{nachricht_url}/send", erwartet=(202,))
        return mail.message_id

    def _hochladen(self, nachricht_url, name, daten, mime):
        sitzung = self._anfrage("POST", f"{nachricht_url}/attachments/createUploadSession", erwartet=(201,), json={
            "AttachmentItem": {"attachmentType": "file", "name": name, "size": len(daten),
                               "contentType": mime or "application/octet-stream"}}).json()
        ziel, gesamt = sitzung["uploadUrl"], len(daten)
        for start in range(0, gesamt, STUECK):
            stueck = daten[start:start + STUECK]
            ende = start + len(stueck) - 1
            try:  # die Upload-URL ist vorsigniert: ohne Authorization-Kopf senden
                r = self.http.request("PUT", ziel, data=stueck, timeout=self.k.timeout, headers={
                    "Content-Length": str(len(stueck)), "Content-Range": f"bytes {start}-{ende}/{gesamt}"})
            except requests.RequestException as exc:
                raise MailFehler(f"Upload von {name} abgebrochen: {exc}") from exc
            if r.status_code not in (200, 201):
                raise MailFehler(f"Upload von {name} fehlgeschlagen ({r.status_code}): {self._fehlertext(r)}")

    # ---------------------------------------------------------------- Empfang
    def _ordner(self, pfad):
        """Ordnername/-pfad („Posteingang/Rechnungen“, well-known „Inbox“) → Ordner-ID."""
        if pfad in self._ordner_ids:
            return self._ordner_ids[pfad]
        teile = [t for t in pfad.split("/") if t]
        if not teile:
            raise MailFehler("Kein Ordner angegeben.", voruebergehend=False)
        eltern, start = None, 0
        if teile[0].lower() in BEKANNTE_ORDNER:
            eltern, start = teile[0].lower(), 1
        for teil in teile[start:]:
            basis = f"{self.nutzer}/mailFolders/{eltern}/childFolders" if eltern else f"{self.nutzer}/mailFolders"
            name = teil.replace("'", "''")
            r = self._anfrage("GET", basis, params={"$filter": f"displayName eq '{name}'", "$select": "id"})
            treffer = r.json().get("value", [])
            if not treffer:
                raise MailFehler(f"Ordner „{pfad}“ im Postfach {self.k.graph_postfach} nicht vorhanden.",
                                 voruebergehend=False)
            eltern = treffer[0]["id"]
        self._ordner_ids[pfad] = eltern
        return eltern

    def oeffnen(self, ordner=None):
        self._ordner_id = self._ordner(ordner or self.k.ordner)
        self._anfrage("GET", f"{self.nutzer}/mailFolders/{quote(self._ordner_id)}", params={"$select": "id"})
        return self

    def nachrichten(self, alle=False, limit=50):
        url = f"{self.nutzer}/mailFolders/{quote(self._ordner_id)}/messages"
        params = {"$select": "id,internetMessageId", "$top": str(min(limit, 100))}
        if not alle:
            params["$filter"] = "isRead eq false"
        ids = []
        while url and len(ids) < limit:
            daten = self._anfrage("GET", url, params=params).json()
            ids += [m["id"] for m in daten.get("value", [])]
            url, params = daten.get("@odata.nextLink"), None
        for mid in ids[:limit]:
            try:
                roh = self._anfrage("GET", f"{self.nutzer}/messages/{quote(mid)}/$value").content
            except MailFehler as exc:
                log.warning("Graph: Nachricht nicht ladbar: %s", exc)
                roh = b""
            yield EingangsNachricht(kennung=mid, roh=roh)

    def kennzeichnen(self, kennung, ziel=""):
        url = f"{self.nutzer}/messages/{quote(kennung)}"
        self._anfrage("PATCH", url, json={"isRead": True})
        if ziel:
            try:
                self._anfrage("POST", f"{url}/move", erwartet=(200, 201), json={"destinationId": self._ordner(ziel)})
                return "verschoben"
            except MailFehler as exc:
                log.warning("Graph: Verschieben nach %s fehlgeschlagen (%s) – nur als gelesen markiert.", ziel, exc)
        return "gelesen"

    # ---------------------------------------------------------------- Test
    def verbindungstest(self, versand=True, empfang=True):
        try:
            self._token(neu=True)
        except MailFehler as exc:
            return [Testergebnis("Anmeldung", False, str(exc))]
        ergebnisse = [Testergebnis("Anmeldung", True, f"OAuth2-Token für Tenant {self.k.tenant_id} erhalten.")]
        try:
            self._anfrage("GET", f"{self.nutzer}/mailFolders/inbox", params={"$select": "id,displayName"})
            ergebnisse.append(Testergebnis("Postfach", True, f"Postfach {self.k.graph_postfach} erreichbar "
                                                             "(Mail.ReadWrite)."))
        except MailFehler as exc:
            ergebnisse.append(Testergebnis("Postfach", False, str(exc)))
            return ergebnisse
        if empfang:
            try:
                self._ordner(self.k.ordner)
                ergebnisse.append(Testergebnis("Empfang", True, f"Abrufordner „{self.k.ordner}“ gefunden."))
            except MailFehler as exc:
                ergebnisse.append(Testergebnis("Empfang", False, str(exc)))
        if versand:
            ergebnisse.append(Testergebnis("Versand", True, "Mail.Send wird beim ersten Versand bzw. mit einer "
                                                            "Testmail geprüft."))
        return ergebnisse
