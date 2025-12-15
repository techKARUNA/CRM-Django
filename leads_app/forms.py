from django import forms
from django.contrib.auth.models import User
from .models import ServiceRequest, UserProfile, Team, ServiceCategory

class ServiceRequestForm(forms.ModelForm):
    class Meta:
        model = ServiceRequest
        fields = ["FORMAT_NO","client_name","client_mobile","zone","call_type",
                  "customer_type","machine","machine_details","assigned_to",
                  "issue","remarks","deadline","file"]
        widgets = {"deadline": forms.DateInput(attrs={"type":"date"}),
                   "machine_details": forms.Textarea(attrs={"rows":3}),
                   "remarks": forms.Textarea(attrs={"rows":3})}

    FORMAT_NO = forms.CharField(label="Format No.")
    zone = forms.ModelChoiceField(label="Zone", queryset=Team.objects.all(), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        sm_users = User.objects.filter(userprofile__role="SERVICE_MANAGER", is_active=True).distinct()
        self.fields["assigned_to"] = forms.ModelChoiceField(
            label="Allot to", queryset=sm_users, required=False
        )

    def clean(self):
        cleaned = super().clean()
        assignee = cleaned.get("assigned_to")
        mach = cleaned.get("machine")
        if assignee:
            cat_code = {"RO":"RO","PKG":"PKG","LAB":"LAB","OTH":"OTH"}[mach]
            ok = ServiceCategory.objects.filter(
                code=cat_code, service_managers__user=assignee
            ).exists()
            if not ok:
                self.add_error("assigned_to", "Selected user is not a Service Manager for this machine category.")
        return cleaned
