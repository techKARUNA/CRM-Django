from django.urls import path
from . import views
from django.conf import settings
from django.conf.urls.static import static

from django.urls import path
from . import views

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),

    path("", views.crm_dashboard, name="crm_dashboard"),

    path("qr/", views.qreq_dashboard, name="qreq_dashboard"),

    path("sm/", views.sm_dashboard, name="sm_dashboard"),

    path("lead/<int:lead_id>/service-request/",
         views.service_request_create,
         name="service_request_create"),

    path("lead/<int:lead_id>/scope/",
         views.lead_scope,
         name="lead_scope"),

    path("lead/<int:lead_id>/update/",
         views.update_status,
         name="update_status"),

    path("lead/<int:lead_id>/escalate/",
         views.escalate_lead,
         name="escalate_lead"),
          
    path("adminteam/dashboard/", views.adminteam_dashboard, name="adminteam_dashboard"),

    path("lead/<int:lead_id>/spare-qtn/create/",   views.create_spare_qtn,     name="create_spare_qtn"),
    path("lead/<int:lead_id>/spare-qtn/decision/", views.spare_qtn_decision,   name="spare_qtn_decision"),  

    path("followup/save/",      views.followup_entry,     name="followup_entry"),
    path("followup/dashboard/", views.followup_dashboard, name="followup_dashboard"),
    path("followup/pdf/",       views.followup_pdf,       name="followup_pdf"),
    path("adminteam/new-enquiry/export/", views.export_new_enq_excel, name="export_new_enq_excel"),
    path("cem/dashboard/", views.cem_dashboard, name="cem_dashboard"),

]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
