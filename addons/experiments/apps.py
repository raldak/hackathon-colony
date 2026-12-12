from django.apps import AppConfig


class ExperimentsConfig(AppConfig):
    name = "addons.experiments"
    label = "experiments"
    verbose_name = "Experiments and samples"

    def ready(self):
        from . import api  # noqa: F401  (registers /api/experiments/ etc. on colony.api.router)
