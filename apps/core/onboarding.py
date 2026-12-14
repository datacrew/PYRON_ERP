"""Rollenbasierte Einführung (Onboarding, Feature 16).

* Der Schrittkatalog ``SCHRITTE`` beschreibt kurze Aufgaben mit Ziel-Seite und Hilfeartikel.
* Welche Schritte ein Benutzer sieht, richtet sich nach seinen Berechtigungsprofilen (Feature 5,
  ``PROFIL_SCHRITTE``); ohne Standardprofil werden die Kern-Schritte aller Module mit Leserecht verwendet.
  Jeder Schritt erscheint nur, wenn der Benutzer das nötige Recht hat.
* Der Fortschritt liegt im Modell ``Einfuehrung`` (eine Zeile je Benutzer). Solange die Einführung weder
  abgeschlossen noch übersprungen ist, zeigt die Startseite sie als Karte an – damit erscheint sie beim
  ersten Login automatisch.
* Abfragen: Status 1 Query (je Request am User-Objekt zwischengespeichert), Profilnamen 1 Query – letztere nur,
  solange die Einführung angezeigt wird.
"""
from dataclasses import dataclass

from django.db import transaction
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .models import Einfuehrung
from .permissions import hat_recht


@dataclass(frozen=True)
class Schritt:
    code: str
    titel: str
    text: str
    url_name: str
    modul: str = ""          # leer = für alle angemeldeten Benutzer
    aktion: str = "lesen"
    hilfe: str = ""          # Slug des Hilfeartikels
    kern: bool = False       # Kern-Schritt eines Moduls (für Benutzer ohne Standardprofil)

    def erlaubt(self, user):
        return not self.modul or hat_recht(user, self.modul, self.aktion)

    @property
    def url(self):
        try:
            return reverse(self.url_name)
        except NoReverseMatch:  # Modul nicht installiert
            return ""


