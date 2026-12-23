"""Integritätsprüfung nach Wiederherstellung oder Update.

Prüft: GoBD-/Schichtbuch-/Personal-/Qualifikations-/Schichtplanungs-/Lohnvorbereitungs-/KI-Protokoll-/MCP-/Sicherheitsprotokoll-/Lagerjournal-/Inventur-/Zoll-/SEPA-Sperr-/DMS-/Versandprotokoll-/Paketversand-Trigger vorhanden und aktiv, Hash-Kette der Belege (inkl.
Archiv-PDFs), der Fibu-Buchungen und des Sicherheitsprotokolls sowie die SHA-256-Siegel aller DMS-Dateiversionen. Exit-Code 1 bei Fehlern.

    python manage.py erp_pruefen [--ohne-pdf]
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

PFLICHT_TRIGGER = {
    "belege_beleg_gobd": "belege_beleg",
    "belege_position_gobd": "belege_belegposition",
    "fibu_buchung_gobd": "fibu_buchung",
    "fibu_zeile_gobd": "fibu_buchungszeile",
    "lager_bewegung_unveraenderlich": "lager_lagerbewegung",
    "fibu_sepa_lauf_gesperrt": "fibu_sepa_zahlungslauf",
    "fibu_sepa_posten_gesperrt": "fibu_sepa_zahlungslaufposten",
    "dms_dokument_gobd": "dms_dokument",
    "dms_version_gobd": "dms_dokumentversion",
    "dms_protokoll_gobd": "dms_dokumentprotokoll",
    "postfach_versand_unveraenderlich": "postfach_versand",
    "qualitaet_bewertung_unveraenderlich": "qualitaet_lieferantenbewertung",
    "qualitaet_protokoll_unveraenderlich": "qualitaet_qualitaetsprotokoll",
    "anlagen_afalauf_gobd": "anlagen_afalauf",
    "anlagen_position_unveraenderlich": "anlagen_afaposition",
    "anlagen_protokoll_unveraenderlich": "anlagen_anlagenprotokoll",
    "projekte_buchung_unveraenderlich": "projekte_projektbuchung",
    "projekte_protokoll_unveraenderlich": "projekte_projektprotokoll",
    "workflows_protokoll_unveraenderlich": "workflows_workflowprotokoll",
    "zeiterfassung_korrektur_unveraenderlich": "zeiterfassung_zeitkorrektur",
    "zeiterfassung_zugriff_unveraenderlich": "zeiterfassung_zugriff",
    "zeiterfassung_loeschlauf_unveraenderlich": "zeiterfassung_loeschlauf",
    "intercompany_verrechnung_gobd": "intercompany_icverrechnung",
    "intercompany_abstimmung_gobd": "intercompany_icabstimmung",
    "intercompany_protokoll_unveraenderlich": "intercompany_icprotokoll",
    "druck_protokoll_unveraenderlich": "druck_druckprotokoll",
    "etiketten_version_unveraenderlich": "etiketten_vorlagenversion",
    "etiketten_druck_unveraenderlich": "etiketten_etikettendruck",
    "rma_protokoll_unveraenderlich": "rma_rueckgabeprotokoll",
    "lager_inventurprotokoll_unveraenderlich": "lager_inventurprotokoll",
    "lager_inventur_festgeschrieben": "lager_inventur",
    "lager_inventurposition_festgeschrieben": "lager_inventurposition",
    "zoll_kalkulation_unveraenderlich": "zoll_einfuhrkalkulation",
    "zoll_kalkpos_unveraenderlich": "zoll_einfuhrkalkulationsposition",
    "zoll_zollsatz_historie": "zoll_zollsatz",
    "intrastat_meldung_gobd": "intrastat_intrastatmeldung",
    "intrastat_position_gobd": "intrastat_intrastatposition",
    "intrastat_quelle_gobd": "intrastat_intrastatquelle",
    "paketversand_protokoll_unveraenderlich": "paketversand_versandprotokoll",
    "paketversand_ereignis_unveraenderlich": "paketversand_trackingereignis",
    "paketversand_packstueck_unveraenderlich": "paketversand_packstueck",
    "paketversand_sendung_gobd": "paketversand_sendung",
    "ustva_meldung_gobd": "ustva_ustmeldung",
    "ustva_zeile_gobd": "ustva_ustmeldezeile",
    "ustva_protokoll_unveraenderlich": "ustva_ustprotokoll",
    "ih_auftrag_gobd": "instandhaltung_wartungsauftrag",
    "ih_entnahme_unveraenderlich": "instandhaltung_ersatzteilentnahme",
    "ih_zaehlerstand_unveraenderlich": "instandhaltung_zaehlerstand",
    "ih_protokoll_unveraenderlich": "instandhaltung_ihprotokoll",
    "pm_kalibrierung_unveraenderlich": "pruefmittel_kalibrierung",
    "pm_achtd_gobd": "pruefmittel_achtdreport",
    "pm_empb_gobd": "pruefmittel_erstmusterbericht",
    "pm_merkmal_gobd": "pruefmittel_empbmerkmal",
    "pm_protokoll_unveraenderlich": "pruefmittel_pmprotokoll",
    "eco_stueckliste_gobd": "stammdaten_stueckliste",
    "eco_arbeitsplan_gobd": "stammdaten_arbeitsplan",
    "eco_stklpos_gobd": "stammdaten_stuecklistenposition",
    "eco_arbeitsgang_gobd": "stammdaten_arbeitsgang",
    "eco_antrag_gobd": "aenderungswesen_aenderungsantrag",
    "eco_protokoll_unveraenderlich": "aenderungswesen_aenderungsprotokoll",
    "gg_sdb_unveraenderlich": "gefahrgut_sicherheitsdatenblatt",
    "gg_papier_gobd": "gefahrgut_befoerderungspapier",
    "gg_protokoll_unveraenderlich": "gefahrgut_ggprotokoll",
    "preise_protokoll_unveraenderlich": "preise_preisprotokoll",
    "portal_protokoll_unveraenderlich": "portale_portalprotokoll",
    "portal_lb_gobd": "portale_lieferantenbestaetigung",
    "portal_benutzer_kein_loeschen": "portale_portalbenutzer",
    "vt_vertrag_gobd": "vertraege_vertrag",
    "vt_version_gobd": "vertraege_vertragversion",
    "vt_protokoll_unveraenderlich": "vertraege_vertragprotokoll",
    "core_sicherheitsprotokoll_unveraenderlich": "core_sicherheitsprotokoll",
    "kalkulation_bab_gobd": "kalkulation_babperiode",
    "kalkulation_babzeile_gobd": "kalkulation_babkostenzeile",
    "kalkulation_kalkulation_gobd": "kalkulation_kalkulation",
    "schichtbuch_version_gobd": "schichtbuch_eintragversion",
    "schichtbuch_eintrag_gobd": "schichtbuch_eintrag",
    "schichtbuch_verlauf_unveraenderlich": "schichtbuch_verlauf",
    "schichtbuch_lesebestaetigung_unveraenderlich": "schichtbuch_lesebestaetigung",
    "schichtbuch_uebernahme_unveraenderlich": "schichtbuch_uebergabebestaetigung",
    "schichtbuch_uebergabe_gobd": "schichtbuch_uebergabe",
    "schichtbuch_punkt_gobd": "schichtbuch_uebergabepunkt",
    "ki_protokoll_unveraenderlich": "ki_kiprotokoll",
    "assistent_anfrage_unveraenderlich": "assistent_assistentanfrage",
    # P6 C1: Personalstammdaten und Vertragsverläufe
    "personal_vertragsstand_gobd": "personal_vertragsstand",
    "personal_protokoll_unveraenderlich": "personal_personalprotokoll",
    "personal_unterlage_gobd": "personal_personalunterlage",
    # P6 C2: Qualifikationsnachweise, Schulungen/Unterweisungen und Qualifikationsprotokoll
    "qualifikationen_nachweis_gobd": "qualifikationen_nachweis",
    "qualifikationen_schulung_gobd": "qualifikationen_schulung",
    "qualifikationen_teilnahme_gobd": "qualifikationen_teilnahme",
    "qualifikationen_protokoll_unveraenderlich": "qualifikationen_qualifikationsprotokoll",
    # P6 C3: freigegebene Schichtpläne, ihre Einsätze und das Schichtplanprotokoll
    "schichtplanung_plan_gobd": "schichtplanung_plan",
    "schichtplanung_einsatz_gobd": "schichtplanung_einsatz",
    "schichtplanung_protokoll_unveraenderlich": "schichtplanung_schichtplanprotokoll",
    # P6 C4: Mindestlohn-Regelstände, freigegebene Lohnperioden mit Positionen/Ergebnissen, Übergaben, Lohnprotokoll
    "lohnvorbereitung_mindestlohn_gobd": "lohnvorbereitung_mindestlohnsatz",
    "lohnvorbereitung_lohnperiode_gobd": "lohnvorbereitung_lohnperiode",
    "lohnvorbereitung_lohnposition_gobd": "lohnvorbereitung_lohnposition",
    "lohnvorbereitung_personenergebnis_gobd": "lohnvorbereitung_personenergebnis",
    "lohnvorbereitung_uebergabe_unveraenderlich": "lohnvorbereitung_uebergabe",
    "lohnvorbereitung_protokoll_unveraenderlich": "lohnvorbereitung_lohnprotokoll",
    # P6 B3: MCP-Protokoll unveränderlich, MCP-Zugänge nie löschbar und nach Widerruf unveränderlich
    "mcp_protokoll_unveraenderlich": "mcp_mcpprotokoll",
    "mcp_zugang_widerruf_endgueltig": "mcp_mcpzugang",
    # P6 A5: Materialbereitstellung – quittierte/stornierte Listen und Positionen fest, Journal unveränderlich
    "mb_liste_gobd": "materialbereitstellung_bereitstellliste",
    "mb_position_gobd": "materialbereitstellung_bereitstellposition",
    "mb_buchung_unveraenderlich": "materialbereitstellung_bereitstellbuchung",
    # P6 D1: Ausschussanalyse – Befunde nie löschbar, abgeschlossen fest; Protokoll unveränderlich; Fehlerart-Code fest
    "ausschuss_befund_schutz": "ausschuss_befund",
    "ausschuss_protokoll_unveraenderlich": "ausschuss_befundprotokoll",
    "ausschuss_fehlerart_schutz": "ausschuss_fehlerart",
    # P6 D2: Werkzeugverwaltung – Werkzeuge nie löschbar, Nummer fest; Reservierungen ohne Überschneidung,
    # abgeschlossen fest; Werkzeugprotokoll unveränderlich
    "wz_werkzeug_schutz": "werkzeuge_werkzeug",
    "wz_reservierung_schutz": "werkzeuge_reservierung",
    "wz_protokoll_unveraenderlich": "werkzeuge_werkzeugprotokoll",
    # P6 D3: Benachrichtigungszentrale – Protokoll unveränderlich; Empfänger, Vorgang und erste Meldung fest
    "bn_protokoll_unveraenderlich": "benachrichtigungen_protokoll",
    "bn_benachrichtigung_schutz": "benachrichtigungen_benachrichtigung",
    # P6 D4: Datenqualitäts-Cockpit – Protokoll und Prüfläufe unveränderlich; Regel, Schlüssel und erste
    # Feststellung eines Befunds fest, Befunde nicht löschbar
    "dq_protokoll_unveraenderlich": "datenqualitaet_protokoll",
    "dq_lauf_unveraenderlich": "datenqualitaet_lauf",
    "dq_befund_schutz": "datenqualitaet_befund",
    # P6 D5: Szenarioplanung – Protokoll und Simulationsläufe unveränderlich; Nummer fest, Szenarien nicht löschbar,
    # abgeschlossene Szenarien unveränderlich; Annahmen nur im Entwurf änderbar
    "sz_protokoll_unveraenderlich": "szenarioplanung_protokoll",
    "sz_lauf_unveraenderlich": "szenarioplanung_lauf",
    "sz_szenario_schutz": "szenarioplanung_szenario",
    "sz_annahme_schutz": "szenarioplanung_annahme",
    # P6 D6: Energie & Medien – Protokoll unveränderlich; Erfassungen nicht löschbar, Werte unveränderlich (nur Storno);
    # Code und Einheit eines Mediums nach der ersten Erfassung fest
    "en_protokoll_unveraenderlich": "energie_protokoll",
    "en_erfassung_schutz": "energie_erfassung",
    "en_medium_schutz": "energie_medium",
    # P6 B4: KI-Entwürfe & Aktionen – Aktionsprotokoll unveränderlich; Vorschläge nicht löschbar, Inhalt ab der
    # Einreichung eingefroren, abgeschlossene Vorschläge unveränderlich
    "kia_protokoll_unveraenderlich": "ki_aktionen_kiaktionsprotokoll",
    "kia_vorschlag_schutz": "ki_aktionen_kivorschlag",
}


class Command(BaseCommand):
    help = "Prüft GoBD-Trigger und Hash-Ketten (Belege, Fibu) – z. B. nach einer Wiederherstellung."

    def add_arguments(self, parser):
        parser.add_argument("--ohne-pdf", action="store_true",
                            help="Archiv-PDFs und DMS-Dateien nicht prüfen (z. B. Datenbank ohne zugehörige Media-Dateien)")

    def handle(self, *args, **opt):
        from apps.belege import services as belege
        from apps.belege.models import Beleg
        from apps.fibu import services as fibu

        fehler = []
        with connection.cursor() as cur:
            cur.execute("""SELECT t.tgname, c.relname, t.tgenabled FROM pg_trigger t
                           JOIN pg_class c ON c.oid = t.tgrelid WHERE NOT t.tgisinternal""")
            vorhanden = {name: (tabelle, aktiv) for name, tabelle, aktiv in cur.fetchall()}
            cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
            tabellen = cur.fetchone()[0]
        for name in PFLICHT_TRIGGER:
            if name not in vorhanden:
                fehler.append(f"Trigger {name} fehlt.")
            elif vorhanden[name][1] == "D":
                fehler.append(f"Trigger {name} ist deaktiviert.")
        self.stdout.write(f"Tabellen: {tabellen}, Belege: {Beleg.objects.count()}, "
                          f"Trigger: {sum(1 for n in PFLICHT_TRIGGER if n in vorhanden)}/{len(PFLICHT_TRIGGER)}")

        if opt["ohne_pdf"]:
            # PDF-Prüfung überspringen: Belege ohne Dateizugriff prüfen
            anzahl_b, fb = 0, []
            vorher = ""
            for b in Beleg.objects.exclude(ketten_index=None).order_by("ketten_index").prefetch_related("positionen"):
                anzahl_b += 1
                if b.vorgaenger_pruefsumme != vorher:
                    fb.append(f"{b}: Verkettung unterbrochen.")
                if belege.pruefsumme_berechnen(b) != b.pruefsumme:
                    fb.append(f"{b}: Prüfsumme abweichend.")
                vorher = b.pruefsumme
        else:
            anzahl_b, fb = belege.kette_pruefen()
        anzahl_f, ff = fibu.kette_pruefen()
        from apps.zeiterfassung.services import kette_pruefen as zeit_kette

        anzahl_z, fz = zeit_kette()
        from apps.core.sicherheit import kette_pruefen as sicherheit_kette

        anzahl_s, fs = sicherheit_kette()
        from apps.schichtbuch.services import integritaet_pruefen as schichtbuch_pruefen

        anzahl_sb, fsb = schichtbuch_pruefen()
        from apps.personal.services import integritaet_pruefen as personal_pruefen

        anzahl_p, fp = personal_pruefen()
        from apps.qualifikationen.services import integritaet_pruefen as qualifikationen_pruefen

        anzahl_q, fq = qualifikationen_pruefen()
        from apps.schichtplanung.services import integritaet_pruefen as schichtplanung_pruefen

        anzahl_sp, fsp = schichtplanung_pruefen()
        from apps.lohnvorbereitung.services import integritaet_pruefen as lohn_pruefen

        anzahl_lv, flv = lohn_pruefen(mit_dateien=not opt["ohne_pdf"])
        from apps.materialbereitstellung.services import integritaet_pruefen as bereitstellung_pruefen

        anzahl_mb, fmb = bereitstellung_pruefen()
        from apps.ki_aktionen.dienste import integritaet_pruefen as ki_aktionen_pruefen
        from apps.ki_aktionen.models import KiAktionsProtokoll

        anzahl_kia, fkia = KiAktionsProtokoll.objects.count(), ki_aktionen_pruefen()
        fehler += fb + ff + fz + fs + fsb + fp + fq + fsp + flv + fmb + [f"KI-Aktionsprotokoll: {b}" for b in fkia]
        if not opt["ohne_pdf"]:
            from apps.dms.services import integritaet_pruefen

            anzahl_d, fd = integritaet_pruefen()
            fehler += fd
            self.stdout.write(f"DMS-Dateien (SHA-256): {anzahl_d} geprüft, {len(fd)} Fehler")
        self.stdout.write(f"Hash-Kette Belege: {anzahl_b} geprüft, {len(fb)} Fehler")
        self.stdout.write(f"Hash-Kette Fibu-Buchungen: {anzahl_f} geprüft, {len(ff)} Fehler")
        self.stdout.write(f"Hash-Kette Korrekturprotokoll Zeiterfassung: {anzahl_z} geprüft, {len(fz)} Fehler")
        self.stdout.write(f"Hash-Kette Sicherheitsprotokoll: {anzahl_s} geprüft, {len(fs)} Fehler")
        self.stdout.write(f"Prüfsummen Schichtübergabebuch: {anzahl_sb} geprüft, {len(fsb)} Fehler")
        self.stdout.write(f"Prüfsummen/Hash-Kette Personal: {anzahl_p} geprüft, {len(fp)} Fehler")
        self.stdout.write(f"Prüfsummen/Hash-Kette Qualifikationen: {anzahl_q} geprüft, {len(fq)} Fehler")
        self.stdout.write(f"Prüfsummen/Hash-Kette Schichtplanung: {anzahl_sp} geprüft, {len(fsp)} Fehler")
        self.stdout.write(f"Prüfsummen/Hash-Kette/Exportdateien Lohnvorbereitung: {anzahl_lv} geprüft, {len(flv)} Fehler")
        self.stdout.write(f"Prüfsummen/Lagerabgleich Materialbereitstellung: {anzahl_mb} geprüft, {len(fmb)} Fehler")
        self.stdout.write(f"Hash-Kette KI-Aktionsprotokoll: {anzahl_kia} geprüft, {len(fkia)} Fehler")
        if fehler:
            for f in fehler[:50]:
                self.stderr.write(f"  FEHLER: {f}")
            raise CommandError(f"Integritätsprüfung fehlgeschlagen ({len(fehler)} Fehler).")
        self.stdout.write(self.style.SUCCESS("Integritätsprüfung bestanden."))
