"""Grunddaten Lohnvorbereitung (idempotent, bestehende Daten bleiben unverändert):

* Nummernkreise „LOHNPERIODE“ (LP-) und „LOHNUEBERGABE“ (LU-), jahresbezogen.
* Gesetzliche Mindestlohn-Regelstände 2015–2027 als freigegebene Sätze mit Quelle (BMAS; zuletzt Fünfte
  Mindestlohnanpassungsverordnung – MiLoV5, BGBl. 2025 I Nr. 268). Künftige Sätze werden unter Lohnvorbereitung →
  Mindestlohn erfasst und im Vier-Augen-Prinzip freigegeben – vor Beginn des Abrechnungszeitraums.
* Standard-Lohnarten mit fachlich freigegebener Regel (Lohnartennummern als Vorschlag – mit dem Lohnbüro abstimmen):
  Nachtzuschläge sind nicht auf den Mindestlohn anrechenbar, ebenso Sonn- und Feiertagszuschläge und Prämien
  (Default, änderbar mit erneuter Regelfreigabe – Nacht nie).
* Zwei Exportprofile: „CSV Lohnbüro“ und „LODAS-ähnlich“ (Windows-1252), Berater-/Mandantennummer leer.
"""
import hashlib
import json
from datetime import date
from decimal import Decimal

from django.db import migrations
from django.utils import timezone

Q_MILOG = "MiLoG (Art. 1 Tarifautonomiestärkungsgesetz)"
Q_MILOV1 = "Mindestlohnanpassungsverordnung (MiLoV)"
Q_MILOV2 = "Zweite Mindestlohnanpassungsverordnung (MiLoV2)"
Q_MILOV3 = "Dritte Mindestlohnanpassungsverordnung (MiLoV3)"
Q_ERHOEHUNG = "Mindestlohnerhöhungsgesetz (MiLoEG)"
Q_MILOV4 = "Vierte Mindestlohnanpassungsverordnung (MiLoV4)"
Q_MILOV5 = "Fünfte Mindestlohnanpassungsverordnung (MiLoV5), BGBl. 2025 I Nr. 268"

MINDESTLOHN = [
    (date(2015, 1, 1), "8.50", Q_MILOG),
    (date(2017, 1, 1), "8.84", Q_MILOV1),
    (date(2019, 1, 1), "9.19", Q_MILOV2),
    (date(2020, 1, 1), "9.35", Q_MILOV2),
    (date(2021, 1, 1), "9.50", Q_MILOV3),
    (date(2021, 7, 1), "9.60", Q_MILOV3),
    (date(2022, 1, 1), "9.82", Q_MILOV3),
    (date(2022, 7, 1), "10.45", Q_MILOV3),
    (date(2022, 10, 1), "12.00", Q_ERHOEHUNG),
    (date(2024, 1, 1), "12.41", Q_MILOV4),
    (date(2025, 1, 1), "12.82", Q_MILOV4),
    (date(2026, 1, 1), "13.90", Q_MILOV5),
    (date(2027, 1, 1), "14.60", Q_MILOV5),
]

# (code, bezeichnung, kategorie, einheit, zuschlag %, anrechenbar, begründung, lohnartennummer)
LOHNARTEN = [
    ("STUNDEN", "Arbeitsstunden", "STUNDEN", "STD", "0", True, "", "100"),
    ("AKKORD", "Akkordmehrverdienst", "AKKORD", "EUR", "0", True,
     "Leistungsentgelt für die Normalarbeitsleistung (BAG 5 AZR 135/16)", "110"),
    ("GEHALT", "Monatsgehalt (anteilig)", "GEHALT", "EUR", "0", True, "", "200"),
    ("NACHT", "Nachtzuschlag", "NACHT", "STD", "25", False, "", "300"),
    ("SONNTAG", "Sonntagszuschlag", "SONNTAG", "STD", "50", False, "", "310"),
    ("FEIERTAG", "Feiertagszuschlag", "FEIERTAG", "STD", "125", False, "", "320"),
    ("URLAUB", "Urlaub", "URLAUB", "TAGE", "0", False, "", "400"),
    ("KRANK", "Arbeitsunfähigkeit", "KRANK", "TAGE", "0", False, "", "410"),
    ("SCHULUNG", "Schulung / Dienstreise", "SCHULUNG", "TAGE", "0", False, "", "420"),
    ("AUSGLEICH", "Freizeitausgleich", "AUSGLEICH", "TAGE", "0", False, "", "430"),
    ("SONSTIGE", "Sonstige Abwesenheit", "SONSTIGE", "TAGE", "0", False, "", "440"),
    ("PRAEMIE", "Prämie", "PRAEMIE", "EUR", "0", False, "", "500"),
]