_KATALOG = [
    Schritt("allgemein_dashboard", "Startseite kennenlernen",
            "Ihr Dashboard zeigt Kennzahlen und Aufgaben. Über „Dashboard anpassen“ legen Sie fest, was Sie sehen.",
            "core:dashboard_anpassen", hilfe="dashboard"),
    Schritt("allgemein_hilfe", "Hilfe finden",
            "Das Fragezeichen oben rechts erklärt jede Seite. Die Hilfe-Übersicht ist durchsuchbar.",
            "core:hilfe", hilfe="hilfe"),
    Schritt("allgemein_suche", "Globale Suche nutzen",
            "Suchen Sie Artikel, Geschäftspartner oder Belegnummern über das Suchfeld oben.",
            "core:suche", hilfe="suche"),
    Schritt("stammdaten_artikel", "Artikelstamm ansehen",
            "Artikel mit Einheit, Preisen und Chargenpflicht sind die Grundlage aller Belege.",
            "stammdaten:artikel_liste", "stammdaten", hilfe="stammdaten", kern=True),
    Schritt("stammdaten_stueckliste", "Stücklisten und Arbeitspläne",
            "Stücklisten und Arbeitspläne bestimmen, wie ein Artikel gefertigt wird.",
            "stammdaten:stueckliste_liste", "stammdaten", hilfe="stammdaten"),
    Schritt("einkauf_bestellung", "Bestellungen verwalten",
            "Legen Sie Bestellungen an, geben Sie sie frei und versenden Sie sie als PDF.",
            "einkauf:liste", "einkauf", hilfe="einkauf", kern=True),
    Schritt("einkauf_vorschlag", "Bestellvorschlag nutzen",
            "Der Bestellvorschlag zeigt, was nach Mindestbestand und Bedarf nachbestellt werden sollte.",
            "einkauf:vorschlag", "einkauf", "anlegen", hilfe="einkauf"),
    Schritt("einkauf_disposition", "Bestellvorschläge aus Prognose prüfen",
            "Die Disposition schätzt den Verbrauch, begründet jeden Vorschlag und legt Bestellentwürfe je Lieferant an.",
            "einkauf:disposition", "einkauf", "anlegen", hilfe="forecasting"),
    Schritt("wareneingang_buchen", "Wareneingang buchen",
            "Buchen Sie gelieferte Ware gegen die Bestellung – auch Teillieferungen und QS-Prüfung.",
            "wareneingang:index", "wareneingang", hilfe="wareneingang", kern=True),
    Schritt("qualitaet_scorecard", "Lieferanten bewerten",
            "Die Scorecard bewertet Lieferanten nach Termin-, Mengen-, Qualitäts- und Preistreue (Klassen A/B/C). "
            "Abweichungen erfassen Sie im Wareneingang und verfolgen sie bis zum 8D-Abschluss.",
            "qualitaet:index", "qualitaet", hilfe="lieferantenqualitaet", kern=True),
    Schritt("anlagen_afa", "Anlagen und AfA",
            "Aktivieren Sie Anlagegüter (auch direkt aus der Eingangsrechnung), buchen Sie monatlich den AfA-Lauf in die "
            "Fibu und planen Sie Investitionen mit Genehmigung und Plan/Ist-Vergleich.",
            "anlagen:index", "anlagen", hilfe="anlagen", kern=True),
    Schritt("projekte_planen", "Projekte planen",
            "Legen Sie Projekte mit Phasen und Meilensteinen an, verfolgen Sie Termine im Gantt-Diagramm und "
            "vergleichen Sie Budget und Ist aus Bestellungen, Rechnungen, Fertigungszeiten und Projektbuchungen.",
            "projekte:index", "projekte", hilfe="projektplanung", kern=True),
    Schritt("workflows_freigaben", "Freigabeketten nutzen",
            "Unter „Meine Freigaben“ genehmigen oder ablehnen Sie Bestellungen, Eingangsrechnungen, DMS-Rechnungen und "
            "Investitionen, die auf Sie warten. Freigabeketten mit Betragsschwellen, Fristen und Vertretungen richtet "
            "die Leitung unter Workflows ein.",
            "workflows:index", "workflows", hilfe="workflows", kern=True),
    Schritt("zeiterfassung_compliance", "Arbeitszeit-Compliance prüfen",
            "Die Compliance-Übersicht zeigt ArbZG-Befunde (Höchstarbeitszeit, Ruhezeit, Pausen, Sonn- und Feiertage) "
            "nur anonymisiert ab der Mindestgruppengröße. Hinterlegen Sie zuerst die Betriebsvereinbarung mit ihren "
            "aktivierten Funktionen und Aufbewahrungsfristen; Einzelauswertungen erfordern ein eigenes Recht, einen "
            "Zweck und werden protokolliert.",
            "zeiterfassung:index", "zeiterfassung", hilfe="zeiterfassung", kern=True),
    Schritt("intercompany_verrechnen", "Intercompany verrechnen und abstimmen",
            "Legen Sie die verbundenen Gesellschaften an – IC-Forderungs- und Verbindlichkeitskonten werden dabei "
            "eröffnet. Leistungen, Umlagen und Darlehen buchen Sie als IC-Verrechnung, tauschen die Belege per Datei "
            "mit dem Partner aus und stimmen die Salden zum Stichtag ab.",
            "intercompany:index", "intercompany", hilfe="intercompany", kern=True),
    Schritt("lager_bestand", "Bestände prüfen",
            "Die Bestandsübersicht zeigt Mengen je Artikel, Lagerort und Charge.",
            "lager:uebersicht", "lager", hilfe="lager", kern=True),
    Schritt("lager_inventur", "Inventur durchführen",
            "Inventuren anlegen, Zählmengen erfassen und Differenzen automatisch buchen.",
            "lager:inventur_liste", "lager", "anlegen", hilfe="lager"),
    Schritt("versand_touren", "Touren planen",
            "Lieferungen zu Touren bündeln und Ladelisten drucken.",
            "versand:touren", "versand", hilfe="versand", kern=True),
    Schritt("produktion_fa", "Fertigungsaufträge steuern",
            "Fertigungsaufträge anlegen, freigeben, Laufkarte drucken und fertigmelden.",
            "produktion:liste", "produktion", hilfe="produktion", kern=True),
    Schritt("bde_terminal", "Am Terminal stempeln",
            "Mit Ausweis oder Personalnummer anmelden und Arbeitsgänge starten und beenden.",
            "produktion:terminal", "bde", hilfe="terminal", kern=True),
    Schritt("bde_stempelungen", "Stempelungen prüfen",
            "Laufende Stempelungen überwachen sowie Korrekturen und Nachträge erfassen.",
            "produktion:stempelungen", "bde", "aendern", hilfe="terminal"),
    Schritt("instandhaltung_melden", "Störung melden",
            "Störungen an Maschinen und Anlagen erfassen (auch mobil) und Zählerstände ablesen.",
            "instandhaltung:melden", "instandhaltung", "anlegen", hilfe="instandhaltung"),
    Schritt("instandhaltung_planen", "Wartung planen",
            "Wartungspläne pflegen, fällige Aufträge einplanen, Ersatzteile entnehmen und Nachweise abschließen.",
            "instandhaltung:index", "instandhaltung", "aendern", hilfe="instandhaltung", kern=True),
    Schritt("gefahrgut_pflegen", "Gefahrgutdaten pflegen",
            "UN-Nummern und ADR-Angaben an Artikeln pflegen und Sicherheitsdatenblätter aktuell halten.",
            "gefahrgut:index", "gefahrgut", "aendern", hilfe="gefahrgut", kern=True),
    Schritt("gefahrgut_papier", "Beförderungspapier erstellen",
            "Lieferschein auf Gefahrgut prüfen (1000-Punkte-Regel) und das Beförderungspapier erzeugen.",
            "gefahrgut:lieferscheine", "gefahrgut", "anlegen", hilfe="gefahrgut"),
    Schritt("preise_pflegen", "Preise pflegen",
            "Preislisten mit Staffeln und Gültigkeit anlegen, Rabattmatrix und Kundengruppen pflegen.",
            "preise:index", "preise", "aendern", hilfe="preise", kern=True),
    Schritt("pruefmittel_kalibrieren", "Prüfmittel kalibrieren",
            "Prüfmittel mit Kalibrierintervall pflegen, fällige Kalibrierungen nachweisen und gesperrte Mittel "
            "im Blick behalten.", "pruefmittel:index", "pruefmittel", "anlegen", hilfe="pruefmittel", kern=True),
    Schritt("pruefmittel_8d", "8D-Report bearbeiten",
            "Reklamationen strukturiert in den Disziplinen D1–D8 bearbeiten und den Report revisionssicher "
            "abschließen.", "pruefmittel:achtd_liste", "pruefmittel", "aendern", hilfe="pruefmittel"),
    Schritt("pruefmittel_empb", "Erstmuster prüfen",
            "Erstmusterprüfbericht mit Merkmalen und Messwerten erfassen und die Freigabe entscheiden.",
            "pruefmittel:empb_liste", "pruefmittel", "aendern", hilfe="pruefmittel"),
    Schritt("aenderungswesen_antrag", "Änderungsantrag stellen",
            "Stückliste oder Arbeitsplan über einen Änderungsantrag (ECO) als neue Revision bearbeiten, Gültigkeit "
            "ab Datum oder Charge festlegen und zur Freigabe beantragen.", "aenderungswesen:index",
            "aenderungswesen", "anlegen", hilfe="aenderungswesen", kern=True),
    Schritt("aenderungswesen_freigeben", "Änderungen freigeben",
            "Beantragte Revisionen vergleichen und freigeben oder ablehnen (Vier-Augen-Prinzip).",
            "aenderungswesen:liste", "aenderungswesen", "freigeben", hilfe="aenderungswesen"),
    Schritt("vertraege_anlegen", "Vertrag erfassen",
            "Kunden-, Lieferanten- oder sonstigen Vertrag mit Laufzeit, Kündigungsfrist und Verlängerungsautomatik "
            "anlegen, Vertragsdokument hochladen und freigeben.", "vertraege:index", "vertraege", "anlegen",
            hilfe="vertraege", kern=True),
    Schritt("vertraege_fristen", "Vertragsfristen im Blick",
            "Im Fristenkalender anstehende Kündigungs-, Verlängerungs- und Wiedervorlagetermine prüfen und "
            "erledigen.", "vertraege:kalender", "vertraege", "lesen", hilfe="vertraege"),
    Schritt("akkord_auswertung", "Akkord auswerten",
            "Leistungsgrade je Mitarbeiter ermitteln und für die Lohnabrechnung exportieren.",
            "produktion:akkord", "akkord", hilfe="akkord", kern=True),
    Schritt("vertrieb_angebot", "Angebote erstellen",
            "Angebote anlegen und nach Zusage in Aufträge übernehmen.",
            "vertrieb:angebote", "vertrieb", hilfe="vertrieb", kern=True),
    Schritt("vertrieb_auftrag", "Aufträge bis zur Rechnung",
            "Vom Auftrag über den Lieferschein zur Rechnung – die Belegkette zeigt den Stand.",
            "vertrieb:auftraege", "vertrieb", hilfe="vertrieb"),
    Schritt("fibu_journal", "Buchungsjournal",
            "Buchungen erfassen, prüfen und festschreiben (GoBD).",
            "fibu:buchungen", "fibu", hilfe="fibu", kern=True),
    Schritt("fibu_op", "Offene Posten",
            "Forderungen und Verbindlichkeiten mit Fälligkeit im Blick behalten.",
            "fibu:op_liste", "fibu", hilfe="fibu"),
    Schritt("bank_import", "Kontoauszüge importieren",
            "Kontoauszüge einlesen und Umsätze den offenen Posten zuordnen.",
            "fibu:bank", "fibu_bank", hilfe="fibu_bank", kern=True),
    Schritt("mahnwesen", "Mahnlauf",
            "Überfällige Rechnungen in Stufen mahnen.",
            "fibu:mahnwesen", "fibu_mahnwesen", hilfe="mahnwesen", kern=True),
    Schritt("sepa_lauf", "SEPA-Zahlläufe",
            "Lieferanten per Sammelüberweisung bezahlen und Lastschriften einziehen.",
            "fibu_sepa:laeufe", "fibu_sepa", hilfe="sepa", kern=True),
    Schritt("abschluss", "Perioden und Auswertungen",
            "Perioden sperren, Auswertungen erstellen und den DATEV-Export erzeugen.",
            "fibu:perioden", "fibu_abschluss", hilfe="abschluss", kern=True),
    Schritt("dms_hochladen", "Dokumente archivieren",
            "Belege hochladen oder scannen – sie werden per Volltext durchsuchbar archiviert.",
            "dms:index", "dms", hilfe="dms", kern=True),
    Schritt("postfach", "E-Mail-Versand",
            "Belege per E-Mail versenden und den Versand im Protokoll prüfen.",
            "postfach:protokoll", "postfach", hilfe="postfach", kern=True),
    Schritt("reporting_cockpit", "Berichte und Cockpit",
            "Standardberichte filtern, als Variante speichern und exportieren.",
            "reporting:cockpit", "reporting", hilfe="reporting", kern=True),
    Schritt("verwaltung_benutzer", "Benutzer anlegen",
            "Benutzer anlegen und Berechtigungsprofilen zuordnen.",
            "core:benutzer_liste", "verwaltung", "aendern", hilfe="verwaltung", kern=True),
    Schritt("verwaltung_profile", "Profile und Rechte",
            "Berechtigungsprofile prüfen und bei Bedarf eigene Profile anlegen.",
            "core:rollen_liste", "verwaltung", "aendern", hilfe="verwaltung"),
    Schritt("verwaltung_dashboards", "Standard-Dashboards je Profil",
            "Festlegen, welche Widgets neue Benutzer eines Profils auf der Startseite sehen.",
            "core:dashboard_standards", "verwaltung", "aendern", hilfe="dashboard"),
    Schritt("verwaltung_module", "Module und Firma",
            "Nicht genutzte Module abschalten und die Firmendaten für Belege pflegen.",
            "core:module", "verwaltung", "aendern", hilfe="verwaltung"),
]
SCHRITTE = {s.code: s for s in _KATALOG}
REIHENFOLGE = {s.code: i for i, s in enumerate(_KATALOG)}

