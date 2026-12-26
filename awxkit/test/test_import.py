import logging

import pytest

import awxkit.exceptions as exc
from awxkit.api.pages.api import ApiV2
from awxkit.api.utils import freeze


class FakePage(dict):
    """A page of the API: a dict of fields that also remembers what was done to it."""

    def __init__(self, data, endpoint='/api/v2/x/1/'):
        super().__init__(data)
        self.json = self
        self.endpoint = endpoint
        self.calls = []
        self.waited = False

    def put(self, data):
        self.calls.append(('put', data))
        return self

    def patch(self, **data):
        self.calls.append(('patch', data))
        return self

    def wait_until_completed(self, timeout):
        self.waited = True


class FakeEndpoint:
    def __init__(self, existing=(), fail_names=()):
        self.posted = []
        self.existing = list(existing)
        self.fail_names = fail_names
        self.endpoint = '/api/v2/things/'

    def post(self, data):
        self.posted.append(data)
        if data.get('name') in self.fail_names or data.get('username') in self.fail_names:
            raise exc.BadRequest(type('R', (), {'status_code': 400, 'text': '{"x": ["bad"]}', 'json': lambda self: {'x': ['bad']}, 'headers': {}})())
        if set(data) == {'id'}:
            raise exc.NoContent(type('R', (), {'status_code': 204, 'text': '', 'headers': {}, 'json': lambda self: {}})())
        page = FakePage(dict(data, id=len(self.posted) + 100), endpoint='/api/v2/things/%d/' % (len(self.posted) + 100))
        if 'scm_type' in data:
            page.json = page
        return page

    def get(self, **kwargs):
        return type('L', (), {'results': self.existing, 'json': {'spec': []}})()


class FakeCache:
    def __init__(self, pages=None):
        self.pages = {freeze(k): v for k, v in (pages or {}).items()}
        self.set = []

    def get_options(self, endpoint):
        fields = {name: {'type': 'string'} for name in ('name', 'username', 'password', 'scm_type')}
        headers = type('H', (), {'get': lambda self, key, default='': 'GET, POST'})()
        return type('O', (), {'r': type('R', (), {'headers': headers})(), 'json': {'actions': {'POST': fields}}, 'endpoint': endpoint.endpoint})()

    def get_by_natural_key(self, key):
        return self.pages.get(freeze(key))

    def set_page(self, page):
        self.set.append(page)
        return page


def make_api(cache=None):
    api = object.__new__(ApiV2)
    api._cache = cache or FakeCache()
    api._related = []
    api._roles = []
    return api


def post_fields(*names, **types):
    fields = {name: {'type': 'string'} for name in names}
    fields.update({name: {'type': t} for name, t in types.items()})
    return fields


def asset(kind, **fields):
    fields['natural_key'] = {'type': kind, 'name': fields.get('name')}
    return fields


def test_new_user_gets_a_random_password_that_is_not_shown(caplog):
    api = make_api()
    endpoint = FakeEndpoint()
    users = [asset('user', username=name, password='$encrypted$') for name in ('a', 'b')]
    for user in users:
        user['natural_key'] = {'type': 'user', 'username': user['username']}
    with caplog.at_level(logging.WARNING):
        api._import_list(endpoint, users)
    first, second = (p['password'] for p in endpoint.posted)
    assert len(first) >= 32 and first != second  # not a fixed password
    assert first != '$encrypted$' and not getattr(api, '_has_error', False)
    assert first not in caplog.text and second not in caplog.text
    assert 'User "a" is created with a random password' in caplog.text


def test_new_user_with_a_password_in_the_file_keeps_it():
    api = make_api()
    endpoint = FakeEndpoint()
    user = asset('user', username='a', password='from-the-file')
    api._import_list(endpoint, [user])
    assert endpoint.posted[0]['password'] == 'from-the-file'


def test_existing_user_keeps_the_password_when_the_file_has_none():
    existing = FakePage({'id': 5, 'username': 'a'})
    api = make_api(FakeCache({}))
    api._cache.pages[freeze({'type': 'user', 'username': 'a'})] = existing
    user = asset('user', username='a', password='$encrypted$')
    user['natural_key'] = {'type': 'user', 'username': 'a'}
    api._import_list(FakeEndpoint(), [user])
    assert existing.calls == [('patch', {'username': 'a'})]


def test_credential_of_a_team_is_sent_without_the_organization():
    api = make_api(FakeCache({}))
    api._cache.pages[freeze({'type': 'team', 'name': 't'})] = FakePage({'id': 7})
    endpoint = FakeEndpoint()
    fields = post_fields('name', team='id', organization='id', user='id')
    team_cred = asset('credential', name='c', team={'type': 'team', 'name': 't'}, organization={'type': 'organization', 'name': 'o'})
    org = FakePage({'id': 3})
    api._cache.pages[freeze({'type': 'organization', 'name': 'o'})] = org
    api._import_one(endpoint, fields, team_cred, 'credential "c"', False)
    assert endpoint.posted[0]['team'] == 7 and 'organization' not in endpoint.posted[0]
    org_cred = asset('credential', name='d', organization={'type': 'organization', 'name': 'o'})
    api._import_one(endpoint, fields, org_cred, 'credential "d"', False)
    assert endpoint.posted[1]['organization'] == 3


