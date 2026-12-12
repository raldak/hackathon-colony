"""Paging for the API.

The default page of 100 is right for a screen. A printed sheet is the exception: somebody walking
a rack wants every animal on the list, not the first hundred and a "next" link they cannot click
on paper. So the page size can be asked for, up to a ceiling.

The ceiling is not a formality. Without one, `?page_size=100000` is a way to make the server
serialize the whole colony on demand, and the print sheets need hundreds, not hundreds of
thousands.
"""

from __future__ import annotations

from rest_framework.pagination import PageNumberPagination


class Pages(PageNumberPagination):
    page_size_query_param = "page_size"
    max_page_size = 1000
