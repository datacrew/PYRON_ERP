from django.urls import path

from . import views

app_name = "datenqualitaet"

urlpatterns = [
    path("", views.index, name="index"),
    path("pruefen/", views.pruefen, name="pruefen"),
    path("regeln/", views.regeln, name="regeln"),
    path("laeufe/", views.laeufe, name="laeufe"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("<int:pk>/", views.befund, name="befund"),
    path("<int:pk>/aktion/", views.befund_aktion, name="befund_aktion"),
]
