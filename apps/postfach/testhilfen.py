"""Test-Attrappen für SMTP und Microsoft Graph (kein Netzwerk). IMAP siehe apps.dms.tests.FakeImap."""
import email
import json
from email import policy
from urllib.parse import unquote, urlparse


class FakeSmtp:
    """Ersatz für smtplib.SMTP/SMTP_SSL: speichert gesendete Nachrichten klassenweit."""

    gesendet = []
    instanzen = []
    fehler = None  # Exception-Instanz, die send_message werfen soll
    passwort = "geheim"

    def __init__(self, host, port, timeout=None, context=None):
        if host == "unerreichbar":
            raise OSError("Name or service not known")
        self.host, self.port, self.context, self.tls, self.angemeldet = host, port, context, False, None
        FakeSmtp.instanzen.append(self)

    def starttls(self, context=None):
        self.tls, self.context = True, context
        return 220, b"bereit"

    def login(self, user, passwort):
        import smtplib

        if passwort != self.passwort:
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication failed")
        self.angemeldet = user
        return 235, b"ok"

    def send_message(self, msg, from_addr=None, to_addrs=None):
        if FakeSmtp.fehler is not None:
            raise FakeSmtp.fehler
        FakeSmtp.gesendet.append({"msg": msg, "von": from_addr, "an": list(to_addrs or []),
                                  "roh": msg.as_bytes()})
        return {}

    def noop(self):
        return 250, b"ok"

    def quit(self):
        return 221, b"bye"

    @classmethod
    def zuruecksetzen(cls):
        cls.gesendet, cls.instanzen, cls.fehler = [], [], None


class FakeAntwort:
    def __init__(self, status_code=200, daten=None, content=b"", headers=None):
        self.status_code, self._daten, self.headers = status_code, daten, headers or {}
        self.content = content if content else (json.dumps(daten).encode() if daten is not None else b"")
        self.text = self.content.decode("utf-8", "replace")

    def json(self):
        if self._daten is None:
            raise ValueError("kein JSON")
        return self._daten


