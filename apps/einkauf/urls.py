from django.urls import path

from . import views

app_name = "einkauf"

urlpatterns = [
    path("", views.index, name="index"),
    path("bestellungen/", views.liste, name="liste"),
    path("bestellungen/neu/", views.neu, name="neu"),
    path("bestellungen/<int:pk>/", views.detail, name="detail"),
    path("bestellungen/<int:pk>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
    path("bestellungen/<int:pk>/loeschen/", views.loeschen, name="loeschen"),
    path("bestellungen/<int:pk>/pdf/", views.pdf, name="pdf"),
    path("bestellungen/<int:pk>/<str:was>/", views.aktion, name="aktion"),
    path("termine/", views.termine, name="termine"),
    path("bestellvorschlag/", views.vorschlag, name="vorschlag"),
    path("anforderungen/", views.banf_liste, name="banf_liste"),
    path("katalog/", views.katalog_liste, name="katalog_liste"),
    path("katalog/neu/", views.katalog_neu, name="katalog_neu"),
    path("katalog/import/", views.katalog_import, name="katalog_import"),
    path("katalog/suche/", views.katalog_suche, name="katalog_suche"),
    path("katalog/vorschlag/", views.katalog_vorschlag, name="katalog_vorschlag"),
    path("katalog/<int:pk>/", views.katalog_bearbeiten, name="katalog_bearbeiten"),
    path("katalog/<int:pk>/loeschen/", views.katalog_loeschen, name="katalog_loeschen"),
]
