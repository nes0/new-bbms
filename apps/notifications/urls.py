from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("notifications/", views.notifications, name="list"),
    path("notifications/read-all", views.mark_all_read, name="read-all"),
    path("notifications/push/on", views.push_subscribe, name="push-on"),
    path("notifications/push/off", views.push_unsubscribe, name="push-off"),
    path("notifications/push/test", views.push_test, name="push-test"),
    path("notifications/push/off-everywhere", views.push_off_everywhere, name="push-off-everywhere"),
    path("notifications/<int:notification_id>/", views.open_notification, name="open"),
    path("notifications/<int:notification_id>/<str:state>", views.mark, name="mark"),
]
