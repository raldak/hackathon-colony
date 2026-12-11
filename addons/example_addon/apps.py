from django.apps import AppConfig


class ExampleAddonConfig(AppConfig):
    name = "addons.example_addon"
    label = "example_addon"
    verbose_name = "Example add-on"

    def ready(self):
        from . import handlers  # noqa: F401  (registers event subscribers and rules)