ALLGEMEIN = ["allgemein_dashboard", "allgemein_hilfe", "allgemein_suche"]

# Schritte je Standardprofil (Namen wie in ``apps.core.profile.PROFILE``)
PROFIL_SCHRITTE = {
    "Administrator": ALLGEMEIN + ["verwaltung_benutzer", "verwaltung_profile", "verwaltung_dashboards",
                                  "verwaltung_module"],
    "Leitung": ALLGEMEIN + ["reporting_cockpit", "vertrieb_auftrag", "fibu_op", "produktion_fa", "anlagen_afa",
                            "projekte_planen", "workflows_freigaben", "zeiterfassung_compliance",
                            "intercompany_verrechnen", "aenderungswesen_freigeben", "vertraege_fristen"],
    "Sachbearbeiter Einkauf": ALLGEMEIN + ["stammdaten_artikel", "einkauf_bestellung", "einkauf_disposition",
                                           "wareneingang_buchen", "qualitaet_scorecard", "pruefmittel_empb",
                                           "vertraege_anlegen"],
    "Vertrieb": ALLGEMEIN + ["vertrieb_angebot", "vertrieb_auftrag", "postfach", "projekte_planen",
                             "vertraege_anlegen"],
    "Produktion": ALLGEMEIN + ["produktion_fa", "stammdaten_stueckliste", "bde_terminal", "instandhaltung_melden",
                               "aenderungswesen_antrag"],
    "Fertigungsleitung": ALLGEMEIN + ["produktion_fa", "bde_stempelungen", "akkord_auswertung",
                                      "zeiterfassung_compliance", "instandhaltung_planen", "pruefmittel_kalibrieren",
                                      "aenderungswesen_freigeben"],
    "Instandhaltung": ALLGEMEIN + ["instandhaltung_planen", "instandhaltung_melden", "lager_bestand"],
    "Gefahrgutbeauftragter": ALLGEMEIN + ["gefahrgut_pflegen", "gefahrgut_papier", "lager_bestand"],
    "Preisverantwortlicher": ALLGEMEIN + ["preise_pflegen"],
    "Qualitätsbeauftragter": ALLGEMEIN + ["pruefmittel_kalibrieren", "pruefmittel_8d", "pruefmittel_empb",
                                          "qualitaet_scorecard", "aenderungswesen_antrag"],
    "Arbeitsvorbereitung": ALLGEMEIN + ["stammdaten_stueckliste", "aenderungswesen_antrag", "produktion_fa"],
    "Vertragsverwaltung": ALLGEMEIN + ["vertraege_anlegen", "vertraege_fristen", "workflows_freigaben",
                                       "dms_hochladen"],
    "Terminal": ["bde_terminal", "instandhaltung_melden", "allgemein_hilfe"],
    "Lagerist": ALLGEMEIN + ["lager_bestand", "wareneingang_buchen", "lager_inventur", "versand_touren",
                             "gefahrgut_papier"],
    "Buchhaltung": ALLGEMEIN + ["fibu_journal", "fibu_op", "bank_import", "mahnwesen", "sepa_lauf", "abschluss",
                                "anlagen_afa", "dms_hochladen", "intercompany_verrechnen"],
    "Nur Lesen": ALLGEMEIN + ["reporting_cockpit", "dms_hochladen"],
    "Betriebsrat": ALLGEMEIN + ["zeiterfassung_compliance"],
}


