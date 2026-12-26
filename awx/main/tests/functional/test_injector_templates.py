"""The templates of a credential type are tried when the type is saved: an error is a 400 with the reason, never a 500."""

import json

import pytest

from awx.api.versioning import reverse

INPUTS = {
    'fields': [
        {'id': 'f', 'label': 'Optional text', 'type': 'string'},
        {'id': 'g', 'label': 'Required text', 'type': 'string'},
        {'id': 'flag', 'label': 'A switch', 'type': 'boolean'},
    ],
    'required': ['g'],
}


def create(post, admin, injectors, expect=None):
    body = {'name': 'custom', 'kind': 'cloud', 'inputs': INPUTS, 'injectors': injectors}
    return post(reverse('api:credential_type_list'), body, admin, expect=expect)


@pytest.mark.django_db
@pytest.mark.parametrize(
    'template',
    [
        '{{ 1/0 }}',
        '{{ g + 1 }}',
        '{{ g | int / 0 }}',
        '{% for i in range(10**7) %}x{% endfor %}',
        "{{ 'a' * 10**10 }}",
        '{{ 10 ** 1000000 }}',
        '{% for i in range(99999) %}{% for j in range(99999) %}x{% endfor %}{% endfor %}',
    ],
)
def test_a_template_that_fails_or_uses_too_much_is_a_400_with_the_reason(post, admin, template):
    response = create(post, admin, {'env': {'MY_VAR': template}})
    assert response.status_code == 400, response.content[:300]
    text = json.dumps(response.data)
    assert 'MY_VAR' in text and 'env' in text


@pytest.mark.django_db
@pytest.mark.parametrize('injectors', [{'file': {'template': '{{ 1/0 }}'}, 'env': {'A': '{{ g }}'}}, {'extra_vars': {'x': '{{ 1/0 }}'}}])
def test_a_template_in_a_file_and_in_extra_vars_gets_the_same_check(post, admin, injectors):
    assert create(post, admin, injectors).status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize('template', ['{{ f.strip() }}', "{{ 'x' + f }}", '{{ f.strip().lower() }}'])
def test_a_template_that_fails_when_an_optional_field_is_empty_is_refused(post, admin, template):
    response = create(post, admin, {'env': {'MY_VAR': template}})
    assert response.status_code == 400, response.content[:300]
    text = json.dumps(response.data)
    assert "'f'" in text and 'empty' in text


@pytest.mark.django_db
@pytest.mark.parametrize(
    'template',
    [
        '{{ f }}',
        '{{ g.strip() }}',
        '{% if f %}{{ f.strip() }}{% endif %}',
        '{{ f | default("none") }}',
        '{{ "yes" if flag else "no" }}',
        '{{ f.strip() if f else "" }}',
    ],
)
def test_templates_that_work_are_accepted(post, admin, template):
    create(post, admin, {'env': {'MY_VAR': template}}, expect=201)
