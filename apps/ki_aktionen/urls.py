from django.urls import path

from . import views

app_name = "ki_aktionen"

urlpatterns = [
    path("", views.index, name="index"),
    path("neu/<str:art_code>/", views.neu, name="neu"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/aktion/", views.aktion, name="aktion"),
]
