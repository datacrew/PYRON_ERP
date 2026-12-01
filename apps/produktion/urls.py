from django.urls import path

from apps.core.generic import crud_urls
from apps.stammdaten.models import Mitarbeiter, Schichtmodell

from . import views, views_kapazitaet as vk
from .models import Ausfallzeit, Betriebskalender

app_name = "produktion"

urlpatterns = [
    path("", views.index, name="index"),
    path("auftraege/", views.liste, name="liste"),
    path("auftraege/neu/", views.neu, name="neu"),
    path("auftraege/<int:pk>/", views.detail, name="detail"),
    path("auftraege/<int:pk>/loeschen/", views.loeschen, name="loeschen"),
    path("auftraege/<int:pk>/laufkarte/", views.laufkarte, name="laufkarte"),
    path("auftraege/<int:pk>/entnahme/", views.entnahme, name="entnahme"),
    path("auftraege/<int:pk>/fertigmelden/", views.fertigmelden, name="fertigmelden"),
    path("auftraege/<int:pk>/nachkalkulation/", views.nachkalkulation, name="nachkalkulation"),
    path("auftraege/<int:pk>/<str:was>/", views.aktion, name="aktion"),
    path("rueckmeldungen/", views.rueckmeldungen, name="rueckmeldungen"),
    path("terminal/", views.terminal, name="terminal"),
    path("stempelungen/", views.stempelungen, name="stempelungen"),
    path("stempelungen/nachtrag/", views.stempel_nachtrag, name="stempel_nachtrag"),
    path("stempelungen/<int:pk>/korrektur/", views.stempel_korrektur, name="stempel_korrektur"),
    path("akkord/", views.akkord, name="akkord"),
    path("akkord/pdf/", views.akkord_pdf_view, name="akkord_pdf"),
    path("akkord/csv/", views.akkord_csv_view, name="akkord_csv"),
    # Kapazitäts- und Ressourcenplanung (Feature 8)
    path("kapazitaet/", vk.uebersicht, name="kapazitaet"),
    path("kapazitaet/neuplanung/", vk.neuplanung, name="neuplanung"),
    path("kapazitaet/plantafel/", vk.plantafel, name="plantafel"),
    path("kapazitaet/arbeitsgang/<int:pk>/umplanen/", vk.umplanen, name="umplanen"),
    path("kapazitaet/auftrag/<int:pk>/terminieren/", vk.auftrag_terminieren, name="terminieren"),
    path("kapazitaet/kalender/", vk.betriebskalender, name="betriebskalender"),
    path("kapazitaet/feiertage/", vk.feiertage_uebernehmen, name="feiertage_uebernehmen"),
]

# Personal- und Lohndaten: nur mit Recht „akkord“ (Lohnauswertung)
urlpatterns += crud_urls(
    "mitarbeiter", Mitarbeiter, "akkord",
    felder=["personalnummer", "ausweisnummer", "vorname", "nachname", "lohngruppe", "stundenlohn",
            "akkordrichtsatz", "benutzer", "aktiv"],
    spalten=[("Personalnr.", "personalnummer"), ("Name", "name"), ("Ausweis", "ausweisnummer"),
             ("Lohngruppe", "lohngruppe"), ("Grundlohn €/h", "stundenlohn"), ("Richtsatz €/h", "akkordrichtsatz"),
             ("Aktiv", "aktiv")],
    suchfelder=["personalnummer", "vorname", "nachname", "ausweisnummer"],
    titel="Mitarbeiter", titel_plural="Mitarbeiter",
)

# Kapazitätsplanung: Schichtmodelle, Betriebskalender, Ausfallzeiten (Modul „produktion“)
urlpatterns += crud_urls(
    "schichtmodell", Schichtmodell, "produktion",
    felder=["code", "bezeichnung", "beginn", "mo", "di", "mi", "do", "fr", "sa", "so", "standard"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Beginn", "beginn"), ("Mo", "mo"), ("Di", "di"),
             ("Mi", "mi"), ("Do", "do"), ("Fr", "fr"), ("Sa", "sa"), ("So", "so"), ("Wochenstunden", "wochenstunden"),
             ("Standard", "standard")],
    suchfelder=["code", "bezeichnung"], titel="Schichtmodell", titel_plural="Schichtmodelle",
    feldhilfen={"beginn": "Beginn der ersten Schicht; geplante Uhrzeiten werden ab hier berechnet.",
                "mo": "Summe der Schichtstunden am Montag (z. B. 16 bei zwei Schichten à 8 h), 0 = arbeitsfrei.",
                "standard": "Gilt für alle Arbeitsplätze ohne eigenes Schichtmodell; nur ein Standardmodell möglich."},
)
urlpatterns += crud_urls(
    "kalendereintrag", Betriebskalender, "produktion",
    felder=["datum", "art", "bezeichnung", "stunden"],
    spalten=[("Datum", "datum"), ("Art", "art"), ("Bezeichnung", "bezeichnung"), ("Stunden", "stunden")],
    suchfelder=["bezeichnung"], titel="Betriebskalender-Eintrag", titel_plural="Betriebskalender",
    feldhilfen={"art": "Feiertag und Betriebsruhe: keine Kapazität an diesem Tag. Zusätzlicher Arbeitstag: "
                       "Sonderschicht an einem sonst freien Tag.",
                "stunden": "Nur für zusätzliche Arbeitstage: Schichtstunden je Arbeitsplatz (leer = 8 h bzw. "
                           "Stunden des Schichtmodells)."},
)
urlpatterns += crud_urls(
    "ausfallzeit", Ausfallzeit, "produktion",
    felder=["arbeitsplatz", "von", "bis", "stunden_je_tag", "grund", "bemerkung"],
    spalten=[("Arbeitsplatz", "arbeitsplatz"), ("Von", "von"), ("Bis", "bis"), ("h/Tag", "stunden_je_tag"),
             ("Grund", "grund"), ("Bemerkung", "bemerkung")],
    suchfelder=["arbeitsplatz__code", "arbeitsplatz__bezeichnung", "bemerkung"],
    queryset=Ausfallzeit.objects.select_related("arbeitsplatz"), titel="Ausfallzeit", titel_plural="Ausfallzeiten",
    feldhilfen={"stunden_je_tag": "Stunden, die an jedem Tag des Zeitraums fehlen (z. B. 4 für halbtägige Wartung); "
                                  "leer = ganztägig nicht verfügbar.",
                "bis": "Letzter Tag der Ausfallzeit (einschließlich)."},
)
