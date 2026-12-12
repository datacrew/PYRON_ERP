"""Rechte-Modul „Änderungswesen (ECO)" (P5 Feature E7) – Stücklisten-/Arbeitsplanrevisionen und Änderungsanträge.

* lesen     = Übersicht, Änderungsanträge, Revisionen je Erzeugnis, Revisionsvergleich, Protokoll, PDF
* anlegen   = Änderungsantrag anlegen und zur Freigabe beantragen (= „Beantragen")
* aendern   = Antrag im Entwurf bearbeiten (Kopf, Komponenten, Arbeitsgänge der neuen Revision)
* freigeben = beantragten Antrag freigeben, ablehnen oder zur Überarbeitung zurückgeben (= „Freigeben");
              zusätzlich Vier-Augen-Prinzip: wer beantragt hat, darf nicht selbst freigeben (abschaltbar über
              ``ERP_ECO_VIER_AUGEN``)
* loeschen  = offenen Antrag zurückziehen (Revisionsentwürfe werden verworfen, nichts wird gelöscht)

Standardprofile: Arbeitsvorbereitung (lesen, anlegen, ändern, löschen), Produktion und Qualitätsbeauftragter
(lesen, anlegen), Fertigungsleitung und Leitung (lesen, freigeben); „Nur Lesen" liest.
"""
from django.apps import AppConfig


class AenderungswesenConfig(AppConfig):
    name = "apps.aenderungswesen"
    label = "aenderungswesen"
    verbose_name = "Änderungswesen (ECO)"
    default_auto_field = "django.db.models.BigAutoField"
