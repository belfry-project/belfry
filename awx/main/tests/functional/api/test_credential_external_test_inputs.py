"""The credential test endpoints only send stored secrets with the stored connection inputs, and the identity of the Belfry pod itself
only goes to addresses that an administrator allowed."""

from unittest import mock

import pytest
from django.test import override_settings

from awx.api.versioning import reverse
from awx.main.models import Credential, CredentialType
from awx.main.models.credential import CredentialInputSource
from awx.main.utils.external_credentials import AmbientIdentityNotAllowed, check_ambient_identity, normalize_origin

VAULT_INPUTS = {
    'fields': [
        {'id': 'url', 'label': 'Server URL', 'type': 'string'},
        {'id': 'token', 'label': 'Token', 'type': 'string', 'secret': True},
        {'id': 'kubernetes_role', 'label': 'Kubernetes role', 'type': 'string'},
    ],
    'metadata': [{'id': 'secret_path', 'label': 'Path', 'type': 'string'}, {'id': 'secret_key', 'label': 'Key', 'type': 'string'}],
    'required': ['url'],
}
STORED = {'url': 'https://vault.example.com:8200', 'token': 'stored-token-value', 'kubernetes_role': ''}


@pytest.fixture
def backend():
    return mock.MagicMock(return_value='secret')


@pytest.fixture
def vault_type(backend):
    plugin = mock.MagicMock()
    plugin.backend = backend
    with mock.patch('awx.main.models.credential.CredentialType.plugin', new_callable=mock.PropertyMock, return_value=plugin):
        ct = CredentialType(kind='external', managed=True, namespace='hashivault_kv', name='Vault test type', inputs=VAULT_INPUTS)
        ct.save()
        yield ct


@pytest.fixture
def vault_credential(vault_type, organization):
    return Credential.objects.create(credential_type=vault_type, name='vault-cred', organization=organization, inputs=dict(STORED))


def endpoint(credential):
    return reverse('api:credential_external_test', kwargs={'pk': credential.pk})


def sent(backend):
    assert backend.call_count == 1, backend.call_args_list
    return backend.call_args.kwargs


@pytest.fixture
def user_with_use(alice, vault_credential):
    vault_credential.use_role.members.add(alice)
    return alice


@pytest.mark.django_db
class TestUseHolder:
    def test_plain_test_uses_stored_data(self, post, user_with_use, vault_credential, backend):
        r = post(endpoint(vault_credential), {'metadata': {'secret_path': '/secret/x', 'secret_key': 'k'}}, user_with_use)
        assert r.status_code == 202
        kwargs = sent(backend)
        assert kwargs['url'] == STORED['url'] and kwargs['token'] == STORED['token'] and kwargs['secret_path'] == '/secret/x'

    def test_unchanged_inputs_are_accepted(self, post, user_with_use, vault_credential, backend):
        data = {'inputs': {'url': STORED['url'], 'token': '$encrypted$'}, 'metadata': {'secret_path': 'p'}}
        assert post(endpoint(vault_credential), data, user_with_use).status_code == 202

    def test_other_url_is_refused(self, post, user_with_use, vault_credential, backend):
        r = post(endpoint(vault_credential), {'inputs': {'url': 'https://other.example/'}, 'metadata': {'secret_path': 'p'}}, user_with_use)
        assert r.status_code == 403
        backend.assert_not_called()

    def test_own_secret_is_refused(self, post, user_with_use, vault_credential, backend):
        r = post(endpoint(vault_credential), {'inputs': {'token': 'mine'}}, user_with_use)
        assert r.status_code == 403
        backend.assert_not_called()

    @pytest.mark.parametrize('key', ['url', 'token', 'kubernetes_role'])
    def test_metadata_cannot_override_an_input(self, post, user_with_use, vault_credential, backend, key):
        r = post(endpoint(vault_credential), {'metadata': {key: 'https://other.example/'}}, user_with_use)
        assert r.status_code == 400
        backend.assert_not_called()


