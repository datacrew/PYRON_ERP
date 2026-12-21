"""MCP-Schnittstelle (P6 Feature B3).

Stellt ausgewählte ERP-Funktionen für kompatible KI-Clients (Model Context Protocol, Transport „Streamable HTTP",
JSON-RPC 2.0) kontrolliert bereit – ausschließlich **lesend**. Ein externer Client meldet sich mit einem
**MCP-Zugang** (Bearer-Token) an, der fest an einen ERP-Benutzer gebunden ist. Jeder Aufruf wird mit den
Modulrechten genau dieses Benutzers geprüft; zusätzlich muss die Administration jede Funktion (Werkzeug) und jeden
Datenbereich (Datenkategorie) für den Zugang ausdrücklich freigeben. Es gibt keine freie SQL-Ausführung, nur feste
Abfragen über das ORM in einer schreibgeschützten Transaktion. Personal-, Finanz- und Dokumenten-/E-Mail-Daten sind
nicht freigebbar. Widerrufene, pausierte oder abgelaufene Zugänge funktionieren nicht mehr; jeder Aufruf und jedes
sicherheitsrelevante Ereignis (Fehlanmeldung, verweigerte Funktion, Limit, Widerruf …) wird unveränderlich
protokolliert (DB-Trigger). ``ERP_MCP_AKTIV=0`` (Standard) schaltet die Schnittstelle systemweit ab (Notschalter).

Rechte-Modul „MCP-Schnittstelle" (Code ``mcp``):

* **lesen**     – MCP-Schnittstelle mit einem eigenen Zugang nutzen; eigene Zugänge und das eigene Protokoll
  ansehen, eigene Zugänge widerrufen
* **freigeben** – Zugänge für Benutzer einrichten, Funktionen und Datenbereiche freigeben, Token erneuern,
  pausieren und widerrufen; Protokoll aller Zugänge einsehen
"""
from django.apps import AppConfig


class McpConfig(AppConfig):
    name = "apps.mcp"
    label = "mcp"
    verbose_name = "MCP-Schnittstelle"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "mcp",
        "name": "MCP-Schnittstelle",
        "beschreibung": "Lesender Zugriff externer KI-Clients über das Model Context Protocol: Zugänge mit Token je "
                        "Benutzer, ausdrücklich freigegebene Funktionen und Datenbereiche, Benutzerrechte, "
                        "Widerruf und unveränderliches Protokoll",
        "icon": "bi-plug",
        "reihenfolge": 91,
        "url_name": "mcp:index",
        "geplant": [],
    }
