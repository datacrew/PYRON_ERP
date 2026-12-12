from django import forms
from django.urls import path

from apps.core.generic import crud_urls

from . import views
from .models import (
    Adresse, Ansprechpartner, Arbeitsgang, Arbeitsplan, Arbeitsplatz, Artikel, Einheit, Geschaeftspartner, Konto,
    Steuersatz, Stueckliste, StuecklistenPosition, Zahlungsbedingung,
)

app_name = "stammdaten"
M = "stammdaten"
TEXT2 = {"beschreibung": forms.Textarea(attrs={"rows": 3})}

# Feldhilfen (Feature 16) – nur im Formular, daher ohne Migration
HILFE_ARTIKEL = {
    "artikelnummer": "Eindeutige Nummer; wird in allen Belegen und in der Suche verwendet.",
    "art": "Steuert die Verwendung, z. B. können nur Fertigartikel, Halbzeuge und Werkzeuge gefertigt werden.",
    "einheit": "Lager- und Belegeinheit, z. B. Stück oder kg.",
    "steuersatz": "Wird in Belegpositionen vorgeschlagen.",
    "einkaufspreis": "Netto je Einheit; Vorschlag in Bestellungen und Bewertungsbasis.",
    "verkaufspreis": "Netto-Listenpreis je Einheit; Kundenpreise haben Vorrang.",
    "chargenpflicht": "Jede Lagerbewegung erfordert dann eine Chargennummer (Rückverfolgbarkeit).",
    "seriennummernpflicht": "Jede Einheit bekommt eine eigene Seriennummer (Bestand je Nummer höchstens 1); "
                            "schließt die Chargenpflicht ein.",
    "mhd_pflicht": "Beim Wareneingang muss für neue Chargen ein Mindesthaltbarkeits-/Verfalldatum erfasst werden; schließt die Chargenpflicht ein.",
    "mindestrestlaufzeit_tage": "Bei der Auslieferung werden nur Chargen vorgeschlagen, deren MHD noch mindestens "
                                "so viele Tage entfernt ist (0 = nur abgelaufene ausschließen).",
    "ean": "EAN/GTIN für Scanner und EDI.",
    "zolltarifnummer": "Warennummer: 8-stellig (KN, Intrastat/Ausfuhr) oder 10-stellig (TARIC, Einfuhr); Leerzeichen "
                       "werden entfernt. Grundlage für Zollsätze und Einfuhrkalkulation.",
    "gewicht_kg": "Gewicht inklusive Verpackung je Einheit (Versand).",
    "nettogewicht_kg": "Eigenmasse ohne Verpackung je Einheit (Zoll, Intrastat).",
    "ursprungsland": "Nichtpräferenzieller Ursprung, ISO-Code (z. B. CN). Bestimmt den Zollsatz.",
    "praeferenzberechtigt": "Nur ankreuzen, wenn ein gültiger Ursprungsnachweis vorliegt – dann gilt der Präferenzsatz.",
    "aktiv": "Inaktive Artikel können nicht mehr in neuen Belegen gewählt werden.",
}
HILFE_PARTNER = {
    "ist_kunde": "Kann in Angeboten, Aufträgen und Rechnungen verwendet werden.",
    "ist_lieferant": "Kann in Bestellungen und Eingangsrechnungen verwendet werden.",
    "ust_id": "USt-IdNr. – Pflicht für steuerfreie innergemeinschaftliche Lieferungen.",
    "leitweg_id": "Nur für öffentliche Auftraggeber (XRechnung).",
    "email_rechnung": "Empfänger für den Rechnungsversand; leer = allgemeine E-Mail-Adresse.",
    "zahlungsbedingung": "Vorschlag für alle neuen Belege dieses Partners.",
    "gln": "Globale Lokationsnummer – für EDI erforderlich.",
    "aktiv": "Inaktive Partner können nicht mehr in neuen Belegen gewählt werden.",
}

urlpatterns = [
    path("", views.index, name="index"),
    path("stueckliste/<int:pk>/aufloesung/", views.stueckliste_aufloesung, name="stueckliste_aufloesung"),
]