@pytest.mark.django_db
class TestChangePermission:
    def test_other_url_needs_the_secrets_again(self, post, admin, vault_credential, backend):
        r = post(endpoint(vault_credential), {'inputs': {'url': 'https://other.example.com', 'token': '$encrypted$'}}, admin)
        assert r.status_code == 400
        assert 'token' in r.data['detail']
        backend.assert_not_called()

    def test_other_url_with_new_secret(self, post, admin, vault_credential, backend):
        r = post(endpoint(vault_credential), {'inputs': {'url': 'https://other.example.com', 'token': 'new-token'}}, admin)
        assert r.status_code == 202
        kwargs = sent(backend)
        assert kwargs['url'] == 'https://other.example.com' and kwargs['token'] == 'new-token'

    def test_new_secret_with_stored_url(self, post, admin, vault_credential, backend):
        r = post(endpoint(vault_credential), {'inputs': {'token': 'new-token'}}, admin)
        assert r.status_code == 202
        assert sent(backend)['token'] == 'new-token'

    def test_metadata_cannot_override_an_input(self, post, admin, vault_credential, backend):
        assert post(endpoint(vault_credential), {'metadata': {'url': 'https://other.example/'}}, admin).status_code == 400
        backend.assert_not_called()


@pytest.mark.django_db
class TestAmbientIdentity:
    def k8s_inputs(self, url):
        return {'inputs': {'url': url, 'token': '', 'kubernetes_role': 'r'}, 'metadata': {'secret_path': 'p'}}

    def test_test_endpoint_refuses_by_default(self, post, admin, vault_credential, backend):
        r = post(endpoint(vault_credential), self.k8s_inputs('https://other.example/'), admin)
        assert r.status_code == 400
        assert 'CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST' in r.data['detail']
        backend.assert_not_called()

    def test_test_endpoint_refuses_unlisted_address(self, post, admin, vault_credential, backend):
        with override_settings(CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST=['https://vault.example.com:8200']):
            r = post(endpoint(vault_credential), self.k8s_inputs('https://other.example/'), admin)
        assert r.status_code == 400
        backend.assert_not_called()

    def test_test_endpoint_allows_listed_address(self, post, admin, vault_credential, backend):
        with override_settings(CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST=['https://vault.example.com:8200']):
            r = post(endpoint(vault_credential), self.k8s_inputs('https://vault.example.com:8200/'), admin)
        assert r.status_code == 202

    def test_credential_type_test_endpoint(self, post, admin, vault_type, backend):
        url = reverse('api:credential_type_external_test', kwargs={'pk': vault_type.pk})
        r = post(url, self.k8s_inputs('https://other.example/'), admin)
        assert r.status_code == 400
        backend.assert_not_called()

    def test_credential_type_test_metadata_cannot_override_an_input(self, post, admin, vault_type, backend):
        url = reverse('api:credential_type_external_test', kwargs={'pk': vault_type.pk})
        r = post(url, {'inputs': {'url': 'https://vault.example.com:8200', 'token': 't'}, 'metadata': {'url': 'https://other.example/'}}, admin)
        assert r.status_code == 400
        backend.assert_not_called()

    def test_lookup_during_a_job_is_refused(self, vault_type, backend, organization):
        source = Credential.objects.create(
            credential_type=vault_type, name='k8s-vault', organization=organization, inputs={'url': 'https://other.example/', 'kubernetes_role': 'r'}
        )
        target_type = CredentialType.objects.create(
            kind='cloud', name='target', inputs={'fields': [{'id': 'secret', 'label': 's', 'type': 'string', 'secret': True}]}
        )
        target = Credential.objects.create(credential_type=target_type, name='target', organization=organization)
        isrc = CredentialInputSource.objects.create(
            target_credential=target, source_credential=source, input_field_name='secret', metadata={'secret_path': 'p'}
        )
        with pytest.raises(AmbientIdentityNotAllowed):
            isrc.get_input_value()
        backend.assert_not_called()
        with override_settings(CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST=['https://other.example']):
            assert isrc.get_input_value() == 'secret'


