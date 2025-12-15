from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group

class Command(BaseCommand):
    help = "Create default groups"
    def handle(self, *args, **kwargs):
        for g in ["ADMIN","CRM_EXEC","SERVICE_MANAGER"]:
            Group.objects.get_or_create(name=g)
        self.stdout.write(self.style.SUCCESS("Groups created/ensured."))
