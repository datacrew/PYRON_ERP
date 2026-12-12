from django.urls import path

from . import views

app_name = "pruefmittel"

urlpatterns = [
    path("", views.index, name="index"),
    path("pruefmittel/", views.liste, name="liste"),
    path("pruefmittel/neu/", views.bearbeiten, name="neu"),
    path("pruefmittel/<int:pk>/", views.detail, name="detail"),
    path("pruefmittel/<int:pk>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
    path("kalibrierungen/", views.kalibrierungen, name="kalibrierungen"),
    path("kalibrierungen/<int:pk>/pdf/", views.kalibrierung_pdf, name="kalibrierung_pdf"),
    path("8d/", views.achtd_liste, name="achtd_liste"),
    path("8d/neu/", views.achtd_neu, name="achtd_neu"),
    path("8d/<int:pk>/", views.achtd_detail, name="achtd_detail"),
    path("8d/<int:pk>/pdf/", views.achtd_pdf, name="achtd_pdf"),
    path("erstmuster/", views.empb_liste, name="empb_liste"),
    path("erstmuster/neu/", views.empb_neu, name="empb_neu"),
    path("erstmuster/<int:pk>/", views.empb_detail, name="empb_detail"),
    path("erstmuster/<int:pk>/merkmal/<int:mpk>/", views.merkmal_bearbeiten, name="merkmal_bearbeiten"),
    path("erstmuster/<int:pk>/pdf/", views.empb_pdf, name="empb_pdf"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
