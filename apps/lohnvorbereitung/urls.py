from django.urls import path

from apps.core.generic import crud_urls

from . import views
from .models import Exportprofil

app_name = "lohnvorbereitung"

urlpatterns = [
    path("", views.index, name="index"),
    path("perioden/neu/", views.periode_neu, name="periode_neu"),
    path("perioden/<int:pk>/", views.periode_detail, name="periode"),
    path("perioden/<int:pk>/ermitteln/", views.periode_ermitteln, name="ermitteln"),
    path("perioden/<int:pk>/pruefen/", views.periode_pruefen, name="pruefen"),
    path("perioden/<int:pk>/freigeben/", views.periode_freigeben, name="freigeben"),
    path("perioden/<int:pk>/korrektur/", views.periode_korrektur, name="korrektur"),
    path("perioden/<int:pk>/loeschen/", views.periode_loeschen, name="loeschen"),
    path("perioden/<int:pk>/abweichungen/", views.periode_abweichungen, name="abweichungen"),
    path("perioden/<int:pk>/person/<int:ma>/", views.person, name="person"),
    path("perioden/<int:pk>/uebergabe/", views.uebergabe, name="uebergabe"),
    path("ergebnis/<int:pk>/vermerk/", views.vermerk, name="vermerk"),
    path("uebergaben/", views.uebergaben, name="uebergaben"),
    path("uebergaben/<int:pk>/datei/", views.uebergabe_datei, name="uebergabe_datei"),
    path("mindestlohn/", views.mindestlohn, name="mindestlohn"),
    path("mindestlohn/neu/", views.mindestlohn_neu, name="mindestlohn_neu"),
    path("mindestlohn/<int:pk>/bearbeiten/", views.mindestlohn_bearbeiten, name="mindestlohn_bearbeiten"),
    path("mindestlohn/<int:pk>/freigeben/", views.mindestlohn_freigeben, name="mindestlohn_freigeben"),
    path("mindestlohn/<int:pk>/loeschen/", views.mindestlohn_loeschen, name="mindestlohn_loeschen"),
    path("lohnarten/", views.lohnarten, name="lohnarten"),
    path("lohnarten/neu/", views.lohnart_neu, name="lohnart_neu"),
    path("lohnarten/<int:pk>/bearbeiten/", views.lohnart_bearbeiten, name="lohnart_bearbeiten"),
    path("lohnarten/<int:pk>/freigeben/", views.lohnart_freigeben, name="lohnart_freigeben"),
    path("erfassungen/", views.erfassungen, name="erfassungen"),
    path("erfassungen/neu/", views.erfassung_neu, name="erfassung_neu"),
    path("erfassungen/<int:pk>/bearbeiten/", views.erfassung_bearbeiten, name="erfassung_bearbeiten"),
    path("erfassungen/<int:pk>/loeschen/", views.erfassung_loeschen, name="erfassung_loeschen"),
    path("protokoll/", views.protokoll, name="protokoll"),
]

urlpatterns += crud_urls(
    "profile", Exportprofil, views.MODUL,
    felder=["bezeichnung", "format", "empfaenger", "trennzeichen", "dezimalkomma", "kodierung", "beraternummer",
            "mandantennummer", "bs_stunden", "bs_tage", "bs_betrag", "mit_kostenstelle", "aktiv", "bemerkung"],
    spalten=[("Bezeichnung", "bezeichnung"), ("Format", "format"), ("Empfänger", "empfaenger"),
             ("Kodierung", "kodierung"), ("Aktiv", "aktiv")],
    suchfelder=["bezeichnung", "empfaenger"])
