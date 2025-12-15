from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver

# ===== Master =====
class Team(models.Model):
    name = models.CharField(max_length=100, unique=True)
    def __str__(self): return self.name

class ServiceCategory(models.Model):
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=64)
    def __str__(self): return self.name

class UserProfile(models.Model):
    ROLE_CHOICES = (("CRM_EXEC","CRM_EXEC"), ("SERVICE_MANAGER","SERVICE_MANAGER"),("QUOTATION", "QUOTATION"),("CEM","CEM"),("ADMIN_TEAM", "ADMIN_TEAM"), ("ADMIN","ADMIN"))
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    teams = models.ManyToManyField("Team", blank=True)
    sm_categories = models.ManyToManyField(ServiceCategory, blank=True, related_name="service_managers") 

class ServiceRequest(models.Model):
    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("UNDER PROCESS", "Under Process"),
        ("HOLD", "Hold"),
        ("DONE", "Done"),
        ("CANCEL", "Cancel"),
    ]
    MACH_RO, MACH_PACK, MACH_LAB, MACH_OTHER = "RO","PKG","LAB","OTH"
    MACH_CHOICES = [(MACH_RO,"Ro"),(MACH_PACK,"Packaging"),(MACH_LAB,"Lab"),(MACH_OTHER,"Other")]

    FORMAT_NO = models.CharField(max_length=50)
    lead = models.ForeignKey("Lead", on_delete=models.CASCADE, related_name="service_requests")
    client_name = models.CharField(max_length=200)
    client_mobile = models.CharField(max_length=50, blank=True, default="")
    zone = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True)
    call_type = models.CharField(max_length=3, choices=[("IN","In coming"),("OUT","Out going")])
    customer_type = models.CharField(max_length=2, choices=[("W","Warranty"),("NW","Non Warranty")])
    machine = models.CharField(max_length=4, choices=MACH_CHOICES)
    machine_details = models.TextField()
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="sr_created")
    assigned_to = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="sr_assigned")  # <-- target SM
    issue = models.CharField(max_length=255, blank=True)
    remarks = models.TextField(blank=True)
    deadline = models.DateField()
    file = models.FileField(upload_to="sr_attachments/", null=True, blank=True)         
    crm_file = models.FileField(upload_to="sr_attachments_crm/", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="PENDING")
    crm_name = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    allot_username = models.CharField(max_length=255, blank=True, null=True)

# ===== Lead (Google Sheet) =====
class Lead(models.Model):
    team       = models.ForeignKey(Team, null=True, blank=True, on_delete=models.SET_NULL)
    enq_no     = models.CharField(max_length=64, unique=True)
    name       = models.CharField(max_length=200, blank=True)
    address    = models.CharField(max_length=255, blank=True)
    city       = models.CharField(max_length=128, blank=True)
    district   = models.CharField(max_length=128, blank=True)
    state      = models.CharField(max_length=128, blank=True)
    mobile     = models.CharField(max_length=50, blank=True, default="")


    date_raw   = models.CharField(max_length=64, blank=True)
    disp_date  = models.DateField(null=True, blank=True)
    month_year = models.CharField(max_length=32, blank=True)
    total_year = models.CharField(max_length=32, blank=True)

    type       = models.CharField(max_length=64, blank=True)
    capacity   = models.CharField(max_length=64, blank=True, null=True)
    mwp        = models.CharField(max_length=64, blank=True, null=True)

    # scope flags
    lab            = models.CharField(max_length=64,  blank=True, null=True)
    jar            = models.CharField(max_length=64,  blank=True, null=True)
    pouch          = models.CharField(max_length=64,  blank=True, null=True)
    blow           = models.CharField(max_length=64,  blank=True, null=True)
    bottle         = models.CharField(max_length=64,  blank=True, null=True)
    batch          = models.CharField(max_length=64,  blank=True, null=True)
    labeling       = models.CharField(max_length=64,  blank=True, null=True)
    bulk           = models.CharField(max_length=64,  blank=True, null=True)
    glass          = models.CharField(max_length=64,  blank=True, null=True)
    chiller        = models.CharField(max_length=64,  blank=True, null=True)
    soda           = models.CharField(max_length=64,  blank=True, null=True)
    alkaline       = models.CharField(max_length=64,  blank=True, null=True)
    vat            = models.CharField(max_length=64,  blank=True, null=True)
    complimentary  = models.CharField(max_length=64,  blank=True, null=True)
    added          = models.CharField(max_length=64,  blank=True, null=True)
    flavour        = models.CharField(max_length=64,  blank=True, null=True)
    bottle_die     = models.CharField(max_length=64,  blank=True, null=True)
    raw_material   = models.CharField(max_length=64,  blank=True, null=True)
    battery_coolant= models.CharField(max_length=64,  blank=True, null=True)
    ro             = models.CharField(max_length=64,  blank=True, null=True)
    softener       = models.CharField(max_length=64,  blank=True, null=True)
    dm             = models.CharField(max_length=64,  blank=True, null=True)
    mb             = models.CharField(max_length=64,  blank=True, null=True)
    stp            = models.CharField(max_length=64,  blank=True, null=True)
    swimming       = models.CharField(max_length=64,  blank=True, null=True)
    filtration     = models.CharField(max_length=64,  blank=True, null=True)
    uv             = models.CharField(max_length=64,  blank=True, null=True)
    irone          = models.CharField(max_length=64,  blank=True, null=True)
    edi            = models.CharField(max_length=64,  blank=True, null=True)
    other          = models.CharField(max_length=128, blank=True, null=True)

    status     = models.CharField(max_length=32, default="NEW", db_index=True)
    sheet_etag = models.CharField(max_length=64, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self): return f"{self.enq_no} - {self.name or ''}"

# ===== Interactions =====
class Interaction(models.Model):
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="interactions")
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    remarks = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

# ===== Spare QTN Request (NEW MODEL) =====

class SpareQtnRequest(models.Model):
    CATEGORY_CHOICES = [
        ("RO", "RO / WTP"),
        ("PACKAGING", "Packaging"),
        ("LAB", "Lab"),
    ]

    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    ]

    # Lead for which CRM raises Spare QTN
    lead = models.ForeignKey(
        Lead,
        on_delete=models.CASCADE,
        related_name="spare_qtn_requests"
    )

    # Category selected by CRM
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)

    # Status updated by Service Manager
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING"
    )

    # CRM user who created the request
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="spare_qtn_created"
    )

    # Auto-selected Service Manager
    manager = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="spare_qtn_managed"
    )

    # Last remark by CRM or Manager
    last_remark = models.TextField(blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"SpareQtn({self.lead.enq_no} / {self.category} / {self.status})"
    
class FollowupEntry(models.Model):
    """
    Per-user daily followup summary.
    One row per user + date (enforced by unique_together).
    """
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="followup_entries",
    )
    date = models.DateField()

    total_call = models.PositiveIntegerField(default=0)
    call_hr    = models.PositiveIntegerField(default=0)
    call_min   = models.PositiveIntegerField(default=0)
    call_sec   = models.PositiveIntegerField(default=0)

    attachment = models.FileField(
        upload_to="crm_followup/",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-created_at"]
        unique_together = ("user", "date")

    def __str__(self):
        return f"{self.user.username} – {self.date}"


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(user=instance, role="CRM_EXEC")
    


