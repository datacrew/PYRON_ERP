from django.urls import path

from . import views

app_name = "rma"

urlpatterns = [
    path("", views.index, name="index"),
    path("neu/", views.neu, name="neu"),
    path("auswertung/", views.auswertung, name="auswertung"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/pdf/<slug:art>/", views.pdf_view, name="pdf"),
    path("<int:pk>/wareneingang/", views.wareneingang, name="wareneingang"),
    path("<int:pk>/befund/<int:pos>/", views.befund, name="befund"),
    path("<int:pk>/entscheiden/", views.entscheiden, name="entscheiden"),
    path("<int:pk>/erledigen/", views.erledigen, name="erledigen"),
    path("<int:pk>/<slug:aktion>/", views.aktion, name="aktion"),
]
