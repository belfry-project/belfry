"""The body of a webhook message must be valid JSON. A body that is not is no longer sent as {} and shown as successful."""

import json
from unittest import mock

import pytest
from jinja2 import sandbox
from jinja2.runtime import ChainableUndefined

import awx.main.notifications.webhook_backend as webhook_backend
from awx.main.models.notifications import render_notification_template


def backend():
    return webhook_backend.WebhookBackend('POST', {})


@pytest.mark.parametrize(
    'body, expected',
    [
        ('{"text": "hello"}', {'text': 'hello'}),
        ('{"a": {"b": [1, 2, {"c": null}]}, "d": "ü 😀"}', {'a': {'b': [1, 2, {'c': None}]}, 'd': 'ü 😀'}),
        ('  {"text": 1}\n', {'text': 1}),
        ('{}', {}),
        ('', {}),  # an empty body is an empty object, on purpose
        ('  \r\n ', {}),
    ],
)
def test_bodies_that_work_give_the_same_result(body, expected):
    assert backend().format_body(body) == expected


@pytest.mark.parametrize('body', ['[1, 2]', '"text"', '12'])
def test_json_that_is_no_object_is_kept_as_it_was(body):
    assert backend().format_body(body) == body


@pytest.mark.parametrize('body', ['{"text": "He said "hi""}', '{"text": }', "{'text': 'single quotes'}", '{"a": 1,}', 'plain text', '{"a": 1} extra'])
def test_a_body_that_is_not_json_fails_with_what_and_where(body):
    with pytest.raises(ValueError) as e:
        backend().format_body(body)
    message = str(e.value)
    assert 'not valid JSON' in message and 'line 1 column' in message and 'tojson' in message
    assert body not in message  # the body can hold secrets of the job


def render(template, name):
    env = sandbox.ImmutableSandboxedEnvironment(undefined=ChainableUndefined)
    nt = mock.Mock(id=1)
    nt.name = 'nt'
    job = mock.Mock(id=1)
    return render_notification_template(env, nt, job, 'success', 'body', template, '', {'job': {'name': name, 'id': 7}})


@pytest.mark.parametrize('name', ['plain', 'He said "hi"', 'back\\slash', 'line\nbreak', '<b>&amp; \'quoted\'</b>', 'ü 日本語 😀', '', '{{ not a template }}'])
def test_tojson_puts_any_text_into_json(name):
    body = render('{"text": {{ job.name | tojson }}, "id": {{ job.id | tojson }}}', name)
    assert json.loads(body) == {'text': name, 'id': 7}
    assert backend().format_body(body) == {'text': name, 'id': 7}


def test_the_help_text_of_the_messages_describes_tojson():
    from awx.api.serializers import NotificationTemplateSerializer

    help_text = str(NotificationTemplateSerializer().fields['messages'].help_text)
    assert 'tojson' in help_text and 'valid JSON' in help_text
