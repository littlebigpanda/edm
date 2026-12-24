import json

from django.core.management.base import BaseCommand, CommandError
from edm.core.issue_due_notices import run_due


class Command(BaseCommand):
    help = 'Scan one bounded page of due drawing issues; internal notices only.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=100)
        parser.add_argument('--after', default=None)

    def handle(self, *args, **options):
        try:
            result = run_due(limit=options['limit'], after=options['after'])
        except ValueError as error:
            raise CommandError(str(error))
        self.stdout.write(json.dumps(result, ensure_ascii=False))
        if result['errors']:
            raise CommandError('Some issue notices could not be created; see issue IDs and error types above.')
