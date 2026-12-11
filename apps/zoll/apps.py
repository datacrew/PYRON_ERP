"""Zoll-Stammdaten & Einfuhr-Referenzkalkulation (P5 Feature C1).

Kein eigenes Rechte-Modul – die Rechte folgen den Fachbereichen:

* Zollsätze ansehen = ``stammdaten`` lesen; anlegen, beenden, korrigieren, CSV-Import = ``stammdaten`` aendern;
  löschen (nur noch nicht wirksame Sätze) = ``stammdaten`` loeschen
* Einfuhrkalkulationen ansehen = ``einkauf`` lesen; berechnen und speichern = ``einkauf`` anlegen
"""
from django.apps import AppConfig


class ZollConfig(AppConfig):
    name = "apps.zoll"
    label = "zoll"
    verbose_name = "Zoll"
    default_auto_field = "django.db.models.BigAutoField"