urlpatterns += crud_urls(
    "artikel", Artikel, M,
    felder=["artikelnummer", "bezeichnung", "art", "einheit", "steuersatz", "einkaufspreis", "verkaufspreis",
            "chargenpflicht", "seriennummernpflicht", "mhd_pflicht", "mindestrestlaufzeit_tage", "gewicht_kg", "nettogewicht_kg", "ean", "zolltarifnummer", "ursprungsland",
            "praeferenzberechtigt", "aktiv", "beschreibung"],
    spalten=[("Artikelnr.", "artikelnummer"), ("Bezeichnung", "bezeichnung"), ("Art", "art"),
             ("Einheit", "einheit"), ("VK netto", "verkaufspreis"), ("Charge", "chargenpflicht"), ("Aktiv", "aktiv")],
    suchfelder=["artikelnummer", "bezeichnung", "ean"], widgets=TEXT2, feldhilfen=HILFE_ARTIKEL,
    queryset=Artikel.objects.select_related("einheit"),
    zusatz_template="stammdaten/_katalog_link_artikel.html",
)
urlpatterns += crud_urls(
    "partner", Geschaeftspartner, M,
    felder=["nummer", "name", "name2", "ist_kunde", "ist_lieferant", "ust_id", "steuernummer", "leitweg_id",
            "email", "email_rechnung", "telefon", "zahlungsbedingung", "debitorenkonto", "kreditorenkonto",
            "gln", "iban", "bic", "aktiv"],
    spalten=[("Nr.", "nummer"), ("Name", "name"), ("Rolle", "rollen_text"), ("USt-IdNr.", "ust_id"),
             ("Ort", "rechnungsadresse.ort"), ("Aktiv", "aktiv")],
    suchfelder=["nummer", "name", "name2", "ust_id"], feldhilfen=HILFE_PARTNER,
    inlines=[("Adressen", Adresse, ["typ", "zusatz", "strasse", "plz", "ort", "land"]),
             ("Ansprechpartner", Ansprechpartner, ["anrede", "vorname", "nachname", "funktion", "email", "telefon"])],
    queryset=Geschaeftspartner.objects.prefetch_related("adressen"),
    zusatz_template="stammdaten/_katalog_link_partner.html",
)
urlpatterns += crud_urls(
    "stueckliste", Stueckliste, M,
    felder=["artikel", "version", "bezeichnung", "basismenge", "aktiv"],
    spalten=[("Erzeugnis", "artikel"), ("Version", "version"), ("Bezeichnung", "bezeichnung"),
             ("Revisionsstatus", "status"), ("Gültig ab", "gueltig_ab"), ("Aktiv", "aktiv")],
    suchfelder=["artikel__artikelnummer", "artikel__bezeichnung", "bezeichnung"],
    inlines=[("Komponenten", StuecklistenPosition, ["position", "komponente", "menge", "bemerkung"])],
    queryset=Stueckliste.objects.select_related("artikel"),
    zusatz_template="stammdaten/_stueckliste_link.html",
)
urlpatterns += crud_urls(
    "arbeitsplan", Arbeitsplan, M,
    felder=["artikel", "version", "bezeichnung", "aktiv"],
    spalten=[("Erzeugnis", "artikel"), ("Version", "version"), ("Bezeichnung", "bezeichnung"),
             ("Revisionsstatus", "status"), ("Gültig ab", "gueltig_ab"), ("Aktiv", "aktiv")],
    suchfelder=["artikel__artikelnummer", "bezeichnung"],
    inlines=[("Arbeitsgänge", Arbeitsgang,
              ["position", "bezeichnung", "arbeitsplatz", "ruestzeit_min", "stueckzeit_min", "lohngruppe",
               "lohnart"])],
    queryset=Arbeitsplan.objects.select_related("artikel"),
    zusatz_template="stammdaten/_arbeitsplan_link.html",
)
urlpatterns += crud_urls(
    "arbeitsplatz", Arbeitsplatz, M,
    felder=["code", "bezeichnung", "art", "kostenstelle", "stundensatz", "schichtmodell", "anzahl", "effizienz",
            "kapazitaet_begrenzt", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Art", "art"),
             ("Kostenstelle", "kostenstelle"), ("€/h", "stundensatz"), ("Schichtmodell", "schichtmodell"),
             ("Anzahl", "anzahl"), ("Effizienz %", "effizienz"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung", "kostenstelle"],
    queryset=Arbeitsplatz.objects.select_related("schichtmodell"),
    feldhilfen={
        "art": "Maschine/Anlage, Handarbeitsplatz oder Personalgruppe (z. B. „Montage-Team“) – alle sind planbare "
               "Ressourcen der Kapazitätsplanung.",
        "schichtmodell": "Arbeitszeit je Wochentag; leer = Standard-Schichtmodell (Produktion → Kapazität → "
                         "Schichtmodelle).",
        "anzahl": "Gleichartige Maschinen bzw. Personen; die Tageskapazität wird damit multipliziert.",
        "effizienz": "Nutzbarer Anteil der Schichtzeit in % (Störungen, Nebenzeiten). 100 = volle Schichtzeit.",
        "kapazitaet_begrenzt": "Ein: Terminierung plant nur in freie Kapazität. Aus: Belastung wird ohne Rücksicht "
                               "auf Überlast eingeplant (z. B. Fremdvergabe).",
    },
)
urlpatterns += crud_urls(
    "konto", Konto, M, felder=["kontenrahmen", "nummer", "bezeichnung", "kontoart", "aktiv"],
    spalten=[("Rahmen", "kontenrahmen"), ("Konto", "nummer"), ("Bezeichnung", "bezeichnung"),
             ("Kontoart", "kontoart"), ("Aktiv", "aktiv")],
    suchfelder=["nummer", "bezeichnung", "kontenrahmen"],
)
urlpatterns += crud_urls(
    "steuersatz", Steuersatz, M, felder=["code", "bezeichnung", "satz", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Satz %", "satz"), ("Aktiv", "aktiv")],
)
urlpatterns += crud_urls(
    "einheit", Einheit, M, felder=["code", "bezeichnung"],
    spalten=[("Kürzel", "code"), ("Bezeichnung", "bezeichnung")],
)
urlpatterns += crud_urls(
    "zahlungsbedingung", Zahlungsbedingung, M,
    felder=["code", "bezeichnung", "tage_netto", "skonto_tage", "skonto_prozent"],
    spalten=[("Code", "code"), ("Text", "bezeichnung"), ("Netto Tage", "tage_netto"),
             ("Skonto Tage", "skonto_tage"), ("Skonto %", "skonto_prozent")],
)
