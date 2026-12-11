from django.urls import path

from . import views

app_name = "etiketten"

urlpatterns = [
    path("", views.index, name="index"),
    path("formate/", views.formate, name="formate"),
    path("formate/neu/", views.format_neu, name="format_neu"),
    path("formate/<int:pk>/", views.format_bearbeiten, name="format_bearbeiten"),
    path("formate/<int:pk>/kopieren/", views.format_kopieren, name="format_kopieren"),
    path("formate/<int:pk>/loeschen/", views.format_loeschen, name="format_loeschen"),
    path("vorlagen/", views.vorlagen, name="vorlagen"),
    path("vorlagen/neu/", views.vorlage_neu, name="vorlage_neu"),
    path("vorlagen/<int:pk>/", views.vorlage, name="vorlage"),
    path("vorlagen/<int:pk>/vorschau.<str:art>", views.vorschau, name="vorschau"),
    path("vorlagen/<int:pk>/kopieren/", views.vorlage_kopieren, name="vorlage_kopieren"),
    path("vorlagen/<int:pk>/versionen/<int:version>/wiederherstellen/", views.version_wiederherstellen,
         name="version_wiederherstellen"),
    path("vorlagen/<int:pk>/designer/", views.designer, name="designer"),
    path("vorlagen/<int:pk>/designer/vorschau/", views.designer_vorschau, name="designer_vorschau"),
    path("vorlagen/<int:pk>/designer/speichern/", views.designer_speichern, name="designer_speichern"),
    path("drucken/", views.drucken, name="drucken"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
