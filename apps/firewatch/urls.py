from django.urls import path

from . import views

app_name = "firewatch"

urlpatterns = [
    path("fire-watch/", views.fire_check, name="check"),
]
