from django.urls import path

from . import views

app_name = "gefahrgut"

urlpatterns = [
    path("", views.index, name="index"),
    path("un/", views.un_liste, name="un"),
    path("un/neu/", views.un_bearbeiten, name="un_neu"),
    path("un/<int:pk>/bearbeiten/", views.un_bearbeiten, name="un_bearbeiten"),
    path("un/import/", views.un_import, name="un_import"),
    path("un/vorlage.csv", views.un_vorlage, name="un_vorlage"),
    path("artikel/", views.artikel_liste, name="artikel"),
    path("artikel/neu/", views.artikel_bearbeiten, name="artikel_neu"),
    path("artikel/<int:pk>/bearbeiten/", views.artikel_bearbeiten, name="artikel_bearbeiten"),
    path("artikel/<int:pk>/entfernen/", views.artikel_entfernen, name="artikel_entfernen"),
    path("sdb/", views.sdb_liste, name="sdb"),
    path("sdb/neu/", views.sdb_neu, name="sdb_neu"),
    path("sdb/artikel/<int:artikel_pk>/", views.sdb_versionen, name="sdb_versionen"),
    path("sdb/<int:pk>/datei/", views.sdb_datei, name="sdb_datei"),
    path("lieferscheine/", views.lieferscheine, name="lieferscheine"),
    path("lieferscheine/<int:lieferung_pk>/", views.pruefung, name="pruefung"),
    path("papiere/", views.papiere, name="papiere"),
    path("papiere/<int:pk>/", views.papier, name="papier"),
    path("papiere/<int:pk>/pdf/", views.papier_pdf, name="papier_pdf"),
    path("freigaben/", views.freigaben, name="freigaben"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
