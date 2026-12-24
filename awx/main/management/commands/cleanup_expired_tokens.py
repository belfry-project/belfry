from django.core.management.base import BaseCommand

from awx.main.utils.api_tokens import EXPIRED_TOKEN_GRACE, delete_expired_tokens


class Command(BaseCommand):
    help = 'Remove API tokens that expired more than a number of days ago (they are refused as soon as they expire, whether or not this runs).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--days', type=int, default=EXPIRED_TOKEN_GRACE.days, help='Remove tokens that expired more than this many days ago (default %(default)s)'
        )

    def handle(self, *args, **options):
        from datetime import timedelta

        removed = delete_expired_tokens(timedelta(days=options['days']))
        self.stdout.write(f'Expired API tokens removed: {removed}')
