from django.urls import path

from apps.core.generic import crud_urls

from . import views
from .models import Bereitstellort

app_name = "materialbereitstellung"

urlpatterns = [
    path("", views.index, name="index"),
    path("fehlteile/", views.fehlteile, name="fehlteile"),
    path("scan/", views.scan, name="scan"),
    path("listen/neu/", views.liste_neu, name="liste_neu"),
    path("listen/<int:pk>/", views.liste_detail, name="liste"),
    path("listen/<int:pk>/pdf/", views.liste_pdf, name="liste_pdf"),
    path("listen/<int:pk>/abschliessen/", views.abschliessen, name="abschliessen"),
    path("listen/<int:pk>/quittieren/", views.quittieren, name="quittieren"),
    path("listen/<int:pk>/stornieren/", views.stornieren, name="stornieren"),
    path("positionen/<int:pk>/kommissionieren/", views.kommissionieren, name="kommissionieren"),
    path("positionen/<int:pk>/ruecklagern/", views.ruecklagern, name="ruecklagern"),
    path("positionen/<int:pk>/verbrauch/", views.verbrauchen, name="verbrauchen"),
]

urlpatterns += crud_urls(
    "bereitstellorte", Bereitstellort, views.MODUL,
    felder=["code", "bezeichnung", "lagerort", "lagerplatz", "arbeitsplatz", "linie", "standard", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Lagerort", "lagerort"),
             ("Lagerplatz", "lagerplatz"), ("Arbeitsplatz", "arbeitsplatz"), ("Linie", "linie"),
             ("Standard", "standard"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung", "lagerort__code"],
    queryset=Bereitstellort.objects.select_related("lagerort", "lagerplatz", "arbeitsplatz", "linie"),
    feldhilfen={"lagerort": "Eigener Lagerort für die Bereitstellfläche (z. B. „PV-L1“). Bestände an diesem "
                            "Lagerort gelten als bereitgestellt und werden nicht erneut kommissioniert."})
