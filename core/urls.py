from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health_check, name="health_check"),
    path("metadata/", views.metadata, name="request-metadata"),
    path("requests/", views.request_list, name="request-list-create"),
    path("requests/quote/", views.request_quote, name="request-quote"),
    path("requests/<int:pk>/", views.request_detail, name="request-detail"),
    path("requests/<int:pk>/transition/", views.request_transition, name="request-transition"),
]