def _profilnamen(user):
    """Gruppennamen des Benutzers (eine Abfrage, je Request am Benutzerobjekt zwischengespeichert)."""
    if not hasattr(user, "_erp_profilnamen"):
        user._erp_profilnamen = list(user.groups.values_list("name", flat=True))
    return user._erp_profilnamen


def schritte_fuer(user):
    """Berechtigte Schritte eines Benutzers in Katalogreihenfolge (Vereinigung aller seiner Profile)."""
    if not (user and user.is_authenticated):
        return []
    codes = set()
    for name in _profilnamen(user):
        codes.update(PROFIL_SCHRITTE.get(name, ()))
    if not codes:
        if user.is_superuser:
            codes.update(PROFIL_SCHRITTE["Administrator"])
        else:  # eigene Profile ohne Vorlage: Kern-Schritte aller Module mit Recht
            codes.update(ALLGEMEIN)
            codes.update(c for c, s in SCHRITTE.items() if s.kern)
    schritte = [SCHRITTE[c] for c in codes if c in SCHRITTE and SCHRITTE[c].erlaubt(user)]
    return sorted(schritte, key=lambda s: REIHENFOLGE[s.code])


def datensatz(user):
    """Einführungs-Zeile des Benutzers oder ``None`` (eine Abfrage, je Request zwischengespeichert)."""
    if not hasattr(user, "_erp_einfuehrung"):
        user._erp_einfuehrung = Einfuehrung.objects.filter(benutzer=user).first() if user.is_authenticated else None
    return user._erp_einfuehrung


