"""Rechte-Modul „Intercompany" (P4 Feature 13: Intercompany-Buchhaltung).

* lesen     = Konzernkreis, IC-Verrechnungen, Saldenabstimmungen, Protokoll und Konsolidierungsberichte ansehen,
              IC-Belege und Saldenbestätigungen exportieren
* anlegen   = Konzerngesellschaft und IC-Verrechnung (Entwurf) anlegen, IC-Beleg des Partners importieren,
              Saldenabstimmung anlegen bzw. Saldenbestätigung des Partners einlesen
* aendern   = Entwürfe und Konzerngesellschaften bearbeiten, Partnersaldo manuell erfassen, eigenen Saldo
              aktualisieren
* freigeben = IC-Verrechnung in die Fibu buchen bzw. stornieren, Saldenabstimmung abschließen
* loeschen  = Entwürfe löschen, unbenutzte Konzerngesellschaften löschen

Jede PYRON-Installation führt genau eine Gesellschaft (Mandant). Intercompany-Vorgänge werden in der eigenen
Fibu gebucht und als signierte JSON-Datei (IC-Beleg, Saldenbestätigung) mit der Partnergesellschaft ausgetauscht.
"""
from django.apps import AppConfig


class IntercompanyConfig(AppConfig):
    name = "apps.intercompany"
    label = "intercompany"
    verbose_name = "Intercompany"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "intercompany",
        "name": "Intercompany",
        "beschreibung": "Konzernkreis mit verbundenen Gesellschaften, IC-Verrechnungen mit automatischer Buchung auf "
                        "IC-Verrechnungskonten, Austausch von IC-Belegen und Saldenbestätigungen per Datei, "
                        "Saldenabstimmung mit Differenzanalyse und Eliminierungsliste zur Konsolidierung",
        "icon": "bi-buildings",
        "reihenfolge": 83,
        "url_name": "intercompany:index",
        "geplant": [],
    }
