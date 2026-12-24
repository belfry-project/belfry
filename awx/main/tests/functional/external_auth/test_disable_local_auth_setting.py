"""DISABLE_LOCAL_AUTH in the settings API: possible with an enabled external login method, refused without one."""

import json

import pytest
from rest_framework.serializers import ValidationError

from ansible_base.authentication.models import Authenticator

from awx.api.conf import authentication_validate

URL = '/api/v2/settings/authentication/'


@pytest.mark.django_db
class TestDisableLocalAuthSetting:
    # The accepted case calls the validator of the settings API and does not save: a saved value would log out the local users of
    # every other test on this worker.
    def test_accepted_with_an_enabled_login_method(self, authenticator):
        assert authentication_validate(None, {'DISABLE_LOCAL_AUTH': True}) == {'DISABLE_LOCAL_AUTH': True}

    def test_refused_when_the_login_method_is_off(self, authenticator):
        Authenticator.objects.filter(pk=authenticator.pk).update(enabled=False)
        with pytest.raises(ValidationError):
            authentication_validate(None, {'DISABLE_LOCAL_AUTH': True})

    def test_refused_through_the_api_without_a_login_method(self, client, admin):
        client.force_login(admin)
        response = client.patch(URL, json.dumps({'DISABLE_LOCAL_AUTH': True}), content_type='application/json')
        assert response.status_code == 400 and 'no remote authentication' in response.content.decode()

    def test_switching_it_off_needs_no_login_method(self, db):
        assert authentication_validate(None, {'DISABLE_LOCAL_AUTH': False}) == {'DISABLE_LOCAL_AUTH': False}
