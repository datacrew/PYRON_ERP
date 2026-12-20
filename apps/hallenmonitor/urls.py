from django import forms
from django.urls import path

from apps.core.generic import crud_urls

from . import views
from .models import Arbeitsanweisung, Produktionslinie, Vorlage

app_name = "hallenmonitor"

urlpatterns = [
    path("", views.index, name="index"),
    path("monitore/neu/", views.monitor_neu, name="monitor_neu"),
    path("monitore/<slug:code>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
    path("monitore/<slug:code>/vorschau/", views.vorschau, name="vorschau"),
    path("monitore/<slug:code>/vorschau-daten/", views.vorschau_daten, name="vorschau_daten"),
    path("monitore/<slug:code>/freigeben/", views.freigeben, name="freigeben"),
    path("monitore/<slug:code>/verwerfen/", views.verwerfen, name="verwerfen"),
    path("monitore/<slug:code>/wiederherstellen/<int:version>/", views.wiederherstellen, name="wiederherstellen"),
    path("monitore/<slug:code>/als-vorlage/", views.als_vorlage, name="als_vorlage"),
    path("monitore/<slug:code>/loeschen/", views.loeschen, name="loeschen"),
    # Hallenmonitor (Vollbild) und Aktualisierung
    path("anzeige/<slug:code>/", views.anzeige, name="anzeige"),
    path("anzeige/<slug:code>/daten/", views.daten, name="daten"),
]

urlpatterns += crud_urls(
    "linien", Produktionslinie, "hallenmonitor",
    felder=["code", "bezeichnung", "beschreibung", "arbeitsplaetze", "pruefmittel_standort", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Prüfmittel-Standort", "pruefmittel_standort"),
             ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung"], widgets={"arbeitsplaetze": forms.SelectMultiple(attrs={"size": 8})})
urlpatterns += crud_urls(
    "vorlagen", Vorlage, "hallenmonitor", felder=["bezeichnung", "linie"],
    spalten=[("Bezeichnung", "bezeichnung"), ("Produktionslinie", "linie"), ("Erstellt am", "erstellt_am")],
    suchfelder=["bezeichnung"],
    feldhilfen={"bezeichnung": "Widgets und Einstellungen übernimmt eine Vorlage auf der Bearbeitungsseite eines "
                               "Monitors („Als Vorlage speichern“); hier angelegte Vorlagen enthalten die "
                               "Standardkonfiguration."})
urlpatterns += crud_urls(
    "anweisungen", Arbeitsanweisung, "hallenmonitor",
    felder=["titel", "text", "linie", "arbeitsplatz", "artikel", "dokument", "gueltig_ab", "gueltig_bis", "wichtig",
            "aktiv"],
    spalten=[("Titel", "titel"), ("Linie", "linie"), ("Arbeitsplatz", "arbeitsplatz"), ("Erzeugnis", "artikel"),
             ("Gültig bis", "gueltig_bis"), ("Hervorheben", "wichtig"), ("Aktiv", "aktiv")],
    suchfelder=["titel", "text"])