@dataclass
class Status:
    schritte: list
    erledigt: set
    ausgeblendet: bool
    datensatz: object

    @property
    def gesamt(self):
        return len(self.schritte)

    @property
    def anzahl_erledigt(self):
        return sum(1 for s in self.schritte if s.code in self.erledigt)

    @property
    def prozent(self):
        return round(100 * self.anzahl_erledigt / self.gesamt) if self.gesamt else 100

    @property
    def vollstaendig(self):
        return self.anzahl_erledigt >= self.gesamt

    @property
    def offen(self):
        return [s for s in self.schritte if s.code not in self.erledigt]

    @property
    def naechster(self):
        offen = self.offen
        return offen[0] if offen else None

    @property
    def eintraege(self):
        return [(s, s.code in self.erledigt) for s in self.schritte]


def status(user):
    d = datensatz(user)
    return Status(schritte=schritte_fuer(user), erledigt=set(d.erledigt) if d else set(),
                  ausgeblendet=bool(d and d.ausgeblendet), datensatz=d)


def anzeigen(user):
    """Einführung auf der Startseite anbieten? (nicht übersprungen und nicht vollständig erledigt)"""
    d = datensatz(user)
    if d is not None and (d.ausgeblendet or d.abgeschlossen_am):
        return False  # ohne weitere Abfrage
    st = status(user)
    return bool(st.schritte) and not st.vollstaendig


