# Copyright (c) 2026 Belfry project
# All Rights Reserved.

from django.core.management.base import BaseCommand

from awx.main.models import Credential
from awx.main.utils.external_credentials import AMBIENT_IDENTITY_CHECKS, allowed_origins, ambient_identity_description, normalize_origin


class Command(BaseCommand):
    """List external credentials that authenticate with the identity of the Belfry pod itself.

    Such lookups only work for addresses in the setting CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST. Review the list, then add the addresses
    you trust. No secret values are read or printed.
    """

    help = 'List external credentials that use the identity of the Belfry pod (Kubernetes service account, managed identity) and their address.'

    def handle(self, *args, **options):
        allowed = allowed_origins()
        rows = []
        for credential in Credential.objects.filter(credential_type__kind='external', credential_type__namespace__in=list(AMBIENT_IDENTITY_CHECKS)):
            # Secret inputs are only tested for presence: the stored value is encrypted and never decrypted here.
            kwargs = {name: bool(value) for name, value in credential.inputs.items()}
            what = ambient_identity_description(credential.credential_type.namespace, kwargs)
            if what is None:
                continue
            url = credential.inputs.get('url')
            origin = normalize_origin(url)
            status = 'allowed' if origin in allowed else 'not allowed'
            shown = '{}://{}:{}'.format(*origin) if origin else '(not a plain http(s) URL)'
            owner = credential.organization.name if credential.organization_id else 'personal'
            rows.append((credential.pk, credential.name, credential.credential_type.name, owner, shown, status, input_sources(credential)))
        if not rows:
            self.stdout.write('No external credential uses the identity of the Belfry pod.')
            return
        self.stdout.write('id\tname\ttype\torganization\taddress\tstatus\tused by input sources')
        for row in rows:
            self.stdout.write('\t'.join(str(item) for item in row))
        pending = sorted({row[4] for row in rows if row[5] == 'not allowed' and row[4].startswith('http')})
        if pending:
            self.stdout.write('')
            self.stdout.write('To allow the addresses you trust, add them to CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST (Settings, System):')
            for address in pending:
                self.stdout.write('  ' + address)


def input_sources(credential):
    return credential.target_input_sources.count()
