from django.apps import AppConfig


class LineExplorerConfig(AppConfig):
    name = "addons.line_explorer"
    label = "line_explorer"
    verbose_name = "Line Explorer"

    def ready(self):
        from django.urls import path

        from colony.api import addon_urls

        from .api import LineExplorerView

        addon_urls.append(path("line-explorer/", LineExplorerView.as_view(), name="line-explorer"))
