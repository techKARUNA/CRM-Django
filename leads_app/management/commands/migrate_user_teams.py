from django.core.management.base import BaseCommand
from leads_app.models import UserProfile

class Command(BaseCommand):
    help = "Copy legacy single team to M2M teams"
    def handle(self, *args, **kwargs):
        n=0
        for up in UserProfile.objects.all():
            # if you still have legacy 'team' attr temporarily:
            if hasattr(up, "team") and up.team_id:
                up.teams.add(up.team_id)
                n+=1
        self.stdout.write(self.style.SUCCESS(f"Migrated {n} profiles."))
