from django.contrib import admin
from django.urls import path, include
from leads_app import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("leads_app.urls")),
    path("lead/<int:lead_id>/update/", views.update_status, name="update_status"),
]

