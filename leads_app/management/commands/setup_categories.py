from django.core.management.base import BaseCommand
from leads_app.models import ServiceCategory

class Command(BaseCommand):
    help = "Create default service categories: RO, PACKAGING, LAB, OTHER"
    def handle(self, *args, **kwargs):
        data = [("RO","RO"),("PACKAGING","Packaging"),("LAB","Lab"),("OTHER","Other")]
        n=0
        for code,name in data:
            _,created = ServiceCategory.objects.get_or_create(code=code, defaults={"name":name})
            n += int(created)
        self.stdout.write(self.style.SUCCESS(f"Service categories ready (created: {n})."))
