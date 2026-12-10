from django.urls import path

from . import views

app_name = "intercompany"

urlpatterns = [
    path("", views.index, name="index"),
    path("gesellschaften/", views.gesellschaften, name="gesellschaften"),
    path("gesellschaften/neu/", views.gesellschaft_neu, name="gesellschaft_neu"),
    path("gesellschaften/<int:pk>/", views.gesellschaft_bearbeiten, name="gesellschaft_bearbeiten"),
    path("verrechnungen/", views.verrechnungen, name="verrechnungen"),
    path("verrechnungen/neu/", views.verrechnung_neu, name="verrechnung_neu"),
    path("verrechnungen/<int:pk>/", views.verrechnung, name="verrechnung"),
    path("verrechnungen/<int:pk>/bearbeiten/", views.verrechnung_bearbeiten, name="verrechnung_bearbeiten"),
    path("verrechnungen/<int:pk>/<str:aktion>/", views.verrechnung_aktion, name="verrechnung_aktion"),
    path("austausch/", views.austausch, name="austausch"),
    path("abstimmungen/", views.abstimmungen, name="abstimmungen"),
    path("abstimmungen/neu/", views.abstimmung_neu, name="abstimmung_neu"),
    path("abstimmungen/import/", views.saldo_import, name="saldo_import"),
    path("abstimmungen/<int:pk>/", views.abstimmung, name="abstimmung"),
    path("abstimmungen/<int:pk>/<str:aktion>/", views.abstimmung_aktion, name="abstimmung_aktion"),
    path("eliminierung/", views.eliminierung, name="eliminierung"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
