"""Einfacher Ereignisbus für die Kommunikation zwischen Modulen (auf Basis von Django-Signals).

Module kennen sich so nicht direkt: Das Belegmodul veröffentlicht z. B. „beleg.festgeschrieben“,
die Finanzbuchhaltung abonniert das Ereignis und erzeugt (ab Phase 4) die Buchung.

    from apps.core.events import abonnieren, veroeffentlichen

    @abonnieren("beleg.festgeschrieben")
    def buchen(beleg, benutzer=None, **kwargs): ...

    veroeffentlichen("beleg.festgeschrieben", beleg=beleg, benutzer=user)
"""
import logging

from django.dispatch import Signal

logger = logging.getLogger("apps.core.events")
_ereignis = Signal()

# Bekannte Ereignisse (Dokumentation; weitere dürfen frei ergänzt werden)
EREIGNISSE = {
    "beleg.freigegeben": "Beleg wurde freigegeben und hat seine Nummer erhalten",
    "beleg.festgeschrieben": "Beleg wurde GoBD-konform festgeschrieben und archiviert",
    "beleg.storniert": "Beleg wurde storniert",
    "lager.bewegung": "Lagerbewegung gebucht (bewegung, benutzer)",
    "bestand.unterschritten": "Frei verfügbarer Bestand unter Meldebestand (artikel, verfuegbar, meldebestand)",
    "inventur.gebucht": "Inventur gebucht (inventur, benutzer)",
    "bestellung.freigegeben": "Einkaufsbestellung/Anfrage freigegeben, Nummer vergeben (bestellung, benutzer)",
    "bestellung.storniert": "Einkaufsbestellung storniert (bestellung, benutzer)",
    "bestellung.status": "Lieferstatus einer Bestellung geändert (bestellung, status)",
    "wareneingang.gebucht": "Wareneingang gebucht – Grundlage für spätere Rechnungsprüfung / WE-RE-Verrechnung "
                            "(wareneingang, bestellung, wert, benutzer)",
    "produktion.freigegeben": "Fertigungsauftrag freigegeben, Material und Arbeitsgänge kopiert (auftrag, benutzer)",
    "produktion.material_entnommen": "Material zum Fertigungsauftrag entnommen (auftrag, entnahmen, wert, benutzer)",
    "produktion.rueckmeldung": "Rückmeldung Gut/Ausschuss/Nacharbeit zu einem Arbeitsgang (rueckmeldung)",
    "produktion.fertiggemeldet": "Fertigmeldung mit Lagerzugang zu Herstellkosten (auftrag, fertigmeldung, wert, "
                                 "benutzer)",
    "produktion.terminiert": "Fertigungsauftrag terminiert – Kapazitätsplanung (auftrag, richtung, begrenzt, benutzer)",
    "produktion.umgeplant": "Arbeitsgang manuell verschoben/umgesetzt, protokolliert (arbeitsgang, benutzer)",
    "instandhaltung.stoerung": "Störmeldung erfasst (stoermeldung, benutzer) – P5 E3",
    "instandhaltung.erledigt": "Wartungsauftrag erledigt, Nachweis festgeschrieben (auftrag, benutzer) – P5 E3",
    "pruefmittel.gesperrt": "Prüfmittel gesperrt – manuell oder Kalibrierung n. i. O. (pruefmittel, grund) – P5 E6",
    "pruefmittel.faellig": "Fälligkeitsprüfung: Prüfmittel gesperrt bzw. bald fällig (gesperrt, bald) – P5 E6",
    "pruefmittel.achtd_abgeschlossen": "8D-Report abgeschlossen und festgeschrieben (achtd) – P5 E6",
    "pruefmittel.empb_entschieden": "Erstmusterprüfbericht entschieden (empb, entscheidung) – P5 E6",
    "aenderungswesen.beantragt": "Änderungsantrag (ECO) zur Freigabe beantragt (antrag, benutzer) – P5 E7",
    "aenderungswesen.freigegeben": "Änderungsantrag freigegeben, neue Revisionen gültig; umgestellte FA-Entwürfe "
                                   "(antrag, umgestellt, benutzer) – P5 E7",
    "aenderungswesen.abgelehnt": "Änderungsantrag abgelehnt, Revisionsentwürfe verworfen (antrag, benutzer) – P5 E7",
    "portale.bestaetigung": "Lieferantenbestätigung im Portal erfasst (bestaetigung, bestellung) – P5 E8",
    "vertraege.freigegeben": "Vertrag freigegeben (aktiv) (vertrag, benutzer) – P5 E9",
    "vertraege.gekuendigt": "Vertrag gekündigt (vertrag, zum, benutzer) – P5 E9",
    "vertraege.verlaengert": "Vertragslaufzeit verlängert (vertrag, ende, automatisch) – P5 E9",
    "vertraege.beendet": "Vertrag beendet (vertrag, datum) – P5 E9",
    "vertraege.frist_faellig": "Vertragsfristen im Erinnerungszeitraum (fristen) – P5 E9",
    "charge.gesperrt": "Charge/Seriennummer gesperrt (Qualität) (charge, grund, benutzer)",
    "charge.entsperrt": "Sperre einer Charge/Seriennummer aufgehoben (charge, grund, benutzer)",
    "wareneingang.qs_entschieden": "QS-Entscheid zu einer WE-Position (position, entscheid, ruecksendung, benutzer)",
    "qualitaet.abweichung_angelegt": "Abweichung/Lieferantenreklamation angelegt (abweichung, benutzer)",
    "qualitaet.abweichung_gemeldet": "Abweichung an den Lieferanten gemeldet (abweichung, benutzer)",
    "qualitaet.abweichung_abgeschlossen": "Abweichung abgeschlossen (abweichung, benutzer)",
    "qualitaet.lieferantenstatus": "Qualitätsstatus eines Lieferanten geändert (lieferant, status, benutzer)",
    "qualitaet.lieferant_gesperrt": "Lieferant in der Lieferantenqualität gesperrt (lieferant, grund, benutzer)",
    "anlagen.aktiviert": "Anlage aktiviert (anlage, benutzer)",
    "anlagen.afa_gebucht": "AfA-Lauf gebucht – Sammelbuchung in der Fibu (lauf, benutzer)",
    "anlagen.abgang": "Anlagenabgang gebucht (anlage, benutzer)",
    "anlagen.investition_genehmigt": "Investition genehmigt (investition, benutzer)",
    "projekte.meilenstein_erreicht": "Projekt-Meilenstein als erreicht gemeldet (meilenstein, benutzer)",
    "projekte.abgeschlossen": "Projekt abgeschlossen, Kennzahlen festgeschrieben (projekt, benutzer)",
    "workflows.gestartet": "Freigabe angefordert (instanz, benutzer)",
    "workflows.schritt_offen": "Freigabestufe zur Entscheidung offen (instanz, schritt)",
    "workflows.genehmigt": "Freigabevorgang vollständig genehmigt (instanz, benutzer)",
    "workflows.abgelehnt": "Freigabevorgang abgelehnt (instanz, benutzer)",
    "workflows.eskaliert": "Freigabestufe nach Fristablauf eskaliert (instanz, schritt)",
    "vertrieb.lead_umgewandelt": "Lead in Kunde umgewandelt (lead, partner, benutzer)",
    "vertrieb.auftrag_angelegt": "Kundenauftrag angelegt (auftrag, benutzer)",
    "vertrieb.auftrag_bestaetigt": "Auftragsbestätigung festgeschrieben (auftrag, benutzer)",
    "vertrieb.lieferung_gebucht": "Lieferschein: Lagerabgang gebucht und festgeschrieben (lieferung, benutzer)",
    "vertrieb.rechnung_erstellt": "Rechnung/Sammelrechnung aus Lieferscheinen erstellt (rechnung, lieferungen, benutzer)",
    "versand.tour_verladen": "Tour verladen, Lieferscheine unterwegs (tour, benutzer)",
    "versand.zugestellt": "Lieferschein zugestellt (lieferung, benutzer)",
    "bde.korrigiert": "Zeitbuchung korrigiert oder nachgetragen – Stempelung bzw. Anwesenheit (objekt, art, aktion, "
                      "mitarbeiter, vorher, nachher, grund, benutzer); Grundlage des Korrekturprotokolls",
    "zeiterfassung.pruefung_abgeschlossen": "ArbZG-Prüflauf abgeschlossen (lauf, neu, offen)",
    "zeiterfassung.loeschlauf": "Löschlauf nach Aufbewahrungsfristen durchgeführt (lauf)",
    "versand.lvs_rueckmeldung": "Kommissionier-Rückmeldung aus dem LVS verarbeitet (lieferung, benutzer)",
    "benachrichtigungen.neu": "Neue Hinweise in der Benachrichtigungszentrale eines Empfängers (empfaenger, anzahl) "
                              "– P6 D3",
    "datenqualitaet.pruefung_abgeschlossen": "Prüflauf des Datenqualitäts-Cockpits abgeschlossen (lauf, neu, offen) "
                                             "– P6 D4",
    "szenarioplanung.gerechnet": "Simulationslauf eines Szenarios festgehalten (szenario, lauf, benutzer) – P6 D5",
    "energie.erfasst": "Energie-/Medienverbrauch erfasst (erfassung, nummer, medium, menge, einheit, geschaetzt) – P6 D6",
    "ki_aktionen.freigegeben": "KI-Vorschlag ausdrücklich freigegeben (vorschlag, benutzer) – P6 B4",
    "ki_aktionen.ausgefuehrt": "Freigegebener KI-Vorschlag über den Fachservice ausgeführt (vorschlag, benutzer, ergebnis) "
                               "– P6 B4",
}


def veroeffentlichen(name, **daten):
    logger.debug("Ereignis %s", name)
    return _ereignis.send(sender=name, **daten)


def abonnieren(name):
    def deco(fn):
        def empfaenger(sender, **kwargs):
            if sender == name:
                return fn(**kwargs)

        _ereignis.connect(empfaenger, weak=False, dispatch_uid=f"{name}:{fn.__module__}.{fn.__qualname__}")
        return fn

    return deco
