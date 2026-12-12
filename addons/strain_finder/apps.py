from django.apps import AppConfig


class StrainFinderConfig(AppConfig):
    name = "addons.strain_finder"
    label = "strain_finder"
    verbose_name = "Strain Finder"

    def ready(self):
        from django.urls import path

        from colony.api import addon_urls

        from .api import StrainFinderView

        addon_urls.append(path("strain-finder/", StrainFinderView.as_view(), name="strain-finder"))
