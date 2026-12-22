from django.urls import path

from apps.core.generic import crud_urls

from . import views
from .models import Fehlerart

app_name = "ausschuss"

urlpatterns = [
    path("", views.index, name="index"),
    path("rueckmeldungen/", views.rueckmeldungen, name="rueckmeldungen"),
    path("rueckmeldungen/<int:rm_pk>/befund/", views.befund_erfassen, name="befund_erfassen"),
    path("befunde/", views.befunde, name="befunde"),
    path("befunde/<int:pk>/", views.befund_detail, name="befund"),
    path("befunde/<int:pk>/bearbeiten/", views.befund_bearbeiten, name="befund_bearbeiten"),
    path("befunde/<int:pk>/abschliessen/", views.befund_abschliessen, name="befund_abschliessen"),
    path("befunde/<int:pk>/wiedereroeffnen/", views.befund_wiedereroeffnen, name="befund_wiedereroeffnen"),
    path("befunde/<int:pk>/8d/", views.befund_achtd, name="befund_achtd"),
]

urlpatterns += crud_urls(
    "fehlerarten", Fehlerart, views.MODUL,
    felder=["code", "bezeichnung", "grund", "beschreibung", "reihenfolge", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Ausschussgrund", "get_grund_display"),
             ("Reihenfolge", "reihenfolge"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung"])
