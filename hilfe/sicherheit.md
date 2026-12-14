---
titel: Zwei-Faktor-Anmeldung und Passwortrichtlinie
bereich: Verwaltung
modul:
seiten: core:konto_sicherheit, core:geraet_*, core:codes_neu, core:passwort_aendern, core:sicherheit*
stichworte: 2FA, Zwei-Faktor, Zwei-Faktor-Anmeldung, MFA, TOTP, Authenticator, Google Authenticator, Microsoft Authenticator, FreeOTP, Aegis, QR-Code, Einrichtungsschlüssel, Wiederherstellungscode, Backup-Code, Handy verloren, Passwort, Passwortrichtlinie, Passwort ändern, Passwortwechsel, Passwortablauf, Passwort-Historie, Komplexität, Sperre, gesperrt, Fehlversuche, entsperren, Sicherheitsprotokoll, Anmeldung, Anmeldeprotokoll, API-Token, Basic-Auth, LDAP
reihenfolge: 96
---
PYRON ERP schützt Konten mit einer **Zwei-Faktor-Anmeldung** (Authenticator-App, TOTP nach RFC 6238) und einer **Passwortrichtlinie**. Alle Anmeldungen, Fehlversuche, Sperren und Änderungen an der Zwei-Faktor-Anmeldung landen im unveränderbaren **Sicherheitsprotokoll**.

## Zwei-Faktor-Anmeldung einrichten

1. Klicken Sie oben rechts auf Ihren **Benutzernamen** → [Mein Konto – Sicherheit](url:core:konto_sicherheit).
2. **Zwei-Faktor-Anmeldung einrichten** wählen und einen Namen für das Gerät vergeben (z. B. „Diensthandy“).
3. Den **QR-Code** mit einer Authenticator-App scannen (z. B. Microsoft Authenticator, Google Authenticator, FreeOTP, Aegis). Geht das nicht, den angezeigten **Einrichtungsschlüssel** von Hand eintippen.
4. Den sechsstelligen Code aus der App eingeben → **Bestätigen**.
5. Nach der ersten Einrichtung erscheinen **10 Wiederherstellungscodes** (Format `abcd-efgh`). Drucken oder speichern Sie diese sicher – sie werden **nur einmal angezeigt** und sind im System nur als Hash gespeichert.

Ab jetzt fragt PYRON ERP nach Benutzername und Passwort zusätzlich den **Code aus der App** ab. Jeder Code gilt nur einmal (Schutz gegen Wiederholung) und rund 30 Sekunden; eine Abweichung der Handy-Uhr um ±30 Sekunden wird toleriert.

Sie können **mehrere Geräte** einrichten (z. B. Handy und Tablet). Ein Gerät entfernen Sie mit Ihrem Passwort. Ist die Zwei-Faktor-Anmeldung für Sie Pflicht, kann das letzte Gerät nicht entfernt werden.

### Handy verloren oder kein Zugriff auf die App

- Auf der Anmeldeseite statt des App-Codes einen **Wiederherstellungscode** eingeben. Jeder Code funktioniert genau einmal.
- Danach unter [Mein Konto – Sicherheit](url:core:konto_sicherheit) ein neues Gerät einrichten und bei Bedarf **neue Wiederherstellungscodes** erzeugen (die alten werden damit ungültig).
- Ohne Codes hilft nur die Verwaltung: Sie kann Ihre Zwei-Faktor-Anmeldung **zurücksetzen** (siehe unten).

## Pflicht und Übergangsfrist

Die Verwaltung legt fest, für wen die Zwei-Faktor-Anmeldung **Pflicht** ist – Standard: **Systemadministratoren** sowie die Profile **Administrator**, **Buchhaltung** und **Leitung**. Mit der ersten Anmeldung nach Inkrafttreten beginnt eine **Übergangsfrist** (Standard **14 Tage**); bis dahin weist ein Hinweis auf die Einrichtung hin. Nach Ablauf der Frist ist nur noch die Seite zur Einrichtung erreichbar.

## Passwortrichtlinie

Standardwerte (änderbar unter [Sicherheitsrichtlinie](url:core:sicherheit_richtlinie)):

| Regel | Standard |
|---|---|
| Mindestlänge | **12 Zeichen** |
| Zeichenklassen | mindestens **3 von 4** (Kleinbuchstaben, Großbuchstaben, Ziffern, Sonderzeichen) |
| Historie | keine Wiederverwendung der letzten **5** Passwörter |
| Maximales Alter | **0 = kein Ablauf** (Empfehlung BSI/NIST: nur bei Verdacht wechseln); z. B. 90 Tage erzwingt danach einen Wechsel |
| Sperre | nach **5** Fehlversuchen in Folge für **15 Minuten** |

