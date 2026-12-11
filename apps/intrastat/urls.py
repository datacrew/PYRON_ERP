from django.urls import path

from . import views

app_name = "intrastat"

urlpatterns = [
    path("", views.index, name="index"),
    path("meldungen/", views.meldungen, name="meldungen"),
    path("meldungen/neu/", views.meldung_neu, name="meldung_neu"),
    path("meldungen/<int:pk>/", views.meldung_detail, name="meldung_detail"),
    path("meldungen/<int:pk>/export/<str:format_>/", views.download, name="download"),
    path("positionen/<int:pk>/", views.position_bearbeiten, name="position"),
    path("einstellungen/", views.einstellungen, name="einstellungen"),
]
