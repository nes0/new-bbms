from django.apps import AppConfig


class ShadowConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.shadow"
    verbose_name = "Shadow site"