def _holen_fuer_update(user):
    d, _ = Einfuehrung.objects.select_for_update().get_or_create(benutzer=user)
    return d


def _abschluss_pruefen(user, d):
    erledigt = set(d.erledigt)
    codes = [s.code for s in schritte_fuer(user)]
    d.abgeschlossen_am = (d.abgeschlossen_am or timezone.now()) if codes and all(c in erledigt for c in codes) else None


@transaction.atomic
def abhaken(user, code, erledigt=True):
    """Schritt als erledigt (bzw. wieder offen) markieren. Unbekannte Codes werden ignoriert."""
    if code not in SCHRITTE:
        return datensatz(user)
    d = _holen_fuer_update(user)
    liste = [c for c in d.erledigt if c != code]
    if erledigt:
        liste.append(code)
    d.erledigt = sorted(set(liste), key=lambda c: REIHENFOLGE.get(c, 999))
    _abschluss_pruefen(user, d)
    d.save()
    user._erp_einfuehrung = d
    return d


@transaction.atomic
def ausblenden(user):
    d = _holen_fuer_update(user)
    d.ausgeblendet = True
    d.save(update_fields=["ausgeblendet"])
    user._erp_einfuehrung = d
    return d


@transaction.atomic
def neu_starten(user, durch=None):
    """Fortschritt verwerfen und die Einführung erneut anzeigen (durch den Benutzer selbst oder einen Admin)."""
    d = _holen_fuer_update(user)
    d.erledigt, d.ausgeblendet, d.abgeschlossen_am = [], False, None
    d.gestartet_am = timezone.now()
    if durch is not None:
        d.zurueckgesetzt_am, d.zurueckgesetzt_von = timezone.now(), durch
    d.save()
    user._erp_einfuehrung = d
    return d


def zuruecksetzen(benutzer, admin):
    """Admin-Reset: wie ``neu_starten`` plus Vermerk und Audit-Log-Eintrag."""
    from .signals import _schreiben

    d = neu_starten(benutzer, durch=admin)
    _schreiben(d, "aendern", {"einfuehrung": ["Fortschritt", "zurückgesetzt"]})
    return d
