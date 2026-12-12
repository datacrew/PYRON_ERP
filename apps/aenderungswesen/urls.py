from django.urls import path

from . import views

app_name = "aenderungswesen"

urlpatterns = [
    path("", views.index, name="index"),
    path("antraege/", views.liste, name="liste"),
    path("antraege/neu/", views.neu, name="neu"),
    path("antraege/<int:pk>/", views.detail, name="detail"),
    path("antraege/<int:pk>/pdf/", views.antrag_pdf, name="pdf"),
    path("revisionen/", views.revisionen, name="revisionen"),
    path("revisionen/<int:artikel_pk>/", views.artikel_revisionen, name="artikel_revisionen"),
    path("vergleich/", views.vergleich, name="vergleich"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
