from django.contrib import admin
from django.urls import include, path

from colony.api import (CalendarView, CensusView, LoginView, LogoutView, OverviewView, PlannerView, SessionView, addon_urls,
                        router)

admin.site.site_header = admin.site.site_title = "Mouse colony"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/session/", SessionView.as_view(), name="session"),
    path("api/session/login/", LoginView.as_view(), name="session-login"),
    path("api/session/logout/", LogoutView.as_view(), name="session-logout"),
    path("api/", include(router.urls)),
    path("api/", include(addon_urls)),
    path("api/planner/cross/", PlannerView.as_view(), name="planner-cross"),
    path("api/overview/", OverviewView.as_view(), name="overview"),
    path("api/calendar/", CalendarView.as_view(), name="calendar"),
    path("api/reports/census/", CensusView.as_view(), name="census"),
    path("api-auth/", include("rest_framework.urls")),
]
