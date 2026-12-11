from django.core.management.base import BaseCommand

from colony.models import Lab
from colony.rules import run_rules


class Command(BaseCommand):
    help = "Evaluate alert rules for every lab and sync tasks. Schedule daily."

    def handle(self, *args, **options):
        for lab in Lab.objects.all():
            self.stdout.write(f"{lab}: {run_rules(lab)}")
