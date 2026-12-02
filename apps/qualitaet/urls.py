from django.urls import path

from . import views

app_name = "qualitaet"

urlpatterns = [
    path("", views.index, name="index"),
    path("festschreiben/", views.festschreiben, name="festschreiben"),
    path("lieferant/<int:pk>/", views.lieferant, name="lieferant"),
    path("lieferant/<int:pk>/status/", views.lieferant_status, name="lieferant_status"),
    path("abweichungen/", views.abweichungen, name="abweichungen"),
    path("abweichungen/neu/", views.abweichung_neu, name="abweichung_neu"),
    path("abweichungen/<int:pk>/", views.abweichung, name="abweichung"),
    path("abweichungen/<int:pk>/bearbeiten/", views.abweichung_bearbeiten, name="abweichung_bearbeiten"),
    path("abweichungen/<int:pk>/pdf/", views.abweichung_pdf_view, name="abweichung_pdf"),
    path("abweichungen/<int:pk>/<str:aktion>/", views.abweichung_aktion, name="abweichung_aktion"),
    path("bewertungen/", views.bewertungen, name="bewertungen"),
]
