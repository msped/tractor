"""
URL configuration for backend project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path

from .views import MediaServeView

urlpatterns = [
    path("admin/", admin.site.urls),
    # Django's own auth/token/api-key endpoints. Deliberately NOT under
    # /api/auth/ — that prefix belongs exclusively to better-auth (Next.js), so
    # nginx and the dev proxy can route /api/auth/* to the frontend with a
    # single rule and everything else under /api/ to Django.
    path("api/account/", include("authentication.urls")),
    path("api/", include("cases.urls")),
    path("api/", include("detection.urls")),
    path("api/", include("training.urls")),
    path("api/", include("evaluation.urls")),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL, document_root=settings.MEDIA_ROOT
    )
else:
    # Authenticated media serving — nginx proxies /media/ to the backend,
    # and Django does not serve MEDIA_URL itself when DEBUG is off.
    urlpatterns += [
        re_path(
            r"^media/(?P<path>.*)$",
            MediaServeView.as_view(),
            name="media-serve",
        )
    ]
