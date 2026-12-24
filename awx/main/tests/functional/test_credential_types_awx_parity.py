"""Every credential type, external lookup and inventory source that AWX 24.6.1 offered must still exist in Belfry and inject the same.

The baseline in awx/main/tests/data/awx_24_6_1_credentials.json was produced from the AWX 24.6.1 sources: type definitions and field ids, the lookup plugins,
and the environment variables, files and extra vars that its CredentialType.inject_credential injects for deterministic sample inputs.
The tests run with the real product name (no patching): a feature switch on the product name once emptied aws, azure_rm, vmware and every lookup.
"""

import json
import os
import pathlib
import tempfile
from types import SimpleNamespace
from unittest import mock

import pytest

from awx.main.models import Credential, CredentialInputSource, CredentialType, InventorySource
from awx.main.models.credential import ManagedCredentialType, load_credentials
from awx.main.utils.encryption import encrypt_field

BASELINE = json.loads((pathlib.Path(__file__).parent.parent / 'data' / 'awx_24_6_1_credentials.json').read_text())

# Deliberate differences from AWX 24.6.1: {namespace: {env var: reason}}. Anything not listed here must be identical.
# They are additions made upstream after AWX 24.6.1 (new collection variable names, service-account login for Insights); nothing of AWX 24.6.1 is removed.
EXPLAINED_ENV_ADDITIONS = {
    'controller': {'AAP_HOSTNAME', 'AAP_USERNAME', 'AAP_PASSWORD', 'AAP_TOKEN', 'AAP_VALIDATE_CERTS', 'AAP_REQUEST_TIMEOUT', 'CONTROLLER_REQUEST_TIMEOUT'},
    'insights': {'INSIGHTS_CLIENT_ID', 'INSIGHTS_CLIENT_SECRET'},
}
EXPLAINED_EXTRA_FIELDS = {'controller': {'request_timeout'}, 'insights': {'client_id', 'client_secret'}}  # fields added to an AWX 24.6.1 type
EXPLAINED_EXTRA_VARS_FILE = {'controller', 'insights'}  # extra_vars file (-e @file) added to these types


def _snapshot(env, args, private_data_dir):
    def sub(v):
        if isinstance(v, str) and v.startswith('/runner/'):  # in-container path of a file in private_data_dir
            return 'FILE<<' + pathlib.Path(private_data_dir, v[len('/runner/') :]).read_text() + '>>'
        if isinstance(v, str) and v.startswith(private_data_dir):
            return 'FILE<<' + pathlib.Path(v).read_text() + '>>'
        return v

    return {k: sub(v) for k, v in sorted(env.items())}, [sub(a[1:]) if a.startswith('@') else a for a in args]


@pytest.fixture
def real_registry():
    # The registry must be what production builds, not what an earlier test left behind.
    load_credentials()
    return ManagedCredentialType.registry


@pytest.mark.parametrize('namespace', sorted(BASELINE['types']))
def test_managed_type_exists_with_same_fields(real_registry, namespace):
    awx = BASELINE['types'][namespace]
    native = real_registry[namespace]
    assert (native.name, native.kind) == (awx['name'], awx['kind'])
    fields = {f['id']: f for f in native.inputs.get('fields', [])}
    for field in awx['fields']:
        assert field['id'] in fields, f'{namespace}: field {field["id"]} of AWX 24.6.1 is missing'
        assert bool(fields[field['id']].get('secret')) == field['secret'], f'{namespace}.{field["id"]}: secret flag changed'
        assert fields[field['id']]['type'] == field['type']
    extra = set(fields) - {f['id'] for f in awx['fields']}
    assert extra <= EXPLAINED_EXTRA_FIELDS.get(namespace, set()), f'{namespace}: unexplained new fields {extra}'


@pytest.mark.parametrize('namespace', sorted(BASELINE['lookups']))
def test_external_lookup_exists(real_registry, namespace):
    awx = BASELINE['lookups'][namespace]
    native = real_registry[namespace]
    assert native.kind == 'external'
    assert native.name == awx['name'], 'a renamed lookup would not match the credential type row of an existing installation'
    assert callable(native.backend)
    for key, awx_fields in (('fields', awx['fields']), ('metadata', awx['metadata'])):
        have = {f['id']: f for f in native.inputs.get(key, [])}
        for field in awx_fields:
            assert field['id'] in have, f'{namespace}: {key} field {field["id"]} is missing'
            assert bool(have[field['id']].get('secret')) == field['secret']


def test_every_awx_inventory_source_has_an_injector():
    # The inventory plugin names must also stay those of AWX 24.6.1 (awx.awx.tower, theforeman.foreman.foreman, ...): the 'inventory.supported'
    # entry points of the same names point at Red Hat collections that Belfry's execution environment does not contain.
    missing = [s for s in BASELINE['inventory_sources'] if s not in ('file', 'scm') and s not in InventorySource.injectors]
    assert not missing, f'inventory sources of AWX 24.6.1 without injector: {missing}'


def _make_credential(ct, inputs):
    return Credential.objects.get(pk=Credential.objects.create(name=f'parity-{ct.namespace}', credential_type=ct, inputs=inputs).pk)


def _inject(credential):
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'env'))
        env, safe_env, args = {}, {}, []
        credential.credential_type.inject_credential(credential, env, safe_env, args, d)
        return (*_snapshot(env, args, d), safe_env)


