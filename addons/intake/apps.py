from django.apps import AppConfig


class IntakeConfig(AppConfig):
    name = "addons.intake"
    label = "intake"
    verbose_name = "Reading files and photographs"

    def ready(self):
        from . import api            # registers its viewset on the shared router
        assert api
