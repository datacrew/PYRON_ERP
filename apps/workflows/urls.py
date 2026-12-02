from django.urls import path

from . import views

app_name = "workflows"

urlpatterns = [
    path("", views.index, name="index"),
    path("schritte/<int:pk>/entscheiden/", views.entscheiden, name="entscheiden"),
    path("anfordern/", views.anfordern, name="anfordern"),
    path("vorgaenge/", views.vorgaenge, name="vorgaenge"),
    path("vorgaenge/<int:pk>/", views.vorgang, name="vorgang"),
    path("vorgaenge/<int:pk>/<str:aktion>/", views.vorgang_aktion, name="vorgang_aktion"),
    path("definitionen/", views.definitionen, name="definitionen"),
    path("definitionen/neu/", views.definition_neu, name="definition_neu"),
    path("definitionen/<int:pk>/", views.definition_bearbeiten, name="definition_bearbeiten"),
    path("definitionen/<int:pk>/loeschen/", views.definition_loeschen, name="definition_loeschen"),
    path("vertretungen/", views.vertretungen, name="vertretungen"),
    path("vertretungen/neu/", views.vertretung_neu, name="vertretung_neu"),
    path("vertretungen/<int:pk>/beenden/", views.vertretung_beenden, name="vertretung_beenden"),
]
