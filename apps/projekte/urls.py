from django.urls import path

from . import views

app_name = "projekte"

urlpatterns = [
    path("", views.index, name="index"),
    path("gantt/", views.portfolio, name="gantt"),
    path("neu/", views.projekt_neu, name="projekt_neu"),
    path("<int:pk>/", views.projekt, name="projekt"),
    path("<int:pk>/bearbeiten/", views.projekt_bearbeiten, name="projekt_bearbeiten"),
    path("<int:pk>/verschieben/", views.projekt_verschieben, name="projekt_verschieben"),
    path("<int:pk>/phasen/neu/", views.phase_formular, name="phase_neu"),
    path("<int:pk>/phasen/<int:phase_pk>/", views.phase_formular, name="phase_bearbeiten"),
    path("<int:pk>/phasen/<int:phase_pk>/entfernen/", views.phase_entfernen, name="phase_entfernen"),
    path("<int:pk>/meilensteine/neu/", views.meilenstein_formular, name="meilenstein_neu"),
    path("<int:pk>/meilensteine/<int:ms_pk>/", views.meilenstein_formular, name="meilenstein_bearbeiten"),
    path("<int:pk>/meilensteine/<int:ms_pk>/<str:aktion>/", views.meilenstein_aktion, name="meilenstein_aktion"),
    path("<int:pk>/zuordnungen/neu/", views.zuordnung_neu, name="zuordnung_neu"),
    path("<int:pk>/zuordnungen/<int:z_pk>/loesen/", views.zuordnung_loesen, name="zuordnung_loesen"),
    path("<int:pk>/buchungen/neu/", views.buchung_neu, name="buchung_neu"),
    path("<int:pk>/buchungen/<int:b_pk>/storno/", views.buchung_storno, name="buchung_storno"),
    path("<int:pk>/<str:aktion>/", views.projekt_aktion, name="projekt_aktion"),
]
