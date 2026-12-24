from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from ansible_base.oauth2_provider.models import OAuth2AccessToken

from awx.main.utils.api_tokens import record_token_activity

User = get_user_model()


class Command(BaseCommand):
    """Revoke API tokens of one user, or of all users. Nothing about the token values is printed."""

    help = 'Revokes API tokens: those of the user given with --user, or all of them when no user is given.'

    def add_arguments(self, parser):
        parser.add_argument('--user', dest='user', type=str, help='revoke the tokens of this username only')

    def handle(self, *args, **options):
        tokens = OAuth2AccessToken.objects.all()
        if options['user']:
            try:
                user = User.objects.get(username=options['user'])
            except User.DoesNotExist:
                raise CommandError('A user with that username does not exist.')
            tokens = tokens.filter(user=user)
        count = 0
        for token in tokens.select_related('user'):
            record_token_activity('delete', token, changes={'revoked_by': 'awx-manage revoke_oauth2_tokens'})
            token.delete()
            count += 1
        self.stdout.write('revoked {} token(s)'.format(count))
