from django.urls import path

from . import views

app_name = "anlagen"

urlpatterns = [
    path("", views.index, name="index"),
    path("neu/", views.anlage_neu, name="anlage_neu"),
    path("<int:pk>/", views.anlage, name="anlage"),
    path("<int:pk>/bearbeiten/", views.anlage_bearbeiten, name="anlage_bearbeiten"),
    path("<int:pk>/abgang/", views.anlage_abgang, name="anlage_abgang"),
    path("<int:pk>/abgang/storno/", views.abgang_storno, name="abgang_storno"),
    path("afa/", views.afa_view, name="afa"),
    path("afa/buchen/", views.afa_buchen, name="afa_buchen"),
    path("afa/<int:pk>/", views.afa_lauf, name="afa_lauf"),
    path("afa/<int:pk>/storno/", views.afa_storno, name="afa_storno"),
    path("spiegel/", views.spiegel, name="spiegel"),
    path("klassen/", views.klassen, name="klassen"),
    path("investitionen/", views.investitionen, name="investitionen"),
    path("investitionen/neu/", views.investition_neu, name="investition_neu"),
    path("investitionen/<int:pk>/", views.investition, name="investition"),
    path("investitionen/<int:pk>/bearbeiten/", views.investition_bearbeiten, name="investition_bearbeiten"),
    path("investitionen/<int:pk>/<str:aktion>/", views.investition_aktion, name="investition_aktion"),
]
