from django.apps import AppConfig


class PkAssistantConfig(AppConfig):
    name = "addons.pk_assistant"
    label = "pk_assistant"
    verbose_name = "PK assistant"

    def ready(self):
        from django.urls import path

        from colony.api import addon_urls

        from .api import PkAssistantView

        addon_urls.append(path("pk-assistant/", PkAssistantView.as_view(), name="pk-assistant"))
