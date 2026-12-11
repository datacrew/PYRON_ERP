from django.urls import path

from . import views

app_name = "zoll"

urlpatterns = [
    path("", views.index, name="index"),
    path("saetze/", views.saetze, name="saetze"),
    path("saetze/neu/", views.satz_neu, name="satz_neu"),
    path("saetze/import/", views.satz_import, name="satz_import"),
    path("saetze/vorlage.csv", views.vorlage, name="vorlage"),
    path("saetze/<int:pk>/", views.satz_detail, name="satz_detail"),
    path("kalkulationen/", views.kalkulationen, name="kalkulationen"),
    path("kalkulationen/neu/", views.kalkulation_neu, name="kalkulation_neu"),
    path("kalkulationen/<int:pk>/", views.kalkulation_detail, name="kalkulation_detail"),
]
