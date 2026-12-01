from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from core.views import workspace


urlpatterns = [
    path("", workspace, name="workspace"),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("requests/new/", workspace, {"mode": "new"}, name="request-new"),
    path("requests/<int:pk>/", workspace, {"mode": "detail"}, name="request-page"),
    path("requests/<int:pk>/edit/", workspace, {"mode": "edit"}, name="request-edit"),
    path("admin/", admin.site.urls),
    path("api/", include("core.urls")),
]
