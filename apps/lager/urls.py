from django.urls import path

from apps.core.generic import crud_urls

from . import views, views_inventur
from .models import ArtikelLager, Charge, Lagerort, Lagerplatz

app_name = "lager"
M = "lager"

urlpatterns = [
    path("", views.uebersicht, name="uebersicht"),
    path("artikel/<int:pk>/", views.artikel, name="artikel"),
    path("journal/", views.journal, name="journal"),
    path("buchen/<str:art>/", views.buchung, name="buchung"),
    path("umbuchen/", views.umbuchung, name="umbuchung"),
    path("inventur/", views_inventur.inventur_liste, name="inventur_liste"),
    path("inventur/neu/", views_inventur.inventur_neu, name="inventur_neu"),
    path("inventur/<int:pk>/", views_inventur.inventur, name="inventur"),
    path("inventur/<int:pk>/aktion/", views_inventur.inventur_aktion, name="inventur_aktion"),
    path("inventur/<int:pk>/zaehlen/", views_inventur.inventur_zaehlen, name="inventur_zaehlen"),
    path("inventur/<int:pk>/bewertung/", views_inventur.inventur_bewertung, name="inventur_bewertung"),
    path("inventur/<int:pk>/protokoll/", views_inventur.inventur_protokoll, name="inventur_protokoll"),
    path("charge/<int:pk>/detail/", views.charge_detail, name="charge_detail"),
    path("charge/<int:pk>/sperre/", views.charge_sperre, name="charge_sperre"),
    path("charge/<int:pk>/rueckruf/", views.charge_rueckruf, name="charge_rueckruf"),
]

urlpatterns += crud_urls(
    "lagerort", Lagerort, M, felder=["code", "bezeichnung", "ist_wareneingang", "aktiv", "beschreibung"],
    spalten=[("Kürzel", "code"), ("Bezeichnung", "bezeichnung"), ("WE-Standard", "ist_wareneingang"),
             ("Aktiv", "aktiv")],
    inlines=[("Lagerplätze", Lagerplatz, ["code", "bezeichnung", "zone", "aktiv"])],
    zusatz_template="lager/_lagerort_etiketten.html",
)
urlpatterns += crud_urls(
    "dispo", ArtikelLager, M,
    felder=["artikel", "mindestbestand", "meldebestand", "bestellmenge", "wiederbeschaffungszeit_tage",
            "bevorzugter_lieferant", "standard_lagerort", "qs_pflicht"],
    spalten=[("Artikel", "artikel"), ("Mindestbestand", "mindestbestand"), ("Meldebestand", "meldebestand"),
             ("Bestellmenge", "bestellmenge"), ("Lieferant", "bevorzugter_lieferant"), ("QS", "qs_pflicht"),
             ("Ø-Preis", "durchschnittspreis")],
    suchfelder=["artikel__artikelnummer", "artikel__bezeichnung"],
    queryset=ArtikelLager.objects.select_related("artikel", "bevorzugter_lieferant"),
    titel="Dispositionsdaten", titel_plural="Dispositionsdaten",
)
urlpatterns += crud_urls(
    "charge", Charge, M,
    felder=["artikel", "chargennummer", "art", "lieferant", "lieferantencharge", "herstelldatum", "mhd", "bemerkung"],
    spalten=[("Charge", "chargennummer"), ("Artikel", "artikel.artikelnummer"), ("Lieferant", "lieferant"),
             ("Lieferantencharge", "lieferantencharge"), ("MHD", "mhd"),
             ("Art", "art"), ("Gesperrt", "gesperrt")],
    suchfelder=["chargennummer", "lieferantencharge", "artikel__artikelnummer"],
    queryset=Charge.objects.select_related("artikel", "lieferant"),
    zusatz_template="lager/_charge_link.html",
)
