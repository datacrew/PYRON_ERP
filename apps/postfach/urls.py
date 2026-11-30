from django.urls import path

from . import views

app_name = "postfach"

urlpatterns = [
    path("", views.index, name="index"),
    path("versand/", views.protokoll, name="protokoll"),
    path("versand/<int:pk>/", views.versand_detail, name="versand"),
    path("versand/<int:pk>/wiederholen/", views.versand_wiederholen, name="versand_wiederholen"),
    path("senden/mahnlauf/<int:pk>/", views.mahnlauf_senden, name="mahnlauf_senden"),
    path("senden/<slug:art>/<int:pk>/", views.senden, name="senden"),
    path("vorlagen/", views.vorlagen, name="vorlagen"),
    path("vorlagen/neu/", views.vorlage_neu, name="vorlage_neu"),
    path("vorlagen/<int:pk>/", views.vorlage_bearbeiten, name="vorlage_bearbeiten"),
    path("vorlagen/<int:pk>/loeschen/", views.vorlage_loeschen, name="vorlage_loeschen"),
    path("postfaecher/", views.postfaecher, name="postfaecher"),
    path("postfaecher/neu/", views.postfach_neu, name="postfach_neu"),
    path("postfaecher/<int:pk>/", views.postfach_bearbeiten, name="postfach_bearbeiten"),
    path("postfaecher/<int:pk>/loeschen/", views.postfach_loeschen, name="postfach_loeschen"),
    path("postfaecher/<int:pk>/test/", views.postfach_test, name="postfach_test"),
    path("postfaecher/<int:pk>/abruf/", views.postfach_abruf, name="postfach_abruf"),
]
