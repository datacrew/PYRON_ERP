from django.urls import path

from apps.core.generic import crud_urls

from . import views
from .models import Anforderung, Qualifikation

app_name = "qualifikationen"

urlpatterns = [
    path("", views.index, name="index"),
    path("abdeckung/", views.abdeckung, name="abdeckung"),
    path("fristen/", views.fristen, name="fristen"),
    path("mitarbeiter/<int:pk>/", views.mitarbeiter, name="mitarbeiter"),
    path("nachweise/", views.nachweise, name="nachweise"),
    path("nachweise/neu/", views.nachweis_neu, name="nachweis_neu"),
    path("nachweise/<int:pk>/", views.nachweis_detail, name="nachweis"),
    path("nachweise/<int:pk>/bearbeiten/", views.nachweis_bearbeiten, name="nachweis_bearbeiten"),
    path("nachweise/<int:pk>/freigeben/", views.nachweis_freigeben, name="nachweis_freigeben"),
    path("nachweise/<int:pk>/loeschen/", views.nachweis_loeschen, name="nachweis_loeschen"),
    path("nachweise/<int:pk>/korrektur/", views.nachweis_folge, {"art": "korrektur"}, name="nachweis_korrektur"),
    path("nachweise/<int:pk>/widerruf/", views.nachweis_folge, {"art": "widerruf"}, name="nachweis_widerruf"),
    path("nachweise/<int:pk>/datei/", views.nachweis_datei, name="nachweis_datei"),
    path("schulungen/", views.schulungen, name="schulungen"),
    path("schulungen/neu/", views.schulung_neu, name="schulung_neu"),
    path("schulungen/<int:pk>/", views.schulung_detail, name="schulung"),
    path("schulungen/<int:pk>/bearbeiten/", views.schulung_bearbeiten, name="schulung_bearbeiten"),
    path("schulungen/<int:pk>/liste/", views.schulung_liste, name="schulung_liste"),
    path("schulungen/<int:pk>/abschliessen/", views.schulung_abschliessen, name="schulung_abschliessen"),
    path("schulungen/<int:pk>/absagen/", views.schulung_absagen, name="schulung_absagen"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("meine/", views.meine, name="meine"),
    path("meine/nachweise/<int:pk>/", views.meine_datei, name="meine_datei"),
]

urlpatterns += crud_urls(
    "katalog", Qualifikation, views.MODUL,
    felder=["code", "bezeichnung", "art", "gueltigkeit_monate", "vorlauf_tage", "beschreibung", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Art", "art"),
             ("Gültigkeit (Monate)", "gueltigkeit_monate"), ("Vorlauf (Tage)", "vorlauf_tage"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung"])
urlpatterns += crud_urls(
    "anforderungen", Anforderung, views.MODUL,
    felder=["arbeitsplatz", "qualifikation", "pflicht", "mindestanzahl", "bemerkung"],
    spalten=[("Arbeitsplatz", "arbeitsplatz"), ("Qualifikation", "qualifikation"), ("Pflicht", "pflicht"),
             ("Mindestanzahl", "mindestanzahl"), ("Bemerkung", "bemerkung")],
    suchfelder=["arbeitsplatz__code", "arbeitsplatz__bezeichnung", "qualifikation__bezeichnung"],
    queryset=Anforderung.objects.select_related("arbeitsplatz", "qualifikation"))