def _pruefsumme(gueltig_ab, betrag, quelle):
    # gleiche Formel wie services.pruefsumme_mindestlohn
    daten = {"gueltig_ab": gueltig_ab.isoformat(), "betrag": f"{Decimal(betrag):.2f}", "quelle": quelle}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="LOHNPERIODE", defaults={
        "bezeichnung": "Lohnperioden", "praefix": "LP-", "jahresbezogen": True, "stellen": 5})
    Nummernkreis.objects.get_or_create(code="LOHNUEBERGABE", defaults={
        "bezeichnung": "Lohnübergaben", "praefix": "LU-", "jahresbezogen": True, "stellen": 5})

    jetzt = timezone.now()
    Mindestlohnsatz = apps.get_model("lohnvorbereitung", "Mindestlohnsatz")
    for ab, betrag, quelle in MINDESTLOHN:
        quelle = f"BMAS; {quelle}"
        if not Mindestlohnsatz.objects.filter(gueltig_ab=ab).exists():
            Mindestlohnsatz.objects.create(
                gueltig_ab=ab, betrag=Decimal(betrag), quelle=quelle, status="FREIGEGEBEN", erfasst_am=jetzt,
                freigegeben_am=jetzt, pruefsumme=_pruefsumme(ab, betrag, quelle),
                bemerkung="Gesetzlicher Mindestlohn (Grunddaten)")

    Lohnart = apps.get_model("lohnvorbereitung", "Lohnart")
    for code, bez, kat, einheit, prozent, anrechenbar, begruendung, nummer in LOHNARTEN:
        if Lohnart.objects.filter(code=code).exists():
            continue
        if kat != "PRAEMIE" and Lohnart.objects.filter(kategorie=kat, aktiv=True).exists():
            continue
        Lohnart.objects.create(code=code, bezeichnung=bez, kategorie=kat, einheit=einheit,
                               zuschlag_prozent=Decimal(prozent), anrechenbar=anrechenbar,
                               anrechenbar_begruendung=begruendung, export_schluessel=nummer,
                               regel_freigegeben_am=jetzt,
                               bemerkung="Vorschlag aus den Grunddaten – Lohnartennummer mit dem Lohnbüro abstimmen.")

    Exportprofil = apps.get_model("lohnvorbereitung", "Exportprofil")
    Exportprofil.objects.get_or_create(bezeichnung="CSV Lohnbüro", defaults={
        "format": "CSV", "trennzeichen": ";", "dezimalkomma": True, "kodierung": "utf-8-sig",
        "bemerkung": "Eine Zeile je Bewegung mit Kopfzeile."})
    Exportprofil.objects.get_or_create(bezeichnung="LODAS-ähnlich", defaults={
        "format": "LODAS", "trennzeichen": ";", "dezimalkomma": True, "kodierung": "cp1252",
        "bemerkung": "DATEV-LODAS-ähnliche ASCII-Importdatei, nicht zertifiziert – Berater-/Mandantennummer, "
                     "Lohnartennummern und Bearbeitungsschlüssel mit dem Lohnbüro abstimmen."})


class Migration(migrations.Migration):
    dependencies = [("lohnvorbereitung", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
