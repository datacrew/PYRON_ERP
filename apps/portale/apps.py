"""Rechte-Modul „Kunden-/Lieferantenportal" (P5 Feature E8) – interne Verwaltung der Portalzugänge.

Das Portal selbst (``/portal/``) hat eigene Benutzer (``PortalBenutzer``) mit eigenen Portalrollen und eigener
Sitzung; Portalbenutzer sind keine Django-Benutzer und haben daher nie Zugriff auf das interne ERP. Die Rechte
unten gelten nur für interne Mitarbeiter, die die Portalzugänge verwalten:

* lesen     = Übersicht, Portalbenutzer, Lieferantenbestätigungen und Zugriffsprotokoll ansehen
* anlegen   = Portalbenutzer anlegen und einladen
* aendern   = Portalbenutzer bearbeiten, sperren/entsperren, Einladung bzw. Passwort-Rücksetzung erneut senden
* freigeben = Lieferantenbestätigungen übernehmen (Liefertermine in die Bestellung) oder verwerfen
* loeschen  = Portalbenutzer deaktivieren (nichts wird gelöscht; das Protokoll bleibt vollständig)

Standardprofile: Portalverwaltung (alle Rechte), Sachbearbeiter Einkauf (lesen, anlegen, ändern, freigeben),
Vertrieb (lesen, anlegen, ändern), Leitung und Buchhaltung (lesen); „Nur Lesen" liest.
"""
from django.apps import AppConfig


class PortaleConfig(AppConfig):
    name = "apps.portale"
    label = "portale"
    verbose_name = "Kunden-/Lieferantenportal"
    default_auto_field = "django.db.models.BigAutoField"
