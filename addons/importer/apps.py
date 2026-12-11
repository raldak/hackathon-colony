from django.apps import AppConfig


class ImporterConfig(AppConfig):
    name = "addons.importer"
    label = "importer"
    verbose_name = "Spreadsheet import"

    def ready(self):
        from . import api  # noqa: F401  (registers /api/imports/ on colony.api.router)
