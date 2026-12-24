"""Probe the newest local worker instance, never another healthy replica."""
import json
from uuid import UUID
from django.core.management.base import BaseCommand, CommandError
from edm.core.worker_health import probe, SERVICES


class Command(BaseCommand):
    help = 'Check one local worker or an explicitly selected instance; reads diagnostics only.'

    def add_arguments(self, parser):
        parser.add_argument('--service', choices=SERVICES, required=True)
        parser.add_argument('--instance', type=UUID)

    def handle(self, *args, **options):
        try:
            result = probe(options['service'], instance=options.get('instance'))
        except Exception:
            raise CommandError('worker_health_unavailable') from None
        self.stdout.write(json.dumps(result))
        if not result['healthy']:
            raise CommandError('worker_not_available')