def test_schedule_inventory_is_sent_only_when_it_differs_from_the_template():
    template = FakePage({'id': 9, 'inventory': 4})
    api = make_api()
    api._cache.pages[freeze({'type': 'inventory_source', 'name': 's'})] = template
    api._cache.pages[freeze({'type': 'inventory', 'name': 'same'})] = FakePage({'id': 4})
    api._cache.pages[freeze({'type': 'inventory', 'name': 'other'})] = FakePage({'id': 5})
    endpoint = FakeEndpoint()
    fields = post_fields('name', inventory='id', unified_job_template='id')
    for inventory, expected in (('same', None), ('other', 5)):
        sched = asset(
            'schedule',
            name='x' + inventory,
            inventory={'type': 'inventory', 'name': inventory},
            unified_job_template={'type': 'inventory_source', 'name': 's'},
        )
        api._import_one(endpoint, fields, sched, 'schedule', False)
        assert endpoint.posted[-1].get('inventory') == expected


@pytest.mark.parametrize('scm_type,waits', [('', False), ('git', True)])
def test_manual_project_does_not_wait_for_an_update(scm_type, waits):
    api = make_api()
    endpoint = FakeEndpoint()
    created = []
    original = endpoint.post

    def post(data):
        page = original(data)
        created.append(page)
        return page

    endpoint.post = post
    project = asset('project', name='p', scm_type=scm_type)
    api._import_one(endpoint, post_fields('name', 'scm_type'), project, 'project "p"', False)
    assert created[0].waited is waits


def test_shared_label_is_attached_to_every_object_that_names_it():
    label = FakePage({'id': 11, 'name': 'l'}, endpoint='/api/v2/labels/11/')
    api = make_api()
    api._cache.pages[freeze({'type': 'label', 'name': 'l'})] = label
    endpoint = FakeEndpoint(existing=[])  # the second object does not have the label yet
    api._import_list(endpoint, [asset('label', name='l')], attach=True)
    assert {'id': 11} in endpoint.posted
    # a label the object already has is not attached again
    endpoint = FakeEndpoint(existing=[FakePage({'id': 11})])
    api._import_list(endpoint, [asset('label', name='l')], attach=True)
    assert endpoint.posted == []


def test_an_error_in_one_object_is_named_and_the_others_go_on(caplog):
    api = make_api()
    endpoint = FakeEndpoint(fail_names=('bad',))
    assets = [asset('organization', name='bad'), asset('organization', name='good')]
    with caplog.at_level(logging.ERROR):
        api._import_list(endpoint, assets)
    assert api._has_error is True
    assert [p['name'] for p in endpoint.posted] == ['bad', 'good']
    assert 'organization "bad"' in caplog.text


def test_a_failing_relation_does_not_stop_the_next_one(caplog):
    api = make_api()
    good = FakePage({'id': 1, 'name': 'jt', 'type': 'job_template'})
    bad = FakePage({'id': 2, 'name': 'jt2', 'type': 'job_template'})
    seen = []

    class Related(dict):
        pass

    class Endpoint(FakeEndpoint):
        def post(self, data):
            seen.append(data)

    bad.related = {'survey_spec': object()}  # has no post(): raises AttributeError
    good.related = {'survey_spec': Endpoint()}
    api._related = [(bad, 'survey_spec', {'spec': []}), (good, 'survey_spec', {'spec': []})]
    with caplog.at_level(logging.ERROR):
        api._assign_related()
    assert api._has_error is True and seen == [{'spec': []}]
    assert 'job_template "jt2"' in caplog.text


def test_survey_password_question_without_a_stored_default_is_made_without_default(caplog):
    api = make_api()
    page = FakePage({'id': 1, 'name': 'My JT', 'type': 'job_template'})
    spec = {'name': 's', 'spec': [
        {'type': 'text', 'question_name': 'Q1', 'variable': 'q1', 'default': 'x'},
        {'type': 'password', 'question_name': 'Secret question', 'variable': 'pw', 'default': '$encrypted$'},
        {'type': 'password', 'question_name': 'Kept', 'variable': 'kept', 'default': '$encrypted$'},
    ]}  # fmt: skip

    class Endpoint:
        def get(self):
            return type('R', (), {'json': {'spec': [{'type': 'password', 'variable': 'kept', 'default': '$encrypted$'}]}})()

    with caplog.at_level(logging.WARNING):
        result = api._survey_spec_for_import(Endpoint(), page, spec)
    questions = {q['variable']: q for q in result['spec']}
    assert 'default' not in questions['pw']
    assert questions['kept']['default'] == '$encrypted$'  # the API keeps the stored default
    assert questions['q1']['default'] == 'x'
    assert 'job_template "My JT"' in caplog.text and 'Secret question' in caplog.text


@pytest.mark.parametrize(
    'url,expected',
    [
        ('/api/v2/users/3/roles/', True),
        ('/api/v2/teams/12/roles/', True),
        ('/api/v2/users/3/roles/?page_size=200', True),
        ('/api/v2/inventories/3/object_roles/', False),
        ('/api/v2/roles/', False),
        ('/api/v2/roles/5/users/', False),
        ('/api/v2/organizations/1/roles/', False),
    ],
)
def test_only_the_roles_of_users_and_teams_are_followed_although_deprecated(url, expected):
    from awxkit.api.pages.page import is_membership_roles

    assert is_membership_roles(url) is expected
