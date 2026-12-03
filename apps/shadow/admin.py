from django.contrib import admin

from .models import MirroredRequest


@admin.register(MirroredRequest)
class MirroredRequestAdmin(admin.ModelAdmin):
    """Read only: what the shadow site answered to each device request (08 §8.3)."""

    list_display = ("received_at", "method", "path", "device_id", "tag", "status", "mirrored", "duration_ms")
    list_filter = ("mirrored", "status", "device_id", "method")
    search_fields = ("tag", "path", "device_id")
    date_hierarchy = "received_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