@pytest.mark.django_db
@pytest.mark.parametrize('namespace', sorted(BASELINE['types']))
def test_injection_matches_awx(real_registry, namespace):
    CredentialType.setup_tower_managed_defaults(lock=False)
    awx = BASELINE['types'][namespace]
    ct = CredentialType.objects.get(namespace=namespace, managed=True)
    env, args, safe_env = _inject(_make_credential(ct, awx['sample_inputs']))
    if os.environ.get('BELFRY_PARITY_DUMP'):  # used to build the comparison table in the pull request
        with open(os.environ['BELFRY_PARITY_DUMP'], 'a') as f:
            f.write(json.dumps({'namespace': namespace, 'env': env, 'args': args}, sort_keys=True) + '\n')
    added = {k for k in env if k not in awx['env']}
    assert added <= EXPLAINED_ENV_ADDITIONS.get(namespace, set()), f'{namespace}: unexplained extra variables {added}'
    for key, value in awx['env'].items():
        assert env.get(key) == value, f'{namespace}: {key} differs from AWX 24.6.1'
    assert namespace in EXPLAINED_EXTRA_VARS_FILE or args == awx['args']
    for key in [k for k, v in env.items() if v]:  # secrets must never end up in the stored job_env
        if any(w in key.upper() for w in ('KEY', 'SECRET', 'PASS', 'TOKEN')) and key != 'AWS_ACCESS_KEY_ID':
            assert safe_env.get(key, '**********') == '**********', f'{namespace}: {key} would be stored unmasked'


def _awx_style_credential(ct, inputs):
    """A credential row as AWX 24.6.1 stored it: secret inputs encrypted with the same $encrypted$ format, written without going through the model."""
    secret = set(ct.secret_fields)
    row = Credential.objects.create(name=f'migrated-{ct.namespace}', credential_type=ct, inputs={})
    stored = {k: (encrypt_field(SimpleNamespace(pk=row.pk, inputs={k: v}), k) if k in secret else v) for k, v in inputs.items()}
    Credential.objects.filter(pk=row.pk).update(inputs=stored)
    return Credential.objects.get(pk=row.pk)


@pytest.mark.django_db
def test_rows_left_by_old_releases_work_after_startup(real_registry):
    """Installations from AWX 24.6.1, or Belfry 1.0 to 1.3.2, hold rows with empty inputs/injectors and the namespace; startup re-registers them."""
    for ns, awx in list(BASELINE['types'].items()) + [(ns, {'name': v['name'], 'kind': 'external'}) for ns, v in BASELINE['lookups'].items()]:
        CredentialType.objects.create(name=awx['name'], kind=awx['kind'], namespace=ns, managed=True, inputs={}, injectors={})
    before = CredentialType.objects.count()
    CredentialType.setup_tower_managed_defaults(lock=False)
    created = set(CredentialType.objects.values_list('namespace', flat=True)) - set(BASELINE['types']) - set(BASELINE['lookups'])
    assert CredentialType.objects.count() - before == len(created), 'startup must reuse the existing rows of AWX types instead of duplicating them'
    for ns, awx in BASELINE['types'].items():
        ct = CredentialType.objects.get(namespace=ns, managed=True)
        assert ct.inputs, f'{ns}: inputs are not restored on the existing row'
        env, args, _ = _inject(_awx_style_credential(ct, awx['sample_inputs']))
        for key, value in awx['env'].items():
            assert env.get(key) == value, f'{ns}: {key} differs after upgrade for a credential saved the AWX way'
        assert ns in EXPLAINED_EXTRA_VARS_FILE or args == awx['args'], ns
    for ns in BASELINE['lookups']:
        assert CredentialType.objects.get(namespace=ns, managed=True).kind == 'external'


@pytest.mark.django_db
def test_input_source_of_a_migrated_credential_resolves(real_registry):
    """A credential field linked to an external lookup is resolved through the registered backend."""
    CredentialType.setup_tower_managed_defaults(lock=False)
    vault = CredentialType.objects.get(namespace='hashivault_kv', managed=True)
    lookup = Credential.objects.create(name='lookup', credential_type=vault, inputs={'url': 'https://vault.invalid', 'token': 'tok'})
    machine = CredentialType.objects.get(namespace='aws', managed=True)
    target = Credential.objects.create(name='target', credential_type=machine, inputs={'username': 'AKIA'})
    CredentialInputSource.objects.create(
        target_credential=target, source_credential=lookup, input_field_name='password', metadata={'secret_path': '/secret/x', 'secret_key': 'k'}
    )
    backend = mock.Mock(return_value='resolved-secret')

    def really_dynamic(self):  # the test suite replaces Credential.dynamic_input_fields by an empty list for all tests
        return [obj.input_field_name for obj in self.input_sources.all()] if self.id else []

    with (
        mock.patch.object(ManagedCredentialType.registry['hashivault_kv'], 'backend', backend),
        mock.patch.object(Credential, 'dynamic_input_fields', new=property(really_dynamic)),
    ):
        target = Credential.objects.get(pk=target.pk)
        env, _, _ = _inject(target)
    assert env['AWS_SECRET_ACCESS_KEY'] == 'resolved-secret'
    assert backend.call_args.kwargs['url'] == 'https://vault.invalid' and backend.call_args.kwargs['token'] == 'tok'
