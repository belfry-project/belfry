from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils.timezone import now

from ansible_base.oauth2_provider.models import OAuth2AccessToken
from oauthlib.common import generate_token

from awx.main.utils.api_tokens import record_token_activity

User = get_user_model()


class Command(BaseCommand):
    """Create an API token for a user, for example for a service account. The token is printed once, to stdout, and nowhere else."""

    help = 'Creates an API token for a user and prints it. It is not stored in a readable form and can not be shown again.'

    def add_arguments(self, parser):
        parser.add_argument('--user', dest='user', type=str, help='username the token is for')
        parser.add_argument('--scope', dest='scope', type=str, default='write', choices=['read', 'write'])
        parser.add_argument('--description', dest='description', type=str, default='')

    def handle(self, *args, **options):
        if not options['user']:
            raise CommandError('Username not supplied. Usage: create_oauth2_token --user=username.')
        try:
            user = User.objects.get(username=options['user'])
        except User.DoesNotExist:
            raise CommandError('The user does not exist.')
        plain = generate_token()
        token = OAuth2AccessToken.objects.create(
            user=user,
            token=plain,
            scope=options['scope'],
            description=options['description'],
            expires=now() + timedelta(seconds=settings.API_TOKEN_EXPIRE_SECONDS),
        )
        record_token_activity('create', token, changes={'created_by': 'awx-manage create_oauth2_token'})
        self.stdout.write(plain)
