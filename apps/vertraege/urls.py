from django.urls import path

from . import views

app_name = "vertraege"

urlpatterns = [
    path("", views.index, name="index"),
    path("liste/", views.liste, name="liste"),
    path("neu/", views.bearbeiten, name="neu"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
    path("<int:pk>/version/<int:nr>/", views.version, name="version"),
    path("<int:pk>/pdf/", views.vertrag_pdf, name="pdf"),
    path("kalender/", views.kalender, name="kalender"),
    path("arten/", views.arten, name="arten"),
    path("arten/neu/", views.art_bearbeiten, name="art_neu"),
    path("arten/<int:pk>/", views.art_bearbeiten, name="art_bearbeiten"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
