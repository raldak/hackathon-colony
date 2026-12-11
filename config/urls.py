from django.contrib import admin
from django.urls import include, path

from colony.api import CensusView, PlannerView, router

admin.site.site_header = admin.site.site_title = "Mouse colony"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include(router.urls)),
    path("api/planner/cross/", PlannerView.as_view(), name="planner-cross"),
    path("api/reports/census/", CensusView.as_view(), name="census"),
    path("api-auth/", include("rest_framework.urls")),
]
