from django.apps import AppConfig


class PublicSiteConfig(AppConfig):
    name = "addons.public_site"
    label = "public_site"
    verbose_name = "Public site"

    def ready(self):
        from django.urls import path

        from colony.api import addon_urls

        from .api import FeedbackView, SiteInfoView

        addon_urls += [path("feedback/", FeedbackView.as_view(), name="feedback"),
                       path("site-info/", SiteInfoView.as_view(), name="site-info")]
