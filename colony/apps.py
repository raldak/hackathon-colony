from django.apps import AppConfig


class ColonyConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "colony"
    verbose_name = "Mouse colony"

    def ready(self):
        from . import rules  # noqa: F401  (registers the built-in alert rules)