class FakeGraph:
    """Ersatz für requests.Session gegen login.microsoftonline.com und graph.microsoft.com.

    postfaecher: {upn: {"ordner": {ordner_id: {"name": ..., "eltern": id|None}},
                        "mails": {msg_id: {"roh": bytes, "ordner": id, "gelesen": bool}}}}
    """

    postfaecher = {}
    anfragen = []
    gesendet = []
    secret = "graph-geheim"
    token_nr = 0
    abgelaufen = set()  # Tokens, die mit 401 abgelehnt werden
    verboten = set()  # Pfadteile, die 403 liefern (z. B. "sendMail")

    def __init__(self):
        self.entwuerfe = {}

    @classmethod
    def zuruecksetzen(cls):
        cls.postfaecher, cls.anfragen, cls.gesendet, cls.token_nr = {}, [], [], 0
        cls.abgelaufen, cls.verboten = set(), set()

    @classmethod
    def postfach(cls, upn, mails=()):
        pf = {"ordner": {"inbox": {"name": "Posteingang", "eltern": None},
                         "ID-ERP": {"name": "ERP", "eltern": "inbox"},
                         "ID-VERARBEITET": {"name": "Verarbeitet", "eltern": "ID-ERP"},
                         "ID-FEHLER": {"name": "Fehler", "eltern": "ID-ERP"}},
              "mails": {}}
        for i, roh in enumerate(mails, 1):
            pf["mails"][f"M{i}"] = {"roh": roh, "ordner": "inbox", "gelesen": False}
        cls.postfaecher[upn] = pf
        return pf

    def request(self, methode, url, headers=None, data=None, json=None, params=None, timeout=None):
        teile = urlparse(url)
        FakeGraph.anfragen.append({"methode": methode, "url": url, "headers": headers or {}, "json": json,
                                   "params": params, "data": data})
        if teile.netloc == "login.microsoftonline.com":
            if data.get("client_secret") != self.secret:
                return FakeAntwort(401, {"error": "invalid_client", "error_description": "AADSTS7000215: Invalid "
                                                                                        "client secret provided."})
            FakeGraph.token_nr += 1
            return FakeAntwort(200, {"access_token": f"token-{FakeGraph.token_nr}", "expires_in": 3599})
        if teile.netloc == "upload.example":
            return FakeAntwort(201, {})
        token = (headers or {}).get("Authorization", "").removeprefix("Bearer ")
        if token in FakeGraph.abgelaufen:
            return FakeAntwort(401, {"error": {"code": "InvalidAuthenticationToken", "message": "Token abgelaufen"}})
        pfad = unquote(teile.path).removeprefix("/v1.0")
        if any(v in pfad for v in FakeGraph.verboten):
            return FakeAntwort(403, {"error": {"code": "ErrorAccessDenied", "message": "Access is denied."}})
        segmente = pfad.strip("/").split("/")
        if segmente[0] != "users" or segmente[1] not in self.postfaecher:
            return FakeAntwort(404, {"error": {"code": "ErrorInvalidUser", "message": "unbekanntes Postfach"}})
        upn, rest = segmente[1], segmente[2:]
        pf = self.postfaecher[upn]
        if rest == ["sendMail"]:
            FakeGraph.gesendet.append({"upn": upn, **json})
            return FakeAntwort(202)
        if rest[0] == "mailFolders":
            return self._ordner(pf, rest[1:], params or {})
        if rest[0] == "messages":
            return self._nachricht(upn, pf, methode, rest[1:], json)
        raise AssertionError(f"unerwartet: {methode} {pfad}")

    def _ordner(self, pf, rest, params):
        if not rest or rest[-1] == "childFolders":
            eltern = rest[0] if rest else None
            name = params.get("$filter", "").split("'")[1].replace("''", "'") if "$filter" in params else None
            werte = [{"id": i, "displayName": o["name"]} for i, o in pf["ordner"].items()
                     if o["eltern"] == eltern and (name is None or o["name"] == name)]
            return FakeAntwort(200, {"value": werte})
        fid = rest[0]
        if fid not in pf["ordner"]:
            return FakeAntwort(404, {"error": {"code": "ErrorItemNotFound", "message": "Ordner fehlt"}})
        if len(rest) == 1:
            return FakeAntwort(200, {"id": fid, "displayName": pf["ordner"][fid]["name"]})
        if rest[1] == "messages":
            nur_ungelesen = "isRead eq false" in params.get("$filter", "")
            werte = [{"id": i, "internetMessageId": f"<{i}>"} for i, m in pf["mails"].items()
                     if m["ordner"] == fid and not (nur_ungelesen and m["gelesen"])]
            return FakeAntwort(200, {"value": werte})
        raise AssertionError(rest)

    def _nachricht(self, upn, pf, methode, rest, daten):
        if not rest and methode == "POST":  # Entwurf
            mid = f"E{len(self.entwuerfe) + 1}"
            self.entwuerfe[mid] = {"upn": upn, "message": daten, "anhaenge": []}
            return FakeAntwort(201, {"id": mid})
        mid = rest[0]
        if mid in self.entwuerfe:
            e = self.entwuerfe[mid]
            if rest[1:] == ["attachments"]:
                e["anhaenge"].append(daten["name"])
                return FakeAntwort(201, {"id": "A"})
            if rest[1:] == ["attachments", "createUploadSession"]:
                e["anhaenge"].append(daten["AttachmentItem"]["name"])
                return FakeAntwort(201, {"uploadUrl": "https://upload.example/sitzung"})
            if rest[1:] == ["send"]:
                FakeGraph.gesendet.append({"upn": upn, "message": e["message"], "anhaenge": e["anhaenge"]})
                return FakeAntwort(202)
        m = pf["mails"].get(mid)
        if m is None:
            return FakeAntwort(404, {"error": {"code": "ErrorItemNotFound", "message": "Nachricht fehlt"}})
        if rest[1:] == ["$value"]:
            return FakeAntwort(200, content=m["roh"])
        if methode == "PATCH":
            m["gelesen"] = daten.get("isRead", m["gelesen"])
            return FakeAntwort(200, {"id": mid})
        if rest[1:] == ["move"]:
            m["ordner"] = daten["destinationId"]
            return FakeAntwort(201, {"id": mid})
        raise AssertionError(rest)


def mail_lesen(roh):
    return email.message_from_bytes(roh, policy=policy.default)
