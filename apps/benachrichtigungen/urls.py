from django.urls import path

from . import views

app_name = "benachrichtigungen"

urlpatterns = [
    path("", views.index, name="index"),
    path("anzahl/", views.anzahl, name="anzahl"),
    path("gelesen/", views.gelesen, name="gelesen"),
    path("abgleichen/", views.abgleichen, name="abgleichen"),
    path("abgleich-alle/", views.abgleich_alle, name="abgleich_alle"),
    path("einstellungen/", views.einstellungen, name="einstellungen"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("<int:pk>/oeffnen/", views.oeffnen, name="oeffnen"),
    path("<int:pk>/ausblenden/", views.ausblenden, name="ausblenden"),
    path("<int:pk>/einblenden/", views.einblenden, name="einblenden"),
]
