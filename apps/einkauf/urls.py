from django.urls import path

from . import views, views_forecasting as vf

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
    path("disposition/", vf.disposition_liste, name="disposition"),
    path("disposition/lauf/", vf.lauf_starten, name="prognoselauf"),
    path("disposition/<int:pk>/", vf.vorschlag_detail, name="disposition_vorschlag"),
    path("prognosen/", vf.prognose_liste, name="prognose_liste"),
    path("prognosen/<int:artikel_pk>/", vf.prognose_artikel, name="prognose_artikel"),
    path("anforderungen/", views.banf_liste, name="banf_liste"),
    path("katalog/", views.katalog_liste, name="katalog_liste"),
    path("katalog/neu/", views.katalog_neu, name="katalog_neu"),
    path("katalog/import/", views.katalog_import, name="katalog_import"),
    path("katalog/suche/", views.katalog_suche, name="katalog_suche"),
    path("katalog/vorschlag/", views.katalog_vorschlag, name="katalog_vorschlag"),
    path("katalog/<int:pk>/", views.katalog_bearbeiten, name="katalog_bearbeiten"),
    path("katalog/<int:pk>/loeschen/", views.katalog_loeschen, name="katalog_loeschen"),
]
