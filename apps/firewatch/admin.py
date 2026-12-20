from django.contrib import admin

from .models import FireWatch, HotWorkEvent, HotWorkSource


@admin.register(HotWorkSource)
class HotWorkSourceAdmin(admin.ModelAdmin):
    list_display = ["name", "source", "device", "current_threshold_amps"]


class HotWorkEventInline(admin.TabularInline):
    model = HotWorkEvent
    fields = ["occurred_at", "event", "source", "received_at"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(FireWatch)
class FireWatchAdmin(admin.ModelAdmin):
    """The record of each watch, for following up a breach (05 §5.11). Kept as BBMS made it: read-only."""

    list_display = ["started_at", "hot_work_ended_at", "check_due_at", "ended_how", "ended_by", "left_empty_at"]
    list_filter = ["ended_how", ("left_empty_at", admin.EmptyFieldListFilter)]
    date_hierarchy = "started_at"
    inlines = [HotWorkEventInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
