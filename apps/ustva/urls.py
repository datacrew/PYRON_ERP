from django.urls import path

from . import views

app_name = "ustva"

urlpatterns = [
    path("", views.index, name="index"),
    path("meldungen/", views.meldungen, name="meldungen"),
    path("meldungen/neu/", views.meldung_neu, name="meldung_neu"),
    path("meldungen/<int:pk>/", views.meldung_detail, name="meldung_detail"),
    path("meldungen/<int:pk>/export/<str:format_>/", views.download, name="download"),
    path("zuordnungen/", views.zuordnungen, name="zuordnungen"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("einstellungen/", views.einstellungen, name="einstellungen"),
]