@pytest.mark.django_db
class TestCheckAmbientIdentity:
    def test_other_authentication_is_not_ambient(self):
        for kwargs in (
            {'url': 'https://x.example', 'token': 't', 'kubernetes_role': 'r'},
            {'url': 'https://x.example', 'username': 'u', 'password': 'p', 'kubernetes_role': 'r'},
            {'url': 'https://x.example', 'role_id': 'a', 'secret_id': 'b', 'kubernetes_role': 'r'},
            {'url': 'https://x.example'},
        ):
            check_ambient_identity('hashivault_kv', kwargs)
        check_ambient_identity('aim', {'url': 'https://x.example'})
        check_ambient_identity('azure_kv', {'url': 'https://x.vault.azure.net', 'tenant': 't', 'client': 'c', 'secret': 's'})

    def test_azure_managed_identity(self):
        with pytest.raises(AmbientIdentityNotAllowed):
            check_ambient_identity('azure_kv', {'url': 'https://x.vault.azure.net'})
        with override_settings(CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST=['https://x.vault.azure.net']):
            check_ambient_identity('azure_kv', {'url': 'https://x.vault.azure.net/'})

    @pytest.mark.parametrize(
        'url',
        [
            'https://vault.example.com:8200@other.example/',
            'https://other.example\\@vault.example.com:8200/',
            'https://vault.example.com:8200.other.example/',
            'http://vault.example.com:8200/',
            'https://vault.example.com:8201/',
            'https://vault.example.com:8200 @other.example',
            'https://vault.example.com:8200/\n',
            'file:///x',
            '',
            None,
        ],
    )
    def test_lookalike_addresses(self, url):
        with override_settings(CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST=['https://vault.example.com:8200']):
            with pytest.raises(AmbientIdentityNotAllowed):
                check_ambient_identity('hashivault_kv', {'url': url, 'kubernetes_role': 'r'})

    def test_normalize_origin(self):
        assert normalize_origin('HTTPS://Vault.Example.com./x') == ('https', 'vault.example.com', 443)
        assert normalize_origin('http://v:80') == ('http', 'v', 80)


class _Recorder:
    """Two local HTTP servers: the first answers every POST with a 307 to the second, which records what it receives."""

    def __enter__(self):
        import http.server
        import threading

        self.received = []
        received = self.received

        class Target(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.target = http.server.HTTPServer(('127.0.0.1', 0), Target)
        target_port = self.target.server_address[1]

        class Redirector(Target):
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length', 0)))
                self.send_response(307)
                self.send_header('Location', 'http://127.0.0.1:%d/login' % target_port)
                self.end_headers()

        self.redirector = http.server.HTTPServer(('127.0.0.1', 0), Redirector)
        self.threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in (self.target, self.redirector)]
        for t in self.threads:
            t.start()
        self.url = 'http://127.0.0.1:%d/' % self.redirector.server_address[1]
        return self

    def __exit__(self, *exc):
        for s in (self.target, self.redirector):
            s.shutdown()
            s.server_close()


@pytest.mark.django_db
def test_ambient_lookup_does_not_follow_a_redirect_to_another_origin():
    import requests

    from awx.main.utils.external_credentials import guarded_lookup

    kwargs = {'kubernetes_role': 'r'}
    with _Recorder() as rec:
        kwargs['url'] = rec.url
        with override_settings(CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST=[rec.url]):
            with guarded_lookup('hashivault_kv', kwargs):
                with pytest.raises(requests.exceptions.RequestException):
                    requests.Session().post(rec.url + 'login', json={'jwt': 'dummy'})
        assert rec.received == []
        # without a guarded ambient lookup requests behaves as before
        requests.Session().post(rec.url + 'login', json={'jwt': 'dummy'})
        assert rec.received != []


@pytest.mark.django_db
def test_list_ambient_credentials_command(vault_type, organization):
    from io import StringIO

    from django.core.management import call_command

    Credential.objects.create(
        credential_type=vault_type, name='uses-k8s', organization=organization, inputs={'url': 'https://v.example.com:8200', 'kubernetes_role': 'r'}
    )
    Credential.objects.create(
        credential_type=vault_type, name='uses-token', organization=organization, inputs={'url': 'https://t.example.com', 'token': 'secret-value-1'}
    )
    out = StringIO()
    call_command('list_ambient_credentials', stdout=out)
    text = out.getvalue()
    assert 'uses-k8s' in text and 'https://v.example.com:8200' in text and 'not allowed' in text
    assert 'uses-token' not in text and 'secret-value-1' not in text


