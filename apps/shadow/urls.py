from django.urls import path

from . import views

app_name = "shadow"
urlpatterns = [
    path("shadow/reports/", views.reports, name="reports"),
    path("shadow/reports/<int:pk>/", views.report, name="report"),
]
