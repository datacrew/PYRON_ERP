"""Interne Verwaltung des Kunden-/Lieferantenportals (``/portale/``, Namensraum ``portale``)."""
from django.urls import path

from . import views

app_name = "portale"

urlpatterns = [
    path("", views.index, name="index"),
    path("benutzer/", views.benutzer, name="benutzer"),
    path("benutzer/neu/", views.benutzer_neu, name="benutzer_neu"),
    path("benutzer/<int:pk>/", views.benutzer_detail, name="benutzer_detail"),
    path("benutzer/<int:pk>/bearbeiten/", views.benutzer_bearbeiten, name="benutzer_bearbeiten"),
    path("benutzer/<int:pk>/<str:aktion>/", views.benutzer_aktion, name="benutzer_aktion"),
    path("bestaetigungen/", views.bestaetigungen, name="bestaetigungen"),
    path("bestaetigungen/<int:pk>/", views.bestaetigung_detail, name="bestaetigung_detail"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