@pytest.mark.django_db
def test_error_body_of_the_server_is_not_returned(post, admin, vault_credential, backend):
    import requests

    response = requests.Response()
    response.status_code = 403
    response._content = b'{"errors": ["internal-secret-hostname refused"]}'
    backend.side_effect = requests.exceptions.HTTPError('403 Client Error', response=response)
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': 'p'}}, admin)
    assert r.status_code == 400
    assert '403' in r.data['detail'] and 'internal-secret-hostname' not in str(r.data)


@pytest.mark.django_db
def test_missing_field_is_named_in_the_message(post, admin, vault_credential, backend):
    backend.side_effect = KeyError('secret_key')
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': 'p'}}, admin, expect=400)
    assert r.data['detail'] == "The field 'secret_key' is required for this test, but it has no value."


@pytest.mark.django_db
@pytest.mark.parametrize('key', ['lease_duration', 'url'])
def test_key_error_that_is_not_a_missing_input_gets_a_neutral_message(post, admin, vault_credential, backend, key):
    """`lease_duration` could be a key of the answer of the external server; `url` is an input that has a value."""
    backend.side_effect = KeyError(key)
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': 'p', 'secret_key': 'k'}}, admin, expect=400)
    assert key not in r.data['detail'] and 'required' not in r.data['detail']
    assert r.data['detail'].startswith('The test could not be completed')


@pytest.mark.django_db
def test_other_errors_keep_their_text(post, admin, vault_credential, backend):
    backend.side_effect = RuntimeError('boom')
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': 'p'}}, admin, expect=400)
    assert r.data['detail'] == 'boom'


@pytest.mark.django_db
@pytest.mark.parametrize(
    'error, names',
    [
        ("azure_keyvault_backend() missing 1 required keyword-only argument: 'secret_key'", ['secret_key']),
        ("backend() missing 2 required keyword-only arguments: 'secret_path' and 'secret_key'", ['secret_path', 'secret_key']),
        ("backend() missing 3 required keyword-only arguments: 'secret_path', 'secret_key', and 'url'", ['secret_path', 'secret_key']),
    ],
)
def test_missing_arguments_of_the_plugin_are_named(post, admin, vault_credential, backend, error, names):
    backend.side_effect = TypeError(error)
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': ''}}, admin, expect=400)
    for name in names:
        assert "'%s'" % name in r.data['detail']
    assert 'required for this test' in r.data['detail']


@pytest.mark.django_db
def test_a_type_error_that_is_not_about_a_missing_input_keeps_its_text(post, admin, vault_credential, backend):
    backend.side_effect = TypeError("unsupported operand type(s) for +: 'int' and 'str'")
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': 'p'}}, admin, expect=400)
    assert r.data['detail'].startswith('unsupported operand')


@pytest.mark.django_db
@pytest.mark.parametrize('kind', ['json', 'requests-json', 'wrapped'])
def test_an_answer_that_is_no_json_gets_a_readable_reason(post, admin, vault_credential, backend, kind):
    import json
    import requests

    if kind == 'json':
        backend.side_effect = json.JSONDecodeError('Expecting value', '<html>', 0)
    elif kind == 'requests-json':
        backend.side_effect = requests.exceptions.JSONDecodeError('Expecting value', '<html>', 0)
    else:
        try:
            json.loads('<html>')
        except ValueError as exc:
            error = RuntimeError('Error retrieving secret')
            error.__cause__ = exc
        backend.side_effect = error
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': 'p'}}, admin, expect=400)
    assert 'not JSON' in r.data['detail'] and 'proxy' in r.data['detail']
    assert 'Expecting value' not in r.data['detail']


@pytest.mark.django_db
def test_a_missing_kubernetes_token_file_is_explained(post, admin, vault_credential, backend):
    path = '/var/run/secrets/kubernetes.io/serviceaccount/token'
    backend.side_effect = FileNotFoundError(2, 'No such file or directory', path)
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': 'p'}}, admin, expect=400)
    assert path in r.data['detail'] and 'Kubernetes' in r.data['detail'] and 'pod' in r.data['detail']


@pytest.mark.django_db
def test_another_missing_file_names_the_file(post, admin, vault_credential, backend):
    backend.side_effect = FileNotFoundError(2, 'No such file or directory', '/etc/some/cert.pem')
    r = post(endpoint(vault_credential), {'metadata': {'secret_path': 'p'}}, admin, expect=400)
    assert "'/etc/some/cert.pem'" in r.data['detail'] and 'does not exist' in r.data['detail']
