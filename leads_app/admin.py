from django.contrib import admin
from django.contrib.auth.models import User
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import Team, ServiceCategory, UserProfile, Lead, Interaction, SpareQtnRequest, FollowupEntry
from django.contrib import admin

admin.site.site_header = "INDIAN ION EXCHANGE & CHEMICALS LTD ADMIN"
admin.site.site_title = "IIECL Admin Panel"
admin.site.index_title = "Welcome to IIECL Admin Dashboard"


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    fk_name = "user"
    extra = 0
    fields = ("role","teams","sm_categories")
    filter_horizontal = ("teams","sm_categories")

class UserAdmin(BaseUserAdmin):
    inlines = (UserProfileInline,)
    list_display = ("username","email","is_staff","get_role","get_teams","get_cats")
    def get_role(self, obj):
        up = getattr(obj, "userprofile", None)
        return up.role if up else ""
    def get_teams(self, obj):
        up = getattr(obj, "userprofile", None)
        return ", ".join(t.name for t in up.teams.all()) if up else ""
    def get_cats(self, obj):
        up = getattr(obj, "userprofile", None)
        return ", ".join(c.code for c in up.sm_categories.all()) if up else ""
    get_role.short_description = "Role"
    get_teams.short_description = "Teams"
    get_cats.short_description = "SM Cats"

admin.site.unregister(User)
admin.site.register(User, UserAdmin)

@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("id","name")
    search_fields = ("name",)

@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ("code","name")
    search_fields = ("code","name")

@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ("enq_no","team","name","city","state","mobile","disp_date","status")
    list_filter  = ("team","state","status")
    search_fields = ("enq_no","name","mobile","city","state")

@admin.register(Interaction)
class InteractionAdmin(admin.ModelAdmin):
    list_display = ("lead","created_by","timestamp")

@admin.register(SpareQtnRequest)
class SpareQtnRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "lead", "category", "status", "created_by", "manager", "created_at")
    list_filter = ("category", "status", "manager")
    search_fields = ("lead__enq_no", "lead__name", "lead__mobile")

@admin.register(FollowupEntry)
class FollowupEntryAdmin(admin.ModelAdmin):
    list_display = ("user", "date", "total_call", "call_hr", "call_min", "call_sec", "created_at")
    list_filter = ("user", "date")
    search_fields = ("user__username", "user__first_name", "user__last_name")


