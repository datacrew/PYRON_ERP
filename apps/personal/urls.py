from django.urls import path

from apps.core.generic import crud_urls

from . import views
from .models import Arbeitszeitmodell, Lohngruppe, Team

app_name = "personal"

urlpatterns = [
    path("", views.index, name="index"),
    path("akten/neu/", views.akte_neu, name="akte_neu"),
    path("akten/<int:pk>/", views.akte_detail, name="akte"),
    path("akten/<int:pk>/bearbeiten/", views.akte_bearbeiten, name="akte_bearbeiten"),
    path("akten/<int:akte_pk>/stand/neu/", views.stand_neu, name="stand_neu"),
    path("akten/<int:akte_pk>/unterlage/neu/", views.unterlage_neu, name="unterlage_neu"),
    path("staende/<int:pk>/", views.stand_detail, name="stand"),
    path("staende/<int:pk>/bearbeiten/", views.stand_bearbeiten, name="stand_bearbeiten"),
    path("staende/<int:pk>/freigeben/", views.stand_freigeben, name="stand_freigeben"),
    path("staende/<int:pk>/loeschen/", views.stand_loeschen, name="stand_loeschen"),
    path("staende/<int:pk>/korrektur/", views.stand_korrektur, name="stand_korrektur"),
    path("unterlagen/", views.unterlagen, name="unterlagen"),
    path("unterlagen/<int:pk>/", views.unterlage_bearbeiten, name="unterlage_bearbeiten"),
    path("unterlagen/<int:pk>/datei/", views.unterlage_datei, name="unterlage_datei"),
    path("unterlagen/<int:pk>/loeschen/", views.unterlage_loeschen, name="unterlage_loeschen"),
    path("fristen/", views.fristen, name="fristen"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("abgleich/", views.abgleich, name="abgleich"),
    path("meine/", views.meine_daten, name="meine"),
    path("meine/unterlagen/<int:pk>/", views.meine_unterlage, name="meine_unterlage"),
]

urlpatterns += crud_urls(
    "teams", Team, views.MODUL, felder=["code", "bezeichnung", "leitung", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Teamleitung", "leitung"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung"], queryset=Team.objects.select_related("leitung"))
urlpatterns += crud_urls(
    "arbeitszeitmodelle", Arbeitszeitmodell, views.MODUL,
    felder=["code", "bezeichnung", "wochenstunden", "arbeitstage", "urlaubstage", "schichtmodell", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("h/Woche", "wochenstunden"),
             ("Tage/Woche", "arbeitstage"), ("Urlaubstage", "urlaubstage"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung"],
    feldhilfen={"schichtmodell": "Optional: Schichtmodell aus den Stammdaten (Grundlage für die spätere "
                                 "Schichtplanung, P6 C3)."})
urlpatterns += crud_urls(
    "lohngruppen", Lohngruppe, views.ENTGELT, felder=["code", "bezeichnung", "richtwert", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Richtwert €/h", "richtwert"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung"])
