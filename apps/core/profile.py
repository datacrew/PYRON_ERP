"""Vordefinierte Berechtigungsprofile (Django-Gruppen) und ihre Standardrechte je Modul.

Anlage idempotent über ``profile_anlegen()`` (aufgerufen von ``erp_grunddaten`` und ``erp_profile``):
* Fehlende Profile werden mit allen Standardrechten angelegt.
* Bestehende Profile erhalten Standardrechte nur für Module, die für sie noch nie konfiguriert wurden
  (``GruppenProfil.bekannte_module``) – vom Administrator angepasste Rechte bleiben unangetastet.
* ``zuruecksetzen=True`` setzt die Rechte der Standardprofile vollständig auf die Vorgabe zurück
  (Mitglieder bleiben erhalten).
"""
from django.db import transaction

from .models import AKTION_CODES, GruppenProfil, Modul, Rolle
from .rechte import modulrechte_setzen, modulrechte_von, permissions_sicherstellen

L, A, AE, F, D = AKTION_CODES  # lesen, anlegen, aendern, freigeben, loeschen
ALLE = AKTION_CODES

# Sonderschlüssel: "*" = alle Module, "*-verwaltung" = alle außer Verwaltung und Lohndaten (akkord)
PROFILE = {
    "Administrator": ("Vollzugriff auf alle Module inkl. Verwaltung von Benutzern, Gruppen und Rechten",
                      {"*": ALLE}),
    "Leitung": ("Geschäfts-/Bereichsleitung: liest alle Module inkl. Lohndaten, gibt Belege, Bestellungen, "
                "Zahlläufe und Fertigungsaufträge frei, voller Zugriff auf Berichte",
                {"*": [L], "reporting": ALLE, "belege": [L, F], "einkauf": [L, F], "vertrieb": [L, F],
                 "produktion": [L, F], "fibu_sepa": [L, F], "dms": [L, F], "verwaltung": [L]}),
    "Sachbearbeiter Einkauf": ("Einkauf, Lieferanten- und Artikelpflege, Bestellungen",
                               {"stammdaten": [L, A, AE], "einkauf": ALLE, "wareneingang": [L, A], "lager": [L],
                                "belege": [L, A, AE, F], "reporting": [L], "dms": [L, A], "postfach": [L, A]}),
    "Vertrieb": ("Kundenbetreuung, Angebote, Aufträge, Rechnungen",
                 {"stammdaten": [L, A, AE], "vertrieb": ALLE, "belege": [L, A, AE, F, D], "versand": [L],
                  "edi": ALLE, "shopapi": [L, A, AE], "lager": [L], "produktion": [L, A], "reporting": [L],
                  "dms": [L], "postfach": [L, A]}),
    "Produktion": ("Fertigungsaufträge, Rückmeldungen, Stücklisten, Arbeitspläne, Stempel-Terminal",
                   {"stammdaten": [L, A, AE], "produktion": ALLE, "bde": [L, A], "wareneingang": [L],
                    "lager": [L, A]}),
    "Fertigungsleitung": ("Meister/Fertigungsleitung: Produktion, Stempelkorrektur und Akkordauswertung",
                          {"stammdaten": [L, A, AE], "produktion": ALLE, "bde": ALLE, "akkord": ALLE,
                           "lager": [L, A], "wareneingang": [L], "einkauf": [L], "reporting": [L]}),
    "Terminal": ("Nur Stempel-Terminal (Kiosk-Benutzer an der Fertigungsstation)", {"bde": [L, A]}),
    "Lagerist": ("Lagerbestand, Wareneingang inkl. Qualitätsprüfung und Versand",
                 {"stammdaten": [L], "lager": ALLE, "wareneingang": ALLE, "versand": ALLE, "einkauf": [L],
                  "belege": [L], "vertrieb": [L], "reporting": [L], "dms": [L, A]}),
    "Buchhaltung": ("Finanzbuchhaltung, Belegprüfung und Festschreibung",
                    {"stammdaten": [L, AE], "fibu": ALLE, "fibu_bank": ALLE, "fibu_mahnwesen": ALLE,
                     "fibu_sepa": ALLE, "fibu_abschluss": ALLE, "belege": [L, F], "reporting": [L], "lager": [L],
                     "einkauf": [L], "wareneingang": [L], "produktion": [L], "akkord": [L], "dms": ALLE,
                     "postfach": [L, A, AE]}),
    "Nur Lesen": ("Lesezugriff auf alle Fachmodule (ohne Verwaltung und Lohndaten)", {"*-verwaltung": [L]}),
}


def standardrechte(name, modul_codes):
    """Löst die Sonderschlüssel eines Profils gegen die vorhandenen Module auf → {modul: [aktionen]}."""
    vorgabe = PROFILE[name][1]
    rechte = {}
    if "*" in vorgabe:
        rechte = {code: list(vorgabe["*"]) for code in modul_codes}
    elif "*-verwaltung" in vorgabe:
        rechte = {code: list(vorgabe["*-verwaltung"]) for code in modul_codes if code not in ("verwaltung", "akkord")}
    rechte.update({code: list(akt) for code, akt in vorgabe.items() if not code.startswith("*")})
    return {code: akt for code, akt in rechte.items() if code in modul_codes}


@transaction.atomic
def profile_anlegen(zuruecksetzen=False):
    """Legt die Standardprofile an bzw. ergänzt sie. Liefert (neu, ergänzt) als Zähler."""
    module = list(Modul.objects.all())
    permissions_sicherstellen(module)
    codes = [m.code for m in module]
    neu = ergaenzt = 0
    for name, (beschreibung, _) in PROFILE.items():
        gruppe, angelegt = Rolle.objects.get_or_create(name=name)
        profil, _ = GruppenProfil.objects.get_or_create(gruppe=gruppe, defaults={"beschreibung": beschreibung})
        vorgabe = standardrechte(name, codes)
        if angelegt or zuruecksetzen:
            modulrechte_setzen(gruppe, vorgabe)
            profil.bekannte_module = sorted(codes)
            neu += angelegt
            ergaenzt += not angelegt
        else:
            fehlend = [c for c in codes if c not in set(profil.bekannte_module)]
            if fehlend:
                aktuell = modulrechte_von(gruppe)
                for c in fehlend:
                    if c in vorgabe:
                        aktuell[c] = set(aktuell.get(c, set())) | set(vorgabe[c])
                modulrechte_setzen(gruppe, aktuell)
                profil.bekannte_module = sorted(set(profil.bekannte_module) | set(fehlend))
                ergaenzt += 1
        profil.standard = True
        profil.beschreibung = profil.beschreibung or beschreibung
        profil.save()
    return neu, ergaenzt
