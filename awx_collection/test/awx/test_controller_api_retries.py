from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import pytest

# Python 3.14 reports error responses that the test's own exception still holds when it is cleaned up
pytestmark = pytest.mark.filterwarnings('ignore::ResourceWarning', 'ignore::pytest.PytestUnraisableExceptionWarning')


class FakeController:
    """A real HTTP server on localhost that answers from a script and records every request it receives."""

    def __init__(self):
        self.requests = []
        self.script = []  # status codes, used in order; the last one repeats
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def handle_any(self):
                length = int(self.headers.get('Content-Length') or 0)
                body = self.rfile.read(length) if length else b''
                owner.requests.append((self.command, self.path, body))
                status = owner.script[min(len(owner.requests), len(owner.script)) - 1]
                payload = b'' if status == 204 else json.dumps({'detail': 'scripted', 'results': []}).encode()
                self.send_response(status)
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = handle_any

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return 'http://127.0.0.1:{0}'.format(self.server.server_address[1])

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Failed(Exception):
    pass


@pytest.fixture
def controller():
    fake = FakeController()
    yield fake
    fake.stop()


@pytest.fixture
def make_module(collection_import, controller):
    warnings = []

    def error_callback(**kwargs):
        raise Failed(kwargs['msg'])

    def build(**params):
        module_class = collection_import('plugins.module_utils.controller_api').ControllerAPIModule
        direct = dict(controller_host=controller.url, aap_token='token', retry_backoff_factor=2)
        direct.update(params)
        return module_class(argument_spec={}, direct_params=direct, error_callback=error_callback, warn_callback=warnings.append)

    build.warnings = warnings
    with mock.patch('time.sleep'):
        yield build


LAUNCH_LIKE = [
    ('job_templates/5/launch', {}),
    ('workflow_job_templates/5/launch', {}),
    ('projects/5/update', {}),
    ('inventory_sources/5/update', {}),
    ('bulk/job_launch', {'name': 'x', 'jobs': [{'unified_job_template': 5}]}),
    ('projects/5/copy', {'name': 'copy'}),
    ('job_templates', {'name': 'new'}),
    ('ad_hoc_commands', {'module_name': 'ping'}),
]


@pytest.mark.parametrize('status', [500, 502, 503, 504])
@pytest.mark.parametrize('endpoint,body', LAUNCH_LIKE)
def test_post_that_starts_or_creates_is_never_sent_again(make_module, controller, endpoint, body, status):
    controller.script = [status, 201]
    module = make_module(max_retries=5)
    with pytest.raises(Failed) as err:
        module.make_request('POST', endpoint, data=body)
    assert len(controller.requests) == 1
    assert 'may already have been carried out' in str(err.value)
    assert not make_module.warnings


@pytest.mark.parametrize('status', [500, 502, 503, 504])
def test_get_is_sent_again(make_module, controller, status):
    controller.script = [status, status, 200]
    module = make_module(max_retries=5)
    response = module.make_request('GET', 'jobs')
    assert response['status_code'] == 200
    assert len(controller.requests) == 3
    # The warning names the real cause, not "connection error"
    assert 'HTTP status {0}'.format(status) in make_module.warnings[0]
    assert 'connection error' not in make_module.warnings[0]
    assert 'retry 1 of 5' in make_module.warnings[0]


def test_get_gives_up_after_max_retries(make_module, controller):
    controller.script = [503]
    module = make_module(max_retries=2)
    with pytest.raises(Failed) as err:
        module.make_request('GET', 'jobs')
    assert len(controller.requests) == 3
    assert 'after 2 retries' in str(err.value)
    assert 'may already have been carried out' not in str(err.value)


@pytest.mark.parametrize('method', ['GET', 'PATCH', 'DELETE'])
def test_max_retries_zero_sends_once(make_module, controller, method):
    controller.script = [503, 200]
    module = make_module(max_retries=0)
    with pytest.raises(Failed):
        module.make_request(method, 'jobs/1', data={'name': 'x'})
    assert len(controller.requests) == 1
    assert not make_module.warnings


def test_max_retries_zero_from_config_file(make_module, controller, tmp_path):
    config = tmp_path / 'tower_cli.cfg'
    config.write_text('host={0}\naap_token=token\nmax_retries=0\n'.format(controller.url))
    controller.script = [503, 200]
    module = make_module(controller_config_file=str(config))
    assert str(module.max_retries) == '0'
    with pytest.raises(Failed):
        module.make_request('GET', 'jobs')
    assert len(controller.requests) == 1


def test_max_retries_must_be_a_number(make_module, controller):
    module = make_module(max_retries='many')
    with pytest.raises(Failed) as err:
        module.make_request('GET', 'jobs')
    assert 'whole numbers' in str(err.value)
    assert not controller.requests


def test_patch_is_sent_again(make_module, controller):
    controller.script = [504, 200]
    module = make_module(max_retries=5)
    response = module.make_request('PATCH', 'projects/5', data={'name': 'x'})
    assert response['status_code'] == 200
    assert [r[0] for r in controller.requests] == ['PATCH', 'PATCH']
    assert controller.requests[0][2] == controller.requests[1][2]


def test_patch_that_keeps_failing_says_it_may_have_been_done(make_module, controller):
    controller.script = [500]
    module = make_module(max_retries=1)
    with pytest.raises(Failed) as err:
        module.make_request('PATCH', 'projects/5', data={'name': 'x'})
    assert len(controller.requests) == 2
    assert 'may already have been carried out' in str(err.value)


def test_delete_that_was_done_before_the_error_is_a_success(make_module, controller):
    controller.script = [502, 404]
    module = make_module(max_retries=5)
    response = module.make_request('DELETE', 'projects/5/')
    assert response['status_code'] == 204
    assert [r[0] for r in controller.requests] == ['DELETE', 'DELETE']


def test_delete_of_a_missing_object_still_fails(make_module, controller):
    controller.script = [404]
    module = make_module(max_retries=5)
    with pytest.raises(Failed):
        module.make_request('DELETE', 'projects/5/')
    assert len(controller.requests) == 1


@pytest.mark.parametrize('body', [{'id': 7}, {'id': 7, 'disassociate': True}])
def test_attach_and_detach_by_id_are_sent_again(make_module, controller, body):
    controller.script = [502, 204]
    module = make_module(max_retries=5)
    response = module.make_request('POST', 'teams/3/users', data=body)
    assert response['status_code'] == 204
    assert len(controller.requests) == 2


@pytest.mark.parametrize('body', [{'id': 7, 'name': 'x'}, {'name': 'x'}, {}, None])
def test_other_post_bodies_are_not_sent_again(make_module, controller, body):
    controller.script = [502, 201]
    module = make_module(max_retries=5)
    with pytest.raises(Failed):
        module.make_request('POST', 'teams/3/users', data=body)
    assert len(controller.requests) == 1


def test_connection_error_warning_says_connection_error(collection_import, make_module, controller):
    controller.script = [200]
    module = make_module(max_retries=2)
    real_open = module.session.open
    calls = []
    connection_error = collection_import('plugins.module_utils.controller_api').ConnectionError

    def flaky(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise connection_error('proxy said no')
        return real_open(*args, **kwargs)

    with mock.patch.object(module.session, 'open', flaky):
        assert module.make_request('GET', 'jobs')['status_code'] == 200
    assert 'connection error' in make_module.warnings[0]
    assert 'proxy said no' in make_module.warnings[0]
