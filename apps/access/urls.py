"""Device API (v1 at the legacy addresses, v2 for new firmware) and device pages (spec 05 §5.4)."""

from django.urls import path

from apps.equipment import api_v2 as machine_api
from apps.firewatch import api as fire_watch_api

from . import activity_views, api_v1, api_v2, views

app_name = "access"

urlpatterns = [
    path("acs/test", api_v1.test, name="v1-test"),
    path("acs/node/boot", api_v1.boot, name="v1-boot"),
    path("acs/node/heartbeat", api_v1.heartbeat, name="v1-heartbeat"),
    path("acs/status/<str:tag_id>", api_v1.status, name="v1-status"),
    path("acs/activity", api_v1.activity, name="v1-activity"),
    path("acs/activity/<int:session_id>", api_v1.activity_session, name="v1-activity-session"),
    # Device API v2 (new firmware)
    path("api/devices/v2/qr", api_v2.qr_code, name="v2-qr"),
    path("api/devices/v2/check-in", api_v2.check_in, name="v2-check-in"),
    path("api/devices/v2/access", api_v2.access, name="v2-access"),
    path("api/devices/v2/allowed-fobs", api_v2.allowed_fobs, name="v2-allowed-fobs"),
    path("api/devices/v2/offline-events", api_v2.offline_events, name="v2-offline-events"),
    path("api/devices/v2/occupancy", api_v2.occupancy, name="v2-occupancy"),
    path("api/devices/v2/photos/<int:member_id>", api_v2.member_photo, name="v2-photo"),
    path("api/devices/v2/firmware/manifest", api_v2.firmware_manifest, name="v2-firmware-manifest"),
    path("api/devices/v2/firmware/files/<str:sha256>", api_v2.firmware_file, name="v2-firmware-file"),
    path("api/devices/v2/sessions/<int:session_id>/heartbeat", machine_api.session_heartbeat, name="v2-heartbeat"),
    path("api/devices/v2/sessions/<int:session_id>/end", machine_api.session_end, name="v2-end"),
    path("api/devices/v2/machine-status", machine_api.machine_status, name="v2-machine-status"),
    path("api/devices/v2/meter", machine_api.meter, name="v2-meter"),
    path("api/devices/v2/current", machine_api.current, name="v2-current"),
    path("api/devices/v2/sounder", machine_api.sounder_tuning, name="v2-sounder"),
    path("api/devices/v2/hot-work", fire_watch_api.hot_work, name="v2-hot-work"),
    path("api/devices/v2/fire-watch", fire_watch_api.fire_watch, name="v2-fire-watch"),
    # Activity and who's in the space (06 §6.7)
    path("activity/", activity_views.activity_page, name="activity"),
    path("activity/in-now/", activity_views.in_now, name="in-now"),
    path("occupancy.json", activity_views.occupancy, name="occupancy"),
    # Device pages, linked from the QR code on each device's screen
    path("d/<slug:device_id>", views.device_short_link, name="device-short-link"),
    path("devices/<slug:device_id>/", views.device_page, name="device-page"),
    # Local development only (404 unless DEBUG): a pretend machine reader using the v2 API
    path("dev/fake-device/", views.fake_device, name="fake-device"),
    path("dev/fake-exit/", views.fake_exit, name="fake-exit"),
    path("dev/fake-fire-watch/", views.fake_fire_watch, name="fake-fire-watch"),
]