Zusätzlich gelten die üblichen Django-Prüfungen (nicht zu ähnlich zu Benutzername, Name oder E-Mail-Adresse, keine gängigen Passwörter). Ihr Passwort ändern Sie unter [Passwort ändern](url:core:passwort_aendern). Ist das Passwort abgelaufen oder hat die Verwaltung einen Wechsel angeordnet, führt die Anmeldung direkt dorthin; andere Seiten sind bis zum Wechsel gesperrt.

Bei einer **Sperre** nach Fehlversuchen hilft Warten (die Sperre endet automatisch) oder die Verwaltung hebt sie auf. Während der Sperre wird das Passwort gar nicht erst geprüft – auch nicht gegen LDAP.

## LDAP / Active Directory

Benutzer, die sich über LDAP anmelden, nutzen die Zwei-Faktor-Anmeldung genauso. **Passwortlänge, -historie und -ablauf** regelt bei ihnen das Verzeichnis (z. B. die Domänenrichtlinie); PYRON ERP erzwingt dafür keinen Wechsel. Die **Sperre nach Fehlversuchen** gilt dagegen auch für LDAP-Konten.

## REST-API

- **API-Token** (`Authorization: Token …`) bleiben nutzbar. Beim Abruf über `POST /api/v1/token/` senden Benutzer mit Zwei-Faktor-Anmeldung zusätzlich das Feld `code` (App- oder Wiederherstellungscode). Jeder Abruf steht im Sicherheitsprotokoll.
- **Basic-Auth** (Benutzername + Passwort bei jedem Aufruf) wird für Benutzer mit Zwei-Faktor-Anmeldung und nach Ablauf der Übergangsfrist **abgelehnt** – ein Passwort allein ersetzt den zweiten Faktor nicht.
- Verwaltung per API: `/api/v1/sicherheit/benutzer/` (Status, Aktionen `zuruecksetzen`, `entsperren`, `passwort-erzwingen`), `/api/v1/sicherheit/protokoll/`, `/api/v1/sicherheit/richtlinie/`; eigener Status: `/api/v1/sicherheit/mein-status/`.

## Für die Verwaltung

Unter **Verwaltung → [Sicherheit & 2FA](url:core:sicherheit)** sehen Sie für jeden Benutzer: Zwei-Faktor aktiv/Pflicht, Sperre, Fehlversuche, angeordneten Passwortwechsel.

| Recht im Modul „Verwaltung“ | Erlaubt | Standardprofile |
|---|---|---|
| Lesen | Übersicht, Richtlinie und Sicherheitsprotokoll ansehen | Administrator, Leitung |
| Ändern | Zwei-Faktor **zurücksetzen**, Sperre **aufheben**, **Passwortwechsel erzwingen**, Richtlinie ändern | Administrator |

Systemadministratoren sehen und dürfen alles. **Zurücksetzen** löscht alle Geräte und Wiederherstellungscodes des Benutzers; er meldet sich danach wieder nur mit Passwort an und muss – bei Pflicht – innerhalb der Frist neu einrichten. Geben Sie einen **Grund** an (z. B. „Handy verloren, Identität telefonisch geprüft“); er steht im Protokoll.

### Sicherheitsprotokoll

Das [Sicherheitsprotokoll](url:core:sicherheit_protokoll) verzeichnet Anmeldungen und Abmeldungen, Fehlversuche, Sperren und Entsperrungen, Einrichtung/Entfernung/Zurücksetzen der Zwei-Faktor-Anmeldung, benutzte und neu erzeugte Wiederherstellungscodes, Passwortänderungen, Token-Abrufe, abgelehnte API-Anmeldungen und Richtlinienänderungen – jeweils mit Zeitpunkt, IP-Adresse und ausführender Person. Die Einträge sind per Datenbank-Trigger **unveränderbar und nicht löschbar** und über eine **SHA-256-Hashkette** verkettet; `python manage.py erp_pruefen` prüft Trigger und Kette. Passwörter, Codes und TOTP-Geheimnisse stehen nie im Protokoll oder im Audit-Log; die Geheimnisse liegen verschlüsselt in der Datenbank.

## Grenzen

- Nur Authenticator-Apps (TOTP); keine SMS, E-Mail-Codes, Hardware-Schlüssel (WebAuthn/FIDO2) oder „Gerät merken“.
- Das **Kunden-/Lieferantenportal** hat eine eigene Anmeldung **ohne** Zwei-Faktor-Anmeldung (eigene Sperre und Sitzungs-Timeout).
